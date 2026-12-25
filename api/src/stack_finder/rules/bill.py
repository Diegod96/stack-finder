"""Works out one plan's monthly bill, exactly. See `Price` and `Limit` in shapes.py."""

from dataclasses import dataclass
from fractions import Fraction
from math import ceil, inf

from ..shapes import (
    HOURS_PER_MONTH,
    KEY_METRICS,
    MONTHLY_TOTALS,
    ONLY_WHEN_USED,
    SIZE_METRICS,
    Bill,
    BillLine,
    Category,
    Limit,
    Metric,
    NumberFact,
    PastLimit,
    Plan,
    Price,
)
from .words import METRIC_NAMES, dollars, full, not_proven, to_decimal

Usage = dict[Metric, Fraction]


@dataclass(frozen=True)
class Cost:
    """The bill is the larger of `before_minimum` and `minimum`, unless something is missing.
    It is $0 when that is no more than `free_up_to`."""

    before_minimum: Fraction
    minimum: Fraction
    free_up_to: Fraction
    lines: list[tuple[str | None, str, Fraction]]
    missing: list[str]

    @property
    def total(self) -> Fraction | None:
        if self.missing:
            return None
        return after_free(max(self.before_minimum, self.minimum), self.free_up_to)

    def as_bill(self) -> Bill:
        return Bill(
            usd=None if self.total is None else to_decimal(self.total),
            lines=[BillLine(price_id=i, label=n, usd=to_decimal(usd)) for i, n, usd in self.lines],
            missing=self.missing,
        )


def after_free(usd: Fraction, free_up_to: Fraction) -> Fraction:
    return Fraction(0) if usd <= free_up_to else usd


def limits_on(plan: Plan, metric: Metric) -> list[Limit]:
    return [limit for limit in plan.limits if limit.metric == metric]


def amount(limit: Limit) -> Fraction | None:
    return None if limit.value.value is None else Fraction(limit.value.value)


def past(limit: Limit) -> PastLimit:
    if limit.past_limit is None:
        return "cutoff"  # The size of the machine
    return limit.past_limit.value or "unknown"


def included(plan: Plan, metric: Metric | None) -> Fraction | None:
    """What the plan gives before it charges for more. None when nothing is included."""
    if metric is None:
        return None
    values = [amount(x) for x in limits_on(plan, metric) if past(x) == "pay_as_you_go"]
    return min((v for v in values if v is not None), default=None)


def monthly(price: Price, processes: int, payment: Fraction = Fraction(0)) -> Fraction | None:
    """Dollars a month, for each unit of `metric`, or each whole step, when it is a usage price.
    `payment` is the average payment, for a price that takes a share of it."""
    share = Fraction(0)
    if price.percent:
        if price.percent.value is None:
            return None
        share = Fraction(price.percent.value) / 100 * payment
    if price.price is None:
        return share
    if price.price.value is None or price.price.value.usd is None:
        return None
    months = {"hour": Fraction(HOURS_PER_MONTH), "month": Fraction(1), "year": Fraction(1, 12)}
    return share + (
        Fraction(price.price.value.usd)
        * Fraction(price.units)
        * (1 if price.metric in MONTHLY_TOTALS else months[price.per])
        * (processes if price.per_process else 1)
    )


def _edge(fact: NumberFact | None) -> Fraction | None:
    return None if fact is None or fact.value is None else Fraction(fact.value)


def band_ends(price: Price) -> list[Fraction]:
    return [edge for fact in (price.above, price.up_to) if (edge := _edge(fact)) is not None]


def starts_at(plan: Plan, price: Price) -> Fraction:
    """The use past which this price is charged."""
    return max(included(plan, price.metric) or Fraction(0), _edge(price.above) or Fraction(0))


def _charged_for(plan: Plan, price: Price, use: Fraction) -> Fraction:
    end = _edge(price.up_to)
    return max(Fraction(0), (use if end is None else min(use, end)) - starts_at(plan, price))


def _not_covered(prices: list[Price], start: Fraction, use: Fraction) -> Fraction | None:
    """Where the first use begins that is in no band. An end that is not known is reported on its
    own, so it counts as far away here."""
    covered = start
    bands = [(_edge(p.above) or Fraction(0), _edge(p.up_to) or inf) for p in prices]
    for low, high in sorted(bands):
        if low <= covered < high:
            if high == inf:
                return None
            covered = Fraction(high)
    return covered if covered < use else None


def step_of(price: Price) -> Fraction:
    """How much of `metric` one `monthly` price buys."""
    return Fraction(price.sold_in.value) if price.sold_in and price.sold_in.value else Fraction(1)


def _steps(price: Price, used: Fraction, smooth: Metric | None) -> Fraction:
    """How many times `monthly` is charged."""
    exact = used / step_of(price)
    if price.sold_in is None or price.metric == smooth:
        return exact
    if price.smallest_step is not None and used <= price.smallest_step:
        return Fraction(price.smallest_step) / step_of(price)
    return Fraction(ceil(exact))


def _missing_price(price: Price) -> str:
    if price.price and price.price.value is None:
        why = not_proven(f'The price of "{price.label}"', price.price)
        return f"{why}. {price.price.note}" if price.price.note else why
    if price.percent and price.percent.value is None:
        return not_proven(f'The percentage of "{price.label}"', price.percent)
    return f'The exchange rate for "{price.label}" is not known'


def _missing_limits(
    plan: Plan, usage: Usage, category: Category, processes: int
) -> dict[Metric, list[str]]:
    found: dict[Metric, list[str]] = {}
    for metric, use in usage.items():
        if metric in SIZE_METRICS:
            continue  # They decide what fits, not what it costs
        name = METRIC_NAMES[metric]
        missing: list[str] = []
        limits = limits_on(plan, metric)
        needed = metric in KEY_METRICS[category] and (use > 0 or metric not in ONLY_WHEN_USED)
        prices = [p for p in plan.prices if p.metric == metric]
        priced = any(monthly(p, processes) is not None for p in prices)
        if not limits and not priced and needed:
            missing += [_missing_price(p) for p in prices] or [f"{name} limit is not stated"]
        for limit in limits:
            value = amount(limit)
            if value is None:
                missing.append(not_proven(f"{name} limit", limit.value))
            elif past(limit) == "unknown" and use > value:
                missing.append(f"What happens past {full(metric, value)} is not stated")
            elif past(limit) == "unknown" and use > 0 and included(plan, metric) is None:
                if any(monthly(p, processes) != 0 for p in prices):
                    missing.append(f"Whether {full(metric, value)} is included is not stated")
            elif past(limit) == "pay_as_you_go" and use > value and not prices:
                missing.append(f"The price past {full(metric, value)} is not stated")
        start = included(plan, metric) or Fraction(0)
        if prices and not missing and (gap := _not_covered(prices, start, use)) is not None:
            missing.append(f"The price past {full(metric, gap)} is not stated")
        if missing:
            found[metric] = missing
    return found


def cost(
    plan: Plan, usage: Usage, category: Category, processes: int, smooth: Metric | None = None
) -> Cost:
    """For the `smooth` metric, part of a step costs its share. Only flip.py asks for that."""
    missing: list[str] = []
    lines: list[tuple[str | None, str, Fraction]] = []
    charges: dict[str, Fraction] = {}
    minimums: dict[str, Fraction] = {}
    missing_limits = _missing_limits(plan, usage, category, processes)

    for price in plan.prices:
        if price.kind == "credit":
            continue
        used = Fraction(1)
        if price.metric is not None:
            if price.metric in missing_limits:
                continue  # How much is charged for is not known
            used = _charged_for(plan, price, usage[price.metric])
            if used == 0:
                continue
            used = _steps(price, used, smooth)
        each = monthly(price, processes, usage.get("payment_usd", Fraction(0)))
        if each is None:
            missing.append(_missing_price(price))
        elif price.above and price.above.value is None:
            missing.append(not_proven(f'Where "{price.label}" starts', price.above))
        elif price.up_to and price.up_to.value is None:
            missing.append(not_proven(f'Where "{price.label}" ends', price.up_to))
        elif each and price.sold_in and price.sold_in.value is None:
            missing.append(not_proven(f'The step "{price.label}" is sold in', price.sold_in))
        elif price.kind == "minimum":
            minimums[price.id] = each
        else:
            charges[price.id] = each * used
            lines.append((price.id, price.label, each * used))
    missing += [what for whats in missing_limits.values() for what in whats]

    # In id order, so the breakdown does not depend on how the credits were listed.
    credits = [
        (p, monthly(p, processes))
        for p in sorted(plan.prices, key=lambda p: p.id)
        if p.kind == "credit" and p.units
    ]
    left = sum(charges.values(), Fraction(0))
    for price, credit in credits:
        if credit is None or price.offsets is None:
            continue
        group = minimums if price.offsets in minimums else charges
        lowered = min(credit, group.get(price.offsets, Fraction(0)))
        if lowered:
            group[price.offsets] -= lowered
            if group is charges:
                left -= lowered
                lines.append((price.id, price.label, -lowered))
    total, whole_bill = left, Fraction(0)
    for price, credit in credits:
        if credit is not None and price.offsets is None:
            whole_bill += credit
            if lowered := min(credit, left):
                left -= lowered
                lines.append((price.id, price.label, -lowered))
    total -= whole_bill
    minimum = max(minimums.values(), default=Fraction(0))
    free = plan.free_up_to
    free_up_to = Fraction(0)
    if free and free.value and free.value.usd is not None:
        free_up_to = Fraction(free.value.usd)
    elif free and max(total, minimum) > 0:
        missing.append(
            "The exchange rate for the free amount is not known"
            if free.value
            else not_proven("How much a month is free", free)
        )
    missing += _credits_that_matter(credits, charges, minimums, whole_bill, free_up_to)
    if not missing:
        if minimum > left:
            lines.append((None, "Up to the monthly minimum", minimum - left))
        if 0 < max(left, minimum) <= free_up_to:
            free_line = f"Free up to {dollars(free_up_to)} a month"
            lines.append((None, free_line, -max(left, minimum)))
    return Cost(total, minimum, free_up_to, lines, missing)


def _credits_that_matter(
    credits: list[tuple[Price, Fraction | None]],
    charges: dict[str, Fraction],
    minimums: dict[str, Fraction],
    whole_bill: Fraction,
    free_up_to: Fraction,
) -> list[str]:
    """An unknown credit matters only if the bill would change were it as large as possible."""
    left = {id for id, usd in (charges | minimums).items() if usd}
    unknown = [
        p for p, credit in credits if credit is None and (not p.offsets or p.offsets in left)
    ]
    wiped = {price.offsets for price in unknown}

    def bill(without: set[str | None]) -> Fraction:
        used = sum((usd for id, usd in charges.items() if id not in without), Fraction(0))
        least = max((usd for id, usd in minimums.items() if id not in without), default=0)
        charged = Fraction(0) if None in without else used - whole_bill
        return after_free(max(Fraction(0), Fraction(least), charged), free_up_to)

    return [_missing_price(price) for price in unknown] if bill(wiped) != bill(set()) else []
