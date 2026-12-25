"""Picks the winner. No AI, no network, no database, no clock."""

from collections import Counter
from datetime import datetime, timedelta
from fractions import Fraction
from typing import Literal, get_args

from ..shapes import (
    ONLY_WHEN_USED,
    ChartMetric,
    ChartPoint,
    Decision,
    DecisionInputs,
    FeatureTest,
    GrowthStep,
    PlanResult,
    Product,
    Size,
    SizeName,
)
from .bill import Usage, amount, included, limits_on, past
from .fit import (
    WARN_AFTER,
    Judged,
    Rules,
    breaks_first,
    check,
    could_win,
    counts_on_sleep,
    in_order,
    judge,
    unproven,
    winners,
)
from .flip import nearest_flip, open_needs
from .words import NOT_COMPARED, PROVEN, counted_too, dollars, full, plan_name, to_decimal

__all__ = ["PROVEN", "decide", "full"]


def decide(
    products: list[Product], inputs: DecisionInputs, sizes: list[Size], now: datetime
) -> Decision:
    """The same arguments always give the same Decision.

    `sizes` are the steps for the growth view. The one with the same name as `inputs.size`
    is swapped for `inputs.size`, so edits count.
    """
    rules = Rules(inputs, now)
    plans = [
        (product, plan)
        for product in sorted(products, key=lambda p: p.id)
        if product.category == inputs.category
        for plan in rules.plans_of(product)
    ]
    usage = rules.usage_of(inputs.size)
    ordered = in_order(rules, [judge(rules, *p, usage) for p in plans])
    best = winners(rules, ordered)
    pick = best[0] if len(best) == 1 else None
    others = [j for j in ordered if j.status == "fits" and pick and j.product.id != pick.product.id]

    steps = [inputs.size if s.name == inputs.size.name else s for s in sizes]
    steps.sort(key=lambda s: get_args(SizeName).index(s.name))
    used_at = [rules.usage_of(s) for s in steps]
    growth = [
        (s, used, in_order(rules, [judge(rules, *p, used) for p in plans]))
        for s, used in zip(steps, used_at, strict=True)
    ]
    charts = _charts(rules, [j for j in ordered if j.status == "fits"])

    sleepers = {j.plan.id for j in ordered if counts_on_sleep(rules, j, usage)}
    results: list[PlanResult] = []
    for j in ordered:
        checked = j.plan.prices_checked_at
        age = None if checked is None else max(now - checked, timedelta(0))
        busy = usage["active_hours"] if j.plan.id in sleepers else None
        results.append(
            PlanResult(
                plan_id=j.plan.id,
                product_id=j.product.id,
                status=j.status,
                reasons=j.reasons,
                checks=[check(need, j.plan, j.cost, busy) for need in rules.needs],
                bill=j.cost.as_bill(),
                breaks_first=breaks_first(j.plan, usage),
                growth=[_growth(j, *step) for step in growth],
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
        open_needs=open_needs(products, inputs, now, best),
        summary=" ".join(
            [
                _summary(ordered, best, decided_by),
                *(_good_to_know(rules, pick, usage, pick.plan.id in sleepers) if pick else []),
                *_counted_anyway(rules, ordered, best, inputs.size, usage),
                *([NOT_COMPARED[inputs.category]] if inputs.category in NOT_COMPARED else []),
            ]
        ),
    )


def _growth(plan: Judged, size: Size, usage: Usage, at_size: list[Judged]) -> GrowthStep:
    same_product = [j for j in at_size if j.product.id == plan.product.id]
    # None at a size where it is left out
    itself = next((j for j in same_product if j.plan.id == plan.plan.id), None)
    # Best first, so this is the cheapest.
    fits = itself if itself and itself.status == "fits" else same_product[0]
    return GrowthStep(
        size=size.name,
        breaks_first=breaks_first(plan.plan, usage),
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
    if not ordered:
        return "No verified fit. There were no plans to check."
    if not best:
        counts = Counter(what for j in ordered for what in set(j.blockers))
        most = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:3]
        listed = ", ".join(f"{what} ({_plans(count)})" for what, count in most)
        return f"No verified fit among {_plans(len(ordered))}. What blocked them: {listed}."
    names = [plan_name(j.product, j.plan) for j in best]
    rivals = could_win(ordered, best)
    bill = f"{dollars(best[0].cost.total or Fraction(0))} a month"
    if len(names) > 1:
        level = f"{', '.join(names[:-1])} and {names[-1]} are level at {bill}."
        return f"{level}{_left_out(rivals)} Which do you prefer?"
    fit = PROVEN if rivals else "that fit"
    among = f" of the plans {PROVEN}" if rivals else ""
    reasons = {
        "only_fit": f"is the only plan {PROVEN if unproven(ordered) else 'that fits'}: {bill}",
        "cost": f"costs the least of the plans {fit}: {bill}",
        "already_used": f"ties for the lowest cost{among} and the project already uses it: {bill}",
        "room_to_grow": f"ties for the lowest cost{among} and has the most room to grow: {bill}",
        "person": f"was level with another plan and is the one you prefer: {bill}",
    }
    return f"{names[0]} {reasons[decided_by or 'cost']}.{_left_out(rivals)}"


def _best_left_out(rivals: list[Judged]) -> Judged | None:
    priced = [j for j in rivals if j.cost.total is not None]
    return min(priced, key=lambda j: j.level_with, default=None)


def _left_out(rivals: list[Judged]) -> str:
    """The best plan that may beat the pick, its price and what is not known about it."""
    first = _best_left_out(rivals)
    if not first:
        return ""
    price, why = dollars(first.cost.total or Fraction(0)), " and ".join(first.blockers)
    return f" {plan_name(first.product, first.plan)} costs {price}, but was left out: {why}."


def _plans(count: int) -> str:
    return f"{count} plan{'' if count == 1 else 's'}"


def _counted_anyway(
    rules: Rules, ordered: list[Judged], best: list[Judged], size: Size, usage: Usage
) -> list[str]:
    """What a must adds to the prices in the summary. The other amounts are shown as they are."""
    left_out = _best_left_out(could_win(ordered, best))
    plans = [j.plan for j in (*best, *([left_out] if left_out else []))]
    seen: Usage = {
        m: Fraction(size.usage[m].value) if m in ONLY_WHEN_USED else use for m, use in usage.items()
    }
    added = counted_too(plans, usage, seen, rules.processes)
    prices = "These prices count" if len(plans) > 1 else "This price counts"
    return [f"{prices} {added}, as that is a must."] if added else []


def _good_to_know(rules: Rules, pick: Judged, usage: Usage, sleeps: bool) -> list[str]:
    """What a person must know before they buy the pick, that no need has settled. What it does not
    offer is in `Decision.open_needs`, with what to pick instead."""
    said: list[str] = []
    always_on = pick.plan.features.get("always_on")
    if any(
        n.level == "unknown" and isinstance(n.test, FeatureTest) and n.test.feature == "always_on"
        for n in rules.needs
    ):
        if always_on and always_on.value is False:
            said.append("This plan does not stay on all the time: it can sleep or stop by itself.")
        elif sleeps:
            busy = full("active_hours", usage["active_hours"])
            said.append(
                f"This price is for only {busy} a month, so the plan must sleep when quiet."
            )
    for limit in pick.plan.limits:
        value, after = amount(limit), limit.past_limit
        if value is None or usage[limit.metric] <= value or past(limit) != "pay_as_you_go":
            continue
        if after and after.note:
            # A note is a sentence or only a condition: "Once you switch off the spend cap".
            note = after.note[0].lower() + after.note[1:]
            over = full(limit.metric, value)
            said.append(f"This size goes past {over}, and more costs extra: {note}.")
    free = pick.plan.free_up_to
    if free and pick.cost.total == 0 and max(pick.cost.before_minimum, pick.cost.minimum) > 0:
        said.append(f"Past {dollars(pick.cost.free_up_to)} a month, all of it is charged.")
        if free.note:
            said.append(f"{free.note}.")
    return said + [f"{fact.note}." for fact in pick.plan.good_to_know if fact.value]
