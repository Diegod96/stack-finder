"""Finds what would change the pick: the smallest change to one amount, and each open question.

As one amount moves, the answer can only change at a few exact points: a limit, a place where
two bills cross, a place where a bill crosses the budget or what is free, a place where a bill
jumps by a step, or a place where two plans have the same room to grow. Work those points out
exactly, then ask the real ranking at each one.
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime
from fractions import Fraction
from functools import reduce
from itertools import combinations, pairwise
from math import ceil, floor, gcd, lcm

from ..shapes import (
    DecisionInputs,
    FeatureTest,
    Flip,
    Metric,
    OpenNeed,
    Plan,
    Product,
    Size,
)
from .bill import (
    Cost,
    Usage,
    amount,
    band_ends,
    cost,
    included,
    limits_on,
    monthly,
    starts_at,
    step_of,
)
from .fit import Judged, Rules, could_win, in_order, judge, room_to_grow, unproven, winners
from .words import COUNTED, PROVEN, counted_too, dollars, full, plan_name, short, to_decimal

# A straight stretch of a bill: from, to, dollars at zero, dollars for each unit.
Stretch = tuple[Fraction, Fraction, Fraction, Fraction]


def nearest_flip(
    rules: Rules, plans: list[tuple[Product, Plan]], size: Size, usage: Usage, now: list[Judged]
) -> Flip | None:
    """`now` is who wins at the current amounts."""
    points: list[tuple[Fraction, int, Fraction, Metric]] = []
    for place, (metric, start) in enumerate(usage.items()):
        low, high = rules.range_of(size, metric)
        if low == high:
            continue
        # The pick stays until it stops fitting or is beaten, so only its own crossings matter.
        rivals = [j.plan for j in now] if len(now) == 1 else [plan for _, plan in plans]
        exact = {low, start, high}
        exact.update(_changes(rules, [p for _, p in plans], rivals, metric, usage, low, high))
        for value in _said(exact, start, _smallest(metric)):
            if low <= value <= high:
                # From zero every move is endlessly large, so those come last.
                move = abs(value - start) / start if start else Fraction(10**12) + value
                points.append((move, place, value, metric))
    for _, _, value, metric in sorted(set(points)):
        there = _at(usage, metric, value)
        ordered = in_order(rules, [judge(rules, *p, there) for p in plans])
        after = winners(rules, ordered)
        if _changed(now, after):
            return _flip(metric, usage[metric], value, after, ordered)
    return None


def open_needs(
    products: list[Product], inputs: DecisionInputs, now: datetime, best: list[Judged]
) -> list[OpenNeed]:
    """Ranks the plans again with each open question as a must, one at a time. `best` is who wins
    while they are open. A budget is not a yes or no, so it is left out."""
    found: list[OpenNeed] = []
    before = Rules(inputs, now)
    seen = before.usage_of(inputs.size)
    for need in inputs.needs:
        still_open = need.level == "unknown" or (need.level == "nice" and need.question)
        if (
            not still_open
            or inputs.category not in need.categories
            or not isinstance(need.test, FeatureTest)
        ):
            continue
        yes = need.model_copy(update={"level": "must"})
        needs = [yes if n is need else n for n in inputs.needs]
        # All of it again: a must can also change the amounts and which plans take part.
        rules = Rules(inputs.model_copy(update={"needs": needs}), now)
        usage = rules.usage_of(inputs.size)
        judged = [
            judge(rules, product, plan, usage)
            for product in products
            if product.category == inputs.category
            for plan in rules.plans_of(product)
        ]
        ordered = in_order(rules, judged)
        after = winners(rules, ordered)
        if [j.plan.id for j in after] == [j.plan.id for j in best]:
            continue
        price = f" at {dollars(after[0].cost.total or Fraction(0))} a month" if after else ""
        added = counted_too([j.plan for j in after], usage, seen, rules.processes, before.processes)
        counts = f" That price counts {added}." if added else ""
        found.append(
            OpenNeed(
                need_id=need.id,
                new_pick=after[0].plan.id if len(after) == 1 else None,
                sentence=f"If you need “{need.label}”, {_result(after, ordered, price)}.{counts}",
            )
        )
    return found


def _at(usage: Usage, metric: Metric, value: Fraction) -> Usage:
    return {**usage, metric: value}


def _smallest(metric: Metric) -> Fraction:
    """The smallest change that is worth saying."""
    return Fraction(1) if metric in COUNTED else Fraction(1, 100)


def _said(exact: set[Fraction], start: Fraction, smallest: Fraction) -> Iterator[Fraction]:
    """The first amounts, in whole `smallest`, at and just past each point, going away from
    start."""
    for point in exact:
        count = point / smallest
        if point >= start:
            yield from (
                c * smallest for c in (ceil(count), floor(count) + 1) if c * smallest > start
            )
        if point <= start:
            yield from (
                c * smallest for c in (floor(count), ceil(count) - 1) if c * smallest < start
            )


def _changed(now: list[Judged], after: list[Judged]) -> bool:
    before, later = ({j.plan.id for j in side} for side in (now, after))
    if len(before) > 1 and len(later) > 1:
        return False  # Still a tie
    if len(before) == 1:
        return not before <= later  # Joining a tie does not beat the pick
    return before != later


def _result(after: list[Judged], ordered: list[Judged], price: str = "") -> str:
    names = [plan_name(j.product, j.plan) for j in after]
    if not names:
        return f"no plan is {PROVEN} any more" if unproven(ordered) else "nothing fits any more"
    among = f", of the plans {PROVEN}" if could_win(ordered, after) else ""
    if len(names) == 1:
        return f"the pick becomes {names[0]}{price}{among}"
    return f"{' and '.join(names)} tie for first place{price}{among}"


def _flip(
    metric: Metric, start: Fraction, value: Fraction, after: list[Judged], ordered: list[Judged]
) -> Flip:
    moved = f"At {full(metric, value)} instead of {short(metric, start)}"
    return Flip(
        metric=metric,
        from_value=to_decimal(start),
        to_value=to_decimal(value),
        new_pick=after[0].plan.id if len(after) == 1 else None,
        tied=[j.plan.id for j in after] if len(after) > 1 else [],
        sentence=f"{moved}, {_result(after, ordered)}.",
    )


def _changes(
    rules: Rules,
    plans: list[Plan],
    rivals: list[Plan],
    metric: Metric,
    usage: Usage,
    low: Fraction,
    high: Fraction,
) -> Iterator[Fraction]:
    limits = {
        p.id: [v for x in limits_on(p, metric) if (v := amount(x)) is not None] for p in plans
    }
    bills = {p.id: _bill(rules, p, metric, usage, low, high) for p in plans}
    other_room = {p.id: room_to_grow(p, _at(usage, metric, Fraction(0))) for p in plans}
    budget = [] if rules.budget is None else [_flat(rules.budget, low, high)]
    pairs = (
        [(plan, rivals[0]) for plan in plans if plan.id != rivals[0].id]
        if len(rivals) == 1
        else list(combinations(plans, 2))
    )
    turns: set[Fraction] = set()
    for plan in plans:
        turns.update(limits[plan.id])
        turns.update(_first_steps(plan, metric))
        turns.update(_bands(plan, metric))
        bill, minimum, free = bills[plan.id]
        # Where a credit runs out or a minimum stops mattering, an unknown credit starts to.
        for end in _credits_run_out(rules, plan, metric):
            turns |= {end} | bill.edges(end - bill.repeats, end)
        for flat in (minimum, free, *budget):
            turns.update(_crossings([(bill, flat)], set(), _smallest(metric)))
    for one, other in (*pairs, *((b, a) for a, b in pairs)):
        room = other_room[other.id]
        if isinstance(room, Fraction) and room > 0:
            turns.update(limit / room for limit in limits[one.id])
    yield from turns
    lines = [
        (mine, theirs)
        for one, other in pairs
        for mine in bills[one.id][:2]
        for theirs in bills[other.id][:2]
    ]
    yield from _crossings(lines, turns, _smallest(metric), tied=len(rivals) > 1)


def _bands(plan: Plan, metric: Metric) -> set[Fraction]:
    """Where one price ends and the next one starts."""
    return {end for p in plan.prices if p.metric == metric for end in band_ends(p)}


def _first_steps(plan: Plan, metric: Metric) -> Iterator[Fraction]:
    """Where a smaller first step starts and ends."""
    start = included(plan, metric) or Fraction(0)
    for price in plan.prices:
        if price.metric == metric and price.smallest_step:
            yield from (start, start + Fraction(price.smallest_step))


@dataclass(frozen=True)
class _Line:
    """Dollars as one amount moves. `stretches` charge for part of a step. What is really
    charged, `at`, is for the whole step, so it is up to `step` dollars more."""

    stretches: list[Stretch]
    at: Callable[[Fraction], Fraction]
    step: Fraction = Fraction(0)
    # The amounts between two others where the next step starts, and how often they repeat.
    edges: Callable[[Fraction, Fraction], set[Fraction]] = lambda left, right: set()
    repeats: Fraction = Fraction(0)
    # The one step and where in it the edges fall, when everything is charged by that step. A
    # smaller first step does not count: `_first_steps` has its ends.
    rhythm: tuple[Fraction, Fraction] | None = None


def _flat(usd: Fraction, low: Fraction, high: Fraction) -> _Line:
    return _Line([(low, high, usd, Fraction(0))], lambda _: usd)


def _straight(
    at: Callable[[Fraction], Fraction], left: Fraction, right: Fraction
) -> tuple[Fraction, Fraction]:
    """Dollars at zero and for each unit, from two places inside a straight stretch."""
    a, b = left + (right - left) / 3, right - (right - left) / 3
    at_a = at(a)
    slope = (at(b) - at_a) / (b - a)
    return at_a - slope * a, slope


def _bill(
    rules: Rules, plan: Plan, metric: Metric, usage: Usage, low: Fraction, high: Fraction
) -> tuple[_Line, _Line, _Line]:
    """The bill before its minimum, the minimum, and how much is free."""

    # Unknown bills count too: an extra point costs a check, a missed one is a wrong answer.
    def at(value: Fraction, smooth: Metric | None = None) -> Cost:
        there = _at(usage, metric, value)
        return cost(plan, there, rules.category, rules.processes, smooth)

    start = included(plan, metric) or Fraction(0)
    prices = [p for p in plan.prices if p.metric == metric]
    stepped = [p for p in prices if p.sold_in and p.sold_in.value]

    def edges(left: Fraction, right: Fraction) -> set[Fraction]:
        found = {start} | {start + Fraction(p.smallest_step or 0) for p in stepped}
        for size in map(step_of, stepped):
            first = max(0, ceil((left - start) / size))
            found |= {start + n * size for n in range(first, floor((right - start) / size) + 1)}
        return {edge for edge in found if stepped and left <= edge <= right}

    bends = {v for x in limits_on(plan, metric) if (v := amount(x)) is not None}
    # Cut at today's amount too, so the steps nearest to it are at the end of a stretch.
    bends |= {usage[metric], *_bands(plan, metric), *_credits_run_out(rules, plan, metric)}
    cuts = sorted({low, high} | {b for b in bends if low < b < high})
    line = _Line(
        stretches=[
            (left, right, *_straight(lambda x: at(x, metric).before_minimum, left, right))
            for left, right in pairwise(cuts)
        ],
        at=lambda x: at(x).before_minimum,
        step=sum((monthly(p, rules.processes) or Fraction(0) for p in stepped), Fraction(0)),
        edges=edges,
        repeats=reduce(_common, map(step_of, stepped), Fraction(0)),
        rhythm=(step_of(prices[0]), start % step_of(prices[0]))
        if stepped == prices and len(prices) == 1
        else None,
    )
    here = at(low)
    return line, _flat(here.minimum, low, high), _flat(here.free_up_to, low, high)


def _credits_run_out(rules: Rules, plan: Plan, metric: Metric) -> Iterator[Fraction]:
    for price in plan.prices:
        each = monthly(price, rules.processes)
        if price.metric == metric and each:
            credit = sum(
                (monthly(c, rules.processes) or 0 for c in plan.prices if c.offsets == price.id),
                Fraction(0),
            )
            yield starts_at(plan, price) + credit / each * step_of(price)


def _crossings(
    pairs: list[tuple[_Line, _Line]],
    turns: set[Fraction],
    smallest: Fraction,
    *,
    tied: bool = False,
) -> Iterator[Fraction]:
    """`turns` are the other places where the answer can change."""
    parallel: list[tuple[_Line, _Line, Fraction, Fraction]] = []
    found = {point for one, other in pairs for point in _meetings(one, other, parallel)}
    yield from found
    # Bills that rise equally fast repeat the same differences between two turns, so the ends are
    # enough. Amounts are in whole `smallest`, so those must line up too. A pick only has to be
    # beaten by one plan. A tie ends when one plan beats all others, so then all pairs count
    # together.
    shared = smallest
    if tied:
        turns = turns | found
        for one, other, _, _ in parallel:
            shared = _common(shared, _common(one.repeats, other.repeats))
    for one, other, low, high in parallel:
        repeats = 2 * _common(_common(one.repeats, other.repeats), shared)
        cuts = sorted({low, high} | {t for t in turns if low < t < high})
        for start, end in pairwise(cuts):
            if end - start <= 2 * repeats:
                yield from _step_crossings(one, other, start, end)
            else:
                yield from _step_crossings(one, other, start, start + repeats)
                yield from _step_crossings(one, other, end - repeats, end)


def _meetings(
    one: _Line, other: _Line, parallel: list[tuple[_Line, _Line, Fraction, Fraction]]
) -> Iterator[Fraction]:
    """Where two bills cross. Stretches where they rise equally fast are added to `parallel`."""
    steps = one.step + other.step
    in_step = one.rhythm is not None and one.rhythm == other.rhythm
    for left, right, base, slope in one.stretches:
        for other_left, other_right, other_base, other_slope in other.stretches:
            low, high = max(left, other_left), min(right, other_right)
            if low > high:
                continue
            gap, tilt = base - other_base, slope - other_slope
            if in_step:
                # Both charge for the same rounded-up amount, so they cross once, like straight
                # lines. That amount is less than a step past the real one, so look that far.
                if not tilt or not low <= (point := -gap / tilt) <= high + one.repeats:
                    continue
                low = max(one.stretches[0][0], point - one.repeats)
                high = min(one.stretches[-1][1], point + one.repeats)
            elif tilt:
                # The two can only meet while one is less than a step above the other.
                ends = sorted(((-one.step - gap) / tilt, (other.step - gap) / tilt))
                low, high = max(low, ends[0]), min(high, ends[1])
            elif not steps or not -one.step <= gap <= other.step:
                continue
            if low > high:
                continue
            if not steps:
                yield low  # The same as `high`
            elif tilt:
                yield from _step_crossings(one, other, low, high)
            else:
                parallel.append((one, other, low, high))


def _common(one: Fraction, other: Fraction) -> Fraction:
    """The smallest amount that is a whole number of both. 0 stands for no step."""
    if not one or not other:
        return one or other
    top = lcm(one.numerator, other.numerator)
    return Fraction(top, gcd(one.denominator, other.denominator))


def _step_crossings(one: _Line, other: _Line, low: Fraction, high: Fraction) -> Iterator[Fraction]:
    """Only where one goes from below the other to level or above, or back."""
    yield from (low, high)
    cuts = sorted({low, high} | one.edges(low, high) | other.edges(low, high))
    before: int | None = None
    for left, right in pairwise(cuts):
        base, slope = _straight(one.at, left, right)
        other_base, other_slope = _straight(other.at, left, right)
        gap, tilt = base - other_base, slope - other_slope
        if before is not None and before != _sign(gap + tilt * left):
            yield left
        before = _sign(gap + tilt * right)
        if tilt and left <= -gap / tilt <= right:
            yield -gap / tilt


def _sign(value: Fraction) -> int:
    return (value > 0) - (value < 0)
