"""Finds the smallest change to one amount that changes the pick.

As one amount moves, the answer can only change at a few exact points: a limit, a place where
two bills cross, a place where a bill crosses the budget, or a place where two plans have the
same room to grow. Work those points out exactly, then ask the real ranking at each one.
"""

from collections.abc import Iterator
from fractions import Fraction
from itertools import pairwise
from math import ceil, floor

from ..shapes import Flip, Metric, Plan, Product, Size
from .bill import Usage, amount, cost, included, limits_on, monthly
from .fit import Judged, Rules, in_order, judge, room_to_grow, winners
from .words import METRIC_NAMES, full, plan_name, short, to_decimal

# A straight stretch of a bill: from, to, dollars at zero, dollars for each unit.
Stretch = tuple[Fraction, Fraction, Fraction, Fraction]


def nearest_flip(
    rules: Rules, plans: list[tuple[Product, Plan]], size: Size, usage: Usage, now: list[Judged]
) -> Flip | None:
    """`now` is who wins at the current amounts."""
    points: list[tuple[Fraction, int, Fraction, Metric]] = []
    for place, metric in enumerate(METRIC_NAMES):
        start = usage[metric]
        low, high = Fraction(size.usage[metric].low), Fraction(size.usage[metric].high)
        if low == high:
            continue
        # The pick stays until it stops fitting or is beaten, so only its own crossings matter.
        rivals = [j.plan for j in now] if len(now) == 1 else [plan for _, plan in plans]
        exact = {low, start, high}
        exact.update(_changes(rules, [p for _, p in plans], rivals, metric, usage, low, high))
        for value in _two_decimals(exact, start):
            if low <= value <= high:
                # From zero every move is endlessly large, so those come last.
                move = abs(value - start) / start if start else Fraction(10**12) + value
                points.append((move, place, value, metric))
    for _, _, value, metric in sorted(set(points)):
        there = _at(usage, metric, value)
        after = winners(rules, in_order(rules, [judge(rules, *p, there) for p in plans]))
        if _changed(now, after):
            return _flip(metric, usage[metric], value, after)
    return None


def _at(usage: Usage, metric: Metric, value: Fraction) -> Usage:
    return {**usage, metric: value}


def _two_decimals(exact: set[Fraction], start: Fraction) -> Iterator[Fraction]:
    """The first amounts with two decimals at and just past each point, going away from start."""
    for point in exact:
        cents = point * 100
        if point >= start:
            yield from (
                Fraction(c, 100) for c in (ceil(cents), floor(cents) + 1) if c > start * 100
            )
        if point <= start:
            yield from (
                Fraction(c, 100) for c in (floor(cents), ceil(cents) - 1) if c < start * 100
            )


def _changed(now: list[Judged], after: list[Judged]) -> bool:
    before, later = ({j.plan.id for j in side} for side in (now, after))
    if len(before) > 1 and len(later) > 1:
        return False  # Still a tie
    if len(before) == 1:
        return not before <= later  # Joining a tie does not beat the pick
    return before != later


def _flip(metric: Metric, start: Fraction, value: Fraction, after: list[Judged]) -> Flip:
    names = [plan_name(j.product, j.plan) for j in after]
    if not names:
        result = "nothing fits any more"
    elif len(names) == 1:
        result = f"the pick becomes {names[0]}"
    else:
        result = f"{' and '.join(names)} tie for first place"
    return Flip(
        metric=metric,
        from_value=to_decimal(start),
        to_value=to_decimal(value),
        new_pick=after[0].plan.id if len(after) == 1 else None,
        tied=[j.plan.id for j in after] if len(after) > 1 else [],
        sentence=f"At {full(metric, value)} instead of {short(metric, start)}, {result}.",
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
    bills = {p.id: list(_stretches(rules, p, metric, usage, low, high)) for p in plans}
    other_room = {p.id: room_to_grow(p, _at(usage, metric, Fraction(0))) for p in plans}
    budget = [] if rules.budget is None else [(low, high, rules.budget, Fraction(0))]
    for plan in plans:
        yield from limits[plan.id]
        # Where a credit runs out or a minimum stops mattering, an unknown credit starts to.
        yield from _credits_run_out(rules, plan, metric)
        yield from _crossings(bills[plan.id], bills[plan.id])
        yield from _crossings(bills[plan.id], budget)
        for rival in rivals:
            yield from _crossings(bills[plan.id], bills[rival.id])
            for one, other in ((plan, rival), (rival, plan)):
                room = other_room[other.id]
                if isinstance(room, Fraction) and room > 0:
                    yield from (limit / room for limit in limits[one.id])


def _stretches(
    rules: Rules, plan: Plan, metric: Metric, usage: Usage, low: Fraction, high: Fraction
) -> Iterator[Stretch]:
    """The bill before its minimum, and the minimum, between every place it can bend."""
    bends = {v for x in limits_on(plan, metric) if (v := amount(x)) is not None}
    bends |= set(_credits_run_out(rules, plan, metric))
    edges = sorted({low, high} | {b for b in bends if low < b < high})
    for left, right in pairwise(edges):
        # Unknown bills count too: an extra point costs a check, a missed one is a wrong answer.
        a, b = left + (right - left) / 3, right - (right - left) / 3
        at_a, at_b = (
            cost(plan, _at(usage, metric, x), rules.category, rules.processes) for x in (a, b)
        )
        slope = (at_b.before_minimum - at_a.before_minimum) / (b - a)
        yield left, right, at_a.before_minimum - slope * a, slope
        yield left, right, at_a.minimum, Fraction(0)


def _credits_run_out(rules: Rules, plan: Plan, metric: Metric) -> Iterator[Fraction]:
    for price in plan.prices:
        each = monthly(price, rules.processes)
        if price.metric == metric and each:
            credit = sum(
                (monthly(c, rules.processes) or 0 for c in plan.prices if c.offsets == price.id),
                Fraction(0),
            )
            yield (included(plan, metric) or 0) + credit / each


def _crossings(some: list[Stretch], others: list[Stretch]) -> Iterator[Fraction]:
    for left, right, base, slope in some:
        for other_left, other_right, other_base, other_slope in others:
            if slope != other_slope:
                point = (other_base - base) / (slope - other_slope)
                if max(left, other_left) <= point <= min(right, other_right):
                    yield point
