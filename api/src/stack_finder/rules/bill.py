"""Works out one plan's monthly bill, exactly. See `Price` and `Limit` in shapes.py."""

from dataclasses import dataclass
from fractions import Fraction

from ..shapes import (
    HOURS_PER_MONTH,
    KEY_METRICS,
    Bill,
    BillLine,
    Category,
    Limit,
    Metric,
    PastLimit,
    Plan,
    Price,
)
from .words import METRIC_NAMES, full, not_proven, to_decimal

Usage = dict[Metric, Fraction]


@dataclass(frozen=True)
class Cost:
    """The bill is the larger of `before_minimum` and `minimum`, unless something is missing."""

    before_minimum: Fraction
    minimum: Fraction
    lines: list[tuple[str | None, str, Fraction]]
    missing: list[str]

    @property
    def total(self) -> Fraction | None:
        return None if self.missing else max(self.before_minimum, self.minimum)

    def as_bill(self) -> Bill:
        return Bill(
            usd=None if self.total is None else to_decimal(self.total),
            lines=[BillLine(price_id=i, label=n, usd=to_decimal(usd)) for i, n, usd in self.lines],
            missing=self.missing,
        )


def limits_on(plan: Plan, metric: Metric) -> list[Limit]:
    return [limit for limit in plan.limits if limit.metric == metric]


def amount(limit: Limit) -> Fraction | None:
    return None if limit.value.value is None else Fraction(limit.value.value)


def past(limit: Limit) -> PastLimit:
    if limit.past_limit is None:
        return "cutoff"  # The size of the machine
    return limit.past_limit.value or "unknown"


def included(plan: Plan, metric: Metric) -> Fraction | None:
    """What the plan gives before it charges for more. None when nothing is included."""
    values = [amount(x) for x in limits_on(plan, metric) if past(x) == "pay_as_you_go"]
    return min((v for v in values if v is not None), default=None)


def monthly(price: Price, processes: int) -> Fraction | None:
    """Dollars a month, for each unit of `metric` when it is a usage price."""
    if price.price.value is None or price.price.value.usd is None:
        return None
    months = {"hour": Fraction(HOURS_PER_MONTH), "month": Fraction(1), "year": Fraction(1, 12)}
    already_monthly = price.metric in ("transfer_gb", "active_hours")
    return (
        Fraction(price.price.value.usd)
        * Fraction(price.units)
        * (1 if already_monthly else months[price.per])
        * (processes if price.per_process else 1)
    )


def _missing_price(price: Price) -> str:
    if price.price.value is not None:
        return f'The exchange rate for "{price.label}" is not known'
    return not_proven(f'The price of "{price.label}"', price.price)


def _missing_limits(
    plan: Plan, usage: Usage, category: Category, processes: int
) -> dict[Metric, list[str]]:
    found: dict[Metric, list[str]] = {}
    for metric, name in METRIC_NAMES.items():
        if metric in ("memory_gb", "vcpu"):
            continue  # They decide what fits, not what it costs
        missing: list[str] = []
        limits, use = limits_on(plan, metric), usage[metric]
        prices = [p for p in plan.prices if p.metric == metric]
        priced = any(monthly(p, processes) is not None for p in prices)
        if not limits and not priced and metric in KEY_METRICS[category]:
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
        if missing:
            found[metric] = missing
    return found


def cost(plan: Plan, usage: Usage, category: Category, processes: int) -> Cost:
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
            used = max(Fraction(0), usage[price.metric] - (included(plan, price.metric) or 0))
            if used == 0:
                continue
        each = monthly(price, processes)
        if each is None:
            missing.append(_missing_price(price))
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
    missing += _credits_that_matter(credits, charges, minimums, whole_bill)
    if minimum > left and not missing:
        lines.append((None, "Up to the monthly minimum", minimum - left))
    return Cost(total, minimum, lines, missing)


def _credits_that_matter(
    credits: list[tuple[Price, Fraction | None]],
    charges: dict[str, Fraction],
    minimums: dict[str, Fraction],
    whole_bill: Fraction,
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
        return max(
            Fraction(0), Fraction(least), Fraction(0) if None in without else used - whole_bill
        )

    return [_missing_price(price) for price in unknown] if bill(wiped) != bill(set()) else []
