"""Says whether a plan fits, and puts the plans that fit in order."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from fractions import Fraction
from math import inf
from typing import Literal

from ..shapes import (
    CEILINGS,
    HOURS_PER_MONTH,
    METRICS,
    SIZE_METRICS,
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
from .words import METRIC_NAMES, dollars, full, not_proven, plan_name, short, to_decimal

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
        musts = {
            n.test.feature
            for n in self.needs
            if n.level == "must" and isinstance(n.test, FeatureTest)
        }
        self.in_europe = "eu_region" in musts
        workers = "background_workers" in musts
        self.processes = 2 if workers and self.category == "app_hosting" else 1
        self.least: Usage = {}
        """Amounts that a must sets, whatever the size says."""
        if "always_on" in musts:
            self.least["active_hours"] = Fraction(HOURS_PER_MONTH)
        self.has_teams = "organizations" in musts
        if "enterprise_sso" in musts:
            self.least["sso_connections"] = Fraction(1)
            self.least["sso_users"] = Fraction(1)

    def usage_of(self, size: Size) -> Usage:
        """A project that must never sleep is busy all month. One that must let a company sign in
        its own way has at least one such company. Teams count only when they are a must."""
        return {
            m: max(Fraction(size.usage[m].value), self.least.get(m, Fraction(0)))
            if m != "teams" or self.has_teams
            else Fraction(0)
            for m in METRICS[self.category]
        }

    def range_of(self, size: Size, metric: Metric) -> tuple[Fraction, Fraction]:
        """The likely range, without what a must rules out."""
        if metric == "teams" and not self.has_teams:
            return Fraction(0), Fraction(0)
        least = self.least.get(metric, Fraction(0))
        likely = size.usage[metric]
        return max(Fraction(likely.low), least), max(Fraction(likely.high), least)

    def plans_of(self, product: Product) -> list[Plan]:
        """A plan and its European copy never compete: they would often tie."""
        copied = {plan.eu_copy_of for plan in product.plans}
        return [
            self.plan_to_judge(plan)
            for plan in product.plans
            if (plan.id not in copied if self.in_europe else not plan.eu_copy_of)
        ]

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
    blockers: list[str]  # The same reasons in words that many plans can share
    already_used: bool
    room: Fraction | float
    left_out: bool = False

    @property
    def level_with(self) -> tuple[Fraction | float, bool, Fraction | float]:
        """Lowest first. Plans with the same three are a tie."""
        total = self.cost.total
        return (inf if total is None else total, not self.already_used, -self.room)


def counts_on_sleep(rules: Rules, j: Judged, usage: Usage) -> bool:
    """The bill would be another one if the plan stayed on all month."""
    if "active_hours" not in usage:
        return False
    awake: Usage = {**usage, "active_hours": Fraction(HOURS_PER_MONTH)}
    return awake != usage and (
        cost(j.plan, awake, rules.category, rules.processes).total != j.cost.total
    )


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
    for metric, use in usage.items():  # As in METRICS, so equal ratios give the same answer
        for limit in limits_on(plan, metric):
            value = amount(limit)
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
    if what == "next_size":
        return (
            f"Needs {full(metric, use)}. This plan is for up to {short(metric, value)}, "
            "and past that you pay for the next size."
        )
    if metric == "prompt_ktok":
        stops = "takes up to"
    elif metric in SIZE_METRICS:
        stops = "has"
    else:
        stops = "pauses at" if what == "pause" else "stops at"
    return f"Needs {full(metric, use)}. This plan {stops} {short(metric, value)}."


def judge(rules: Rules, product: Product, plan: Plan, usage: Usage) -> Judged:
    """`plan` comes from `rules.plan_to_judge`."""
    bill = cost(plan, usage, rules.category, rules.processes)
    # What blocks the plan, and the whole reason.
    fails: list[tuple[str, str]] = []
    missing: list[tuple[str, str]] = []
    for need in rules.needs:
        if need.level != "must" or not isinstance(need.test, FeatureTest):
            continue
        fact = plan.features.get(need.test.feature)
        if fact is None or fact.value is None:
            missing.append(
                (f"no proof for “{need.label}”", f"“{need.label}”: no proof either way.")
            )
        elif not fact.value:
            fails.append((f"no support for “{need.label}”", f"“{need.label}” is not offered."))
    for limit in plan.limits:
        value, use = amount(limit), usage[limit.metric]
        if value is None:
            if limit.past_limit is None:
                name = METRIC_NAMES[limit.metric]
                why = not_proven(f"{name} size", limit.value)
                missing.append((f"no proof of the {name.lower()} size", f"{why}."))
        elif use > value and past(limit) in CEILINGS:
            why = _does_not_fit(limit.metric, value, use, past(limit))
            fails.append((f"less than {full(limit.metric, use)}", why))
    names = {p.id: plan_name(product, p) for p in product.plans}
    if plan.becomes in names and bill.total:
        used_up = f"The {dollars(bill.free_up_to)} a month that is free is used up."
        why = f"{used_up} You are then billed for {names[plan.becomes]}."
        fails.append(("more use than is free", why))
    if rules.budget is not None and bill.total is not None and bill.total > rules.budget:
        over = f"over the {dollars(rules.budget)} budget"
        fails.append((over, _over_budget(bill.total, rules.budget)))
    missing += [("a bill that cannot be worked out", f"{what}.") for what in bill.missing]
    if plan.prices_checked_at is None:
        missing.append(("prices never checked", "The prices have never been checked."))

    status: Status = "fits"
    blocked: list[tuple[str, str]] = []
    if fails:
        status, blocked = "fails", fails
    elif missing:
        status, blocked = "missing_proof", missing
    elif plan.prices_checked_at and rules.now - plan.prices_checked_at > TOO_OLD_AFTER:
        days = (rules.now - plan.prices_checked_at).days
        why = f"Prices were last checked {days} days ago."
        status, blocked = "price_too_old", [("prices too old to trust", why)]
    return Judged(
        product=product,
        plan=plan,
        cost=bill,
        status=status,
        reasons=[why for _, why in blocked],
        blockers=[what for what, _ in blocked],
        already_used=product.id in rules.uses,
        room=room_to_grow(plan, usage),
        left_out=any(
            usage[x.metric] <= value
            for p in product.plans
            if p.id == plan.long_prompts_of
            for x in limits_on(p, "prompt_ktok")
            if (value := amount(x)) is not None
        ),
    )


def _over_budget(total: Fraction, budget: Fraction) -> str:
    return f"The bill is {dollars(total)} a month, over the {dollars(budget)} budget."


def check(need: Need, plan: Plan, bill: Cost, busy: Fraction | None = None) -> Check:
    """`busy` is the busy hours a month when the bill counts on the plan sleeping after them."""
    if isinstance(need.test, FeatureTest):
        fact = plan.features.get(need.test.feature)
        value = fact.value if fact else None
        # As a quote, since a label can be a sentence: "Does not train on what you send".
        words = {True: " is offered", False: " is not offered", None: ": no proof either way"}
        if busy is not None and need.test.feature == "always_on":
            hours = full("active_hours", busy)
            words[True] += f", but this price is for only {hours} a month"
        return Check(
            need_id=need.id,
            status="unknown" if value is None else "pass" if value else "fail",
            reason=f"“{need.label}”{words[value]}.",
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
    """Best first, without those left out. The plan id only keeps the list steady; it never settles
    a tie."""
    return sorted(
        (j for j in judged if not j.left_out),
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


def unproven(ordered: list[Judged]) -> list[Judged]:
    """Plans left out only for something we do not know, not for something they fail."""
    return [j for j in ordered if j.status in ("missing_proof", "price_too_old")]


def could_win(ordered: list[Judged], best: list[Judged]) -> list[Judged]:
    """The unproven plans that may beat the winners. A bill that is not known may be $0."""
    return [
        j
        for j in unproven(ordered)
        if best and (j.cost.total or 0, *j.level_with[1:]) < best[0].level_with
    ]
