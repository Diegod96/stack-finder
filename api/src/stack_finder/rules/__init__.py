"""Picks the winner. Owner: worker C. No AI, no network, no database, no clock."""

from datetime import datetime, timedelta
from fractions import Fraction
from typing import Literal, get_args

from ..shapes import (
    ChartMetric,
    ChartPoint,
    Decision,
    DecisionInputs,
    GrowthStep,
    PlanResult,
    Product,
    Size,
    SizeName,
)
from .bill import amount, included, limits_on
from .fit import (
    WARN_AFTER,
    Judged,
    Rules,
    breaks_first,
    check,
    in_order,
    judge,
    usage_of,
    winners,
)
from .flip import nearest_flip
from .words import dollars, plan_name, to_decimal


def decide(
    products: list[Product], inputs: DecisionInputs, sizes: list[Size], now: datetime
) -> Decision:
    """The same arguments always give the same Decision.

    `sizes` are the steps for the growth view. The one with the same name as `inputs.size`
    is swapped for `inputs.size`, so edits count.
    """
    rules = Rules(inputs, now)
    plans = [
        (product, rules.plan_to_judge(plan))
        for product in sorted(products, key=lambda p: p.id)
        if product.category == inputs.category
        for plan in product.plans
    ]
    usage = usage_of(inputs.size)
    ordered = in_order(rules, [judge(rules, *p, usage) for p in plans])
    best = winners(rules, ordered)
    pick = best[0] if len(best) == 1 else None
    others = [j for j in ordered if j.status == "fits" and pick and j.product.id != pick.product.id]

    steps = [inputs.size if s.name == inputs.size.name else s for s in sizes]
    steps.sort(key=lambda s: get_args(SizeName).index(s.name))
    growth = [(s, in_order(rules, [judge(rules, *p, usage_of(s)) for p in plans])) for s in steps]
    charts = _charts(rules, [j for j in ordered if j.status == "fits"])

    results: list[PlanResult] = []
    for j in ordered:
        checked = j.plan.prices_checked_at
        age = None if checked is None else max(now - checked, timedelta(0))
        results.append(
            PlanResult(
                plan_id=j.plan.id,
                product_id=j.product.id,
                status=j.status,
                reasons=j.reasons,
                checks=[check(need, j.plan, j.cost) for need in rules.needs],
                bill=j.cost.as_bill(),
                breaks_first=breaks_first(j.plan, usage),
                growth=[_growth(j, size, at_size) for size, at_size in growth],
                chart=charts.get(j.plan.id, {}),
                price_age_days=None if age is None else age.days,
                price_warning=age is not None and age > WARN_AFTER,
            )
        )
    decided_by = _decided_by(ordered) if pick else None
    return Decision(
        inputs=inputs,
        outcome="pick" if pick else "tie" if best else "no_verified_fit",
        pick=pick.plan.id if pick else None,
        runner_up=others[0].plan.id if others else None,
        tied=[] if pick else [j.plan.id for j in best],
        decided_by=decided_by,
        results=results,
        flip=nearest_flip(rules, plans, inputs.size, usage, best),
        summary=_summary(ordered, best, decided_by),
    )


def _growth(plan: Judged, size: Size, at_size: list[Judged]) -> GrowthStep:
    same_product = [j for j in at_size if j.product.id == plan.product.id]
    itself = next(j for j in same_product if j.plan.id == plan.plan.id)
    # Best first, so this is the cheapest.
    fits = itself if itself.status == "fits" else same_product[0]
    return GrowthStep(
        size=size.name,
        breaks_first=breaks_first(plan.plan, usage_of(size)),
        moves_to=fits.plan.id if fits.status == "fits" and fits is not itself else None,
        bill=fits.cost.as_bill() if fits.status == "fits" else None,
    )


def _gives(rules: Rules, j: Judged, metric: ChartMetric) -> Fraction | None:
    if metric == "needs_met":
        wanted = [n for n in rules.needs if n.level in ("must", "nice")]
        return Fraction(sum(check(n, j.plan, j.cost).status == "pass" for n in wanted))
    ceilings = [v for x in limits_on(j.plan, metric) if (v := amount(x)) is not None]
    first = included(j.plan, metric)
    return first if first is not None else min(ceilings, default=None)


def _charts(rules: Rules, fits: list[Judged]) -> dict[str, dict[ChartMetric, ChartPoint]]:
    charts: dict[str, dict[ChartMetric, ChartPoint]] = {j.plan.id: {} for j in fits}
    metrics: tuple[ChartMetric, ...] = get_args(ChartMetric)
    for metric in metrics:
        plotted = [
            (j.plan.id, gives, j.cost.total)
            for j in fits
            if (gives := _gives(rules, j, metric)) is not None and j.cost.total is not None
        ]
        for plan_id, gives, usd in plotted:
            extra = usd - min(other for _, more, other in plotted if more >= gives)
            charts[plan_id][metric] = ChartPoint(
                gets=to_decimal(gives), extra_usd=to_decimal(extra), best_buy=extra == 0
            )
    return charts


def _decided_by(
    ordered: list[Judged],
) -> Literal["only_fit", "cost", "already_used", "room_to_grow", "person"]:
    fits = [j for j in ordered if j.status == "fits"]
    if len(fits) == 1:
        return "only_fit"
    first, second = fits[0].level_with, fits[1].level_with
    if first[0] != second[0]:
        return "cost"
    if first[1] != second[1]:
        return "already_used"
    return "room_to_grow" if first[2] != second[2] else "person"


def _summary(ordered: list[Judged], best: list[Judged], decided_by: str | None) -> str:
    if not best:
        counts = [
            (sum(j.status == status for j in ordered), words)
            for status, words in (
                ("fails", "ruled out"),
                ("missing_proof", "missing proof"),
                ("price_too_old", "with prices too old to trust"),
            )
        ]
        listed = ", ".join(f"{count} {words}" for count, words in counts if count)
        return f"No verified fit. Plans checked: {listed or 'none'}."
    names = [plan_name(j.product, j.plan) for j in best]
    bill = f"{dollars(best[0].cost.total or Fraction(0))} a month"
    if len(names) > 1:
        return f"{', '.join(names[:-1])} and {names[-1]} are level at {bill}. Which do you prefer?"
    reasons = {
        "only_fit": f"is the only plan that fits: {bill}",
        "cost": f"costs the least of the plans that fit: {bill}",
        "already_used": f"ties for the lowest cost and the project already uses it: {bill}",
        "room_to_grow": f"ties for the lowest cost and has the most room to grow: {bill}",
        "person": f"was level with another plan and is the one you prefer: {bill}",
    }
    return f"{names[0]} {reasons[decided_by or 'cost']}."
