"""Says whether a plan fits, and puts the plans that fit in order."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from fractions import Fraction
from math import inf
from typing import Literal

from ..shapes import (
    Break,
    BudgetTest,
    Category,
    Check,
    DecisionInputs,
    FeatureTest,
    Metric,
    Need,
    Plan,
    Product,
    Size,
)
from .bill import Cost, Usage, amount, cost, limits_on, past
from .words import METRIC_NAMES, dollars, full, not_proven, short, to_decimal

WARN_AFTER = timedelta(days=7)
TOO_OLD_AFTER = timedelta(days=30)

Status = Literal["fits", "price_too_old", "missing_proof", "fails"]
STATUS_ORDER: tuple[Status, ...] = ("fits", "price_too_old", "missing_proof", "fails")


class Rules:
    """What stays the same while sizes and amounts change."""

    def __init__(self, inputs: DecisionInputs, now: datetime) -> None:
        self.category: Category = inputs.category
        self.uses = frozenset(inputs.uses)
        self.preferred = inputs.preferred_plan_id
        self.now = now
        self.needs = [n for n in inputs.needs if inputs.category in n.categories]
        budgets = [
            Fraction(n.test.max_usd_per_month)
            for n in self.needs
            if n.level == "must" and isinstance(n.test, BudgetTest)
        ]
        self.budget = min(budgets, default=None)
        workers = any(
            n.level == "must"
            and isinstance(n.test, FeatureTest)
            and n.test.feature == "background_workers"
            for n in self.needs
        )
        self.processes = 2 if workers and self.category == "app_hosting" else 1

    def plan_to_judge(self, plan: Plan) -> Plan:
        """Disk is ignored for app hosting."""
        if self.category != "app_hosting":
            return plan
        return plan.model_copy(
            update={
                "limits": [x for x in plan.limits if x.metric != "storage_gb"],
                "prices": [p for p in plan.prices if p.metric != "storage_gb"],
            }
        )


@dataclass(frozen=True)
class Judged:
    product: Product
    plan: Plan
    cost: Cost
    status: Status
    reasons: list[str]
    already_used: bool
    room: Fraction | float

    @property
    def level_with(self) -> tuple[Fraction | float, bool, Fraction | float]:
        """Lowest first. Plans with the same three are a tie."""
        total = self.cost.total
        return (inf if total is None else total, not self.already_used, -self.room)


def usage_of(size: Size) -> Usage:
    return {metric: Fraction(size.usage[metric].value) for metric in METRIC_NAMES}


def room_to_grow(plan: Plan, usage: Usage) -> Fraction | float:
    room: Fraction | float = inf
    for limit in plan.limits:
        value = amount(limit)
        if value is not None and usage[limit.metric] > 0:
            room = min(room, value / usage[limit.metric])
    return room


def breaks_first(plan: Plan, usage: Usage) -> Break | None:
    worst: Break | None = None
    worst_ratio: Fraction | float = 0
    for metric in METRIC_NAMES:  # A fixed order, so equal ratios always give the same answer
        for limit in limits_on(plan, metric):
            value, use = amount(limit), usage[metric]
            if value is None or use <= value:
                continue
            ratio = use / value if value else inf
            if ratio > worst_ratio:
                worst_ratio = ratio
                worst = Break(
                    metric=metric,
                    limit=to_decimal(value),
                    usage=to_decimal(use),
                    past_limit=past(limit),
                )
    return worst


def _does_not_fit(metric: Metric, value: Fraction, use: Fraction, what: str) -> str:
    verb = "has" if metric in ("memory_gb", "vcpu") else "pauses" if what == "pause" else "stops"
    at = "" if verb == "has" else " at"
    return f"Needs {full(metric, use)}. This plan {verb}{at} {short(metric, value)}."


def judge(rules: Rules, product: Product, plan: Plan, usage: Usage) -> Judged:
    """`plan` comes from `rules.plan_to_judge`."""
    bill = cost(plan, usage, rules.category, rules.processes)
    fails: list[str] = []
    missing: list[str] = []
    for need in rules.needs:
        if need.level != "must" or not isinstance(need.test, FeatureTest):
            continue
        fact = plan.features.get(need.test.feature)
        if fact is None or fact.value is None:
            missing.append(f"{need.label}: no proof either way.")
        elif not fact.value:
            fails.append(f"{need.label}: not supported.")
    for limit in plan.limits:
        value, use = amount(limit), usage[limit.metric]
        if value is None:
            if limit.past_limit is None:
                name = METRIC_NAMES[limit.metric]
                missing.append(not_proven(f"{name} size", limit.value) + ".")
        elif use > value and past(limit) in ("cutoff", "pause"):
            fails.append(_does_not_fit(limit.metric, value, use, past(limit)))
    if rules.budget is not None and bill.total is not None and bill.total > rules.budget:
        fails.append(_over_budget(bill.total, rules.budget))
    missing += [f"{what}." for what in bill.missing]
    if plan.prices_checked_at is None:
        missing.append("The prices have never been checked.")

    status: Status = "fits"
    reasons: list[str] = []
    if fails:
        status, reasons = "fails", fails
    elif missing:
        status, reasons = "missing_proof", missing
    elif plan.prices_checked_at and rules.now - plan.prices_checked_at > TOO_OLD_AFTER:
        days = (rules.now - plan.prices_checked_at).days
        status, reasons = "price_too_old", [f"Prices were last checked {days} days ago."]
    return Judged(
        product=product,
        plan=plan,
        cost=bill,
        status=status,
        reasons=reasons,
        already_used=product.id in rules.uses,
        room=room_to_grow(plan, usage),
    )


def _over_budget(total: Fraction, budget: Fraction) -> str:
    return f"The bill is {dollars(total)} a month, over the {dollars(budget)} budget."


def check(need: Need, plan: Plan, bill: Cost) -> Check:
    if isinstance(need.test, FeatureTest):
        fact = plan.features.get(need.test.feature)
        value = fact.value if fact else None
        words = {True: "supported", False: "not supported", None: "no proof either way"}
        return Check(
            need_id=need.id,
            status="unknown" if value is None else "pass" if value else "fail",
            reason=f"{need.label}: {words[value]}.",
            fact_status=fact.status if fact else "unknown",
            evidence=fact.evidence if fact else [],
        )
    total, budget = bill.total, Fraction(need.test.max_usd_per_month)
    if need.level not in ("must", "nice"):
        return Check(need_id=need.id, status="unknown", reason="No budget was given.")
    if total is None:
        return Check(need_id=need.id, status="unknown", reason="The bill cannot be worked out.")
    if total > budget:
        return Check(need_id=need.id, status="fail", reason=_over_budget(total, budget))
    within = f"The bill is {dollars(total)} a month, within the {dollars(budget)} budget."
    return Check(need_id=need.id, status="pass", reason=within)


def in_order(rules: Rules, judged: list[Judged]) -> list[Judged]:
    """Best first. The plan id only keeps the list steady; it never settles a tie."""
    return sorted(
        judged,
        key=lambda j: (
            STATUS_ORDER.index(j.status),
            j.level_with,
            j.plan.id != rules.preferred,
            j.plan.id,
        ),
    )


def winners(rules: Rules, ordered: list[Judged]) -> list[Judged]:
    """The pick alone, every plan in a tie, or nothing."""
    level = [j for j in ordered if j.status == "fits" and j.level_with == ordered[0].level_with]
    return level[:1] if level and level[0].plan.id == rules.preferred else level
