"""Every tool here is made up. Amounts are small so each answer can be checked by hand."""

import random
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, get_args

import pytest

from stack_finder.prices.vendors import listings
from stack_finder.rules import decide
from stack_finder.sample import sample_decisions, sample_report
from stack_finder.shapes import (
    SIZE_METRICS,
    BudgetTest,
    Category,
    Decision,
    DecisionInputs,
    Estimate,
    Evidence,
    Feature,
    FeatureTest,
    Flip,
    Limit,
    Metric,
    Money,
    MoneyFact,
    Need,
    NumberFact,
    PastLimitFact,
    Plan,
    PlanResult,
    Price,
    Product,
    Size,
    SizeName,
    YesNoFact,
)
from stack_finder.sizes import sizes_for

NOW = datetime(2026, 12, 22, 15, tzinfo=UTC)
QUOTE = Evidence(quote="as quoted", url="https://a.example.com", section="Pro", checked_at=NOW)


def price(usd: str | None, kind: Any = "fixed", id: str | None = None, **rest: Any) -> Price:
    fact = MoneyFact(status="unknown")
    if usd is not None:
        money = Money(amount=Decimal(usd), currency="USD", usd=Decimal(usd))
        fact = MoneyFact(status="verified", value=money, evidence=[QUOTE])
    return Price(id=id or rest.get("metric", kind), label=id or kind, kind=kind, price=fact, **rest)


def steps(size: str | None) -> NumberFact:
    if size is None:
        return NumberFact(status="unknown")
    return NumberFact(status="verified", value=Decimal(size), evidence=[QUOTE])


def use(metric: Metric, usd: str | None, **rest: Any) -> Price:
    return price(usd, "usage", metric=metric, **rest)


def limit(metric: Metric, value: str | None, past: Any = "cutoff") -> Limit:
    amount = NumberFact(status="unknown")
    if value is not None:
        amount = NumberFact(status="verified", value=Decimal(value), evidence=[QUOTE])
    after = PastLimitFact(status="unknown")
    if past != "unknown":
        after = PastLimitFact(status="verified", value=past, evidence=[QUOTE])
    machine = metric in SIZE_METRICS
    return Limit(metric=metric, value=amount, past_limit=None if machine else after)


def tool(
    id: str,
    *prices: Price,
    limits: list[Limit] | None = None,
    checked: datetime | None = NOW,
    category: Category = "database",
    free: MoneyFact | None = None,
    **features: bool | None,
) -> Product:
    """A tool with one plan. Without `limits` it states plenty of storage and data transfer."""
    if limits is None:
        limits = [limit("storage_gb", "1000"), limit("transfer_gb", "1000")]
    facts: dict[Any, YesNoFact] = {
        name: YesNoFact(status="unknown")
        if value is None
        else YesNoFact(status="verified", value=value, evidence=[QUOTE])
        for name, value in features.items()
    }
    plan = Plan(
        id=f"{id}/plan",
        name="Plan",
        prices=list(prices),
        limits=limits,
        features=facts,
        free_up_to=free,
        prices_checked_at=checked,
    )
    return Product(
        id=id,
        name=id.title(),
        vendor=id,
        category=category,
        url="https://a.example.com",
        sources=[],
        plans=[plan],
    )


def size(name: SizeName = "demo", **changes: Any) -> Size:
    """A change is a number, or (low, value, high)."""
    amounts: dict[Metric, Any] = {
        "memory_gb": 1,
        "vcpu": 1,
        "storage_gb": 10,
        "transfer_gb": 10,
        "active_hours": 100,
    }
    amounts.update(changes)  # type: ignore[arg-type]
    usage: dict[Metric, Estimate] = {}
    for metric, amount in amounts.items():
        low, value, high = amount if isinstance(amount, tuple) else (amount, amount, amount)
        usage[metric] = Estimate(low=Decimal(low), value=Decimal(value), high=Decimal(high))
    return Size(name=name, label=name, usage=usage)


def must(feature: Feature, level: Any = "must") -> Need:
    return Need(
        id=feature,
        label=feature,
        categories=["database", "app_hosting"],
        test=FeatureTest(feature=feature),
        level=level,
        source="person",
        why="Because.",
    )


def budget(usd: str, level: Any = "must") -> Need:
    test = BudgetTest(max_usd_per_month=Decimal(usd))
    return must("postgres", level).model_copy(update={"id": "budget", "test": test})


def run(
    *products: Product, needs: list[Need] | None = None, at: Size | None = None, **inputs: Any
) -> Decision:
    at = at or size()
    asked = DecisionInputs(category=products[0].category, needs=needs or [], size=at, **inputs)
    return decide(list(products), asked, [at], NOW)


def result(decision: Decision, id: str) -> PlanResult:
    return next(r for r in decision.results if r.product_id == id)


def only(product: Product, at: Size | None = None, needs: list[Need] | None = None) -> PlanResult:
    return run(product, at=at, needs=needs).results[0]


# --- The sample --------------------------------------------------------------


@pytest.mark.parametrize("name", ["demo", "side_project", "launch"])
def test_matches_the_sample(name: SizeName) -> None:
    report, expected = sample_report(), sample_decisions()[name]
    actual = decide(report.products, expected.inputs, report.sizes, report.created_at)
    for side in (actual, expected):
        for each in side.results:
            each.reasons = [str(len(each.reasons))]  # Wording may differ
    assert actual == expected


def test_order_does_not_matter() -> None:
    report, inputs = sample_report(), sample_decisions()["side_project"].inputs
    expected = decide(report.products, inputs, report.sizes, report.created_at)
    shuffle = random.Random(1).shuffle
    for _ in range(5):
        for product in report.products:
            shuffle(product.plans)
        shuffle(report.products)
        shuffle(report.sizes)
        assert decide(report.products, inputs, report.sizes, report.created_at) == expected


# --- Picking the winner ------------------------------------------------------


def test_a_tie_asks_the_person() -> None:
    tools = [tool("ash", price("5")), tool("birch", price("5")), tool("cedar", price("6"))]
    tie = run(*tools)
    assert (tie.outcome, tie.pick, tie.decided_by) == ("tie", None, None)
    assert tie.tied == ["ash/plan", "birch/plan"]
    settled = run(*tools, preferred_plan_id="birch/plan")
    assert (settled.pick, settled.decided_by) == ("birch/plan", "person")
    assert settled.runner_up == "ash/plan"
    # A preference never beats a better plan.
    assert run(*tools, preferred_plan_id="cedar/plan").outcome == "tie"


def test_cost_then_already_used_then_room_to_grow() -> None:
    small = tool("ash", price("5"), limits=[limit("storage_gb", "20"), limit("transfer_gb", "90")])
    large = tool(
        "birch", price("5"), limits=[limit("storage_gb", "50"), limit("transfer_gb", "30")]
    )
    cheap = tool("cedar", price("4"))
    assert run(small, large, cheap, uses=["ash"]).decided_by == "cost"
    used = run(small, large, uses=["ash"])
    assert (used.pick, used.decided_by) == ("ash/plan", "already_used")
    roomy = run(small, large)
    assert (roomy.pick, roomy.decided_by) == ("birch/plan", "room_to_grow")
    assert run(small).decided_by == "only_fit"


def test_runner_up_is_a_different_product() -> None:
    two_plans = tool("ash", price("5"))
    two_plans.plans.append(two_plans.plans[0].model_copy(update={"id": "ash/other"}))
    two_plans.plans[1].prices = [price("6")]
    assert run(two_plans, tool("birch", price("9"))).runner_up == "birch/plan"
    assert run(two_plans).runner_up is None


def test_a_deal_breaker_beats_missing_proof() -> None:
    needs = [must("postgres"), must("backups")]
    broken = tool("ash", price(None), postgres=False)
    found = only(broken, needs=needs)
    assert found.status == "fails"
    assert found.reasons == ["“postgres” is not offered."]
    # Only a must can remove a tool.
    for level in ("nice", "not_needed", "unknown"):
        nice = [must("postgres", level)]
        assert only(tool("ash", price("5"), postgres=False), needs=nice).status == "fits"


def test_missing_proof_never_wins_and_never_reads_as_no() -> None:
    needs = [must("postgres")]
    proven = tool("birch", price("50"), postgres=True)
    for unproven in (tool("ash", price("1"), postgres=None), tool("ash", price("1"))):
        decision = run(unproven, proven, needs=needs)
        assert decision.pick == "birch/plan"
        assert result(decision, "ash").status == "missing_proof"
        assert result(decision, "ash").checks[0].status == "unknown"


def test_a_cheaper_plan_with_something_unknown_is_named() -> None:
    # As for openship: Aiven Developer at $5 was left out for one unknown, and nobody was told.
    ash = tool("ash", price("5"), postgres=None, docker=True)
    birch, cedar = (tool(id, price("8"), postgres=True, docker=True) for id in ("birch", "cedar"))
    needs = [must("postgres"), must("docker", "unknown")]
    said = "Ash Plan costs $5.00, but was left out: no proof for “postgres”."
    lone = run(ash, birch, needs=needs)
    assert lone.summary == f"Birch Plan is the only plan proven to fit: $8.00 a month. {said}"
    dear = tool("cedar", price("9"), postgres=True, docker=False)
    assert run(ash, birch, dear, needs=needs).summary == (
        f"Birch Plan costs the least of the plans proven to fit: $8.00 a month. {said}"
    )
    assert run(ash, birch, cedar, needs=needs).summary == (
        f"Birch Plan and Cedar Plan are level at $8.00 a month. {said} Which do you prefer?"
    )
    old = tool("ash", price("5"), postgres=True, checked=NOW - timedelta(days=31))
    assert run(old, birch, dear, needs=needs).summary.endswith(
        "Ash Plan costs $5.00, but was left out: prices too old to trust."
    )
    # A bill that is not known may be lower, but there is no price to name.
    assert run(tool("ash", price(None), postgres=True), birch, dear, needs=needs).summary == (
        "Birch Plan costs the least of the plans proven to fit: $8.00 a month."
    )
    # A plan that also fails, or that costs more, casts no doubt.
    fails = tool("ash", price("5"), limits=[limit("storage_gb", "1")], postgres=None)
    more = tool("ash", price("10"), postgres=None)
    for other in (fails, more):
        assert run(other, birch, dear, needs=needs).summary == (
            "Birch Plan costs the least of the plans that fit: $8.00 a month."
        )


def test_what_would_change_the_pick_has_the_same_doubt() -> None:
    ash = tool("ash", price("5"), postgres=None, docker=True)
    birch = tool("birch", use("active_hours", "0.08"), postgres=True, docker=False)
    cedar = tool("cedar", price("10"), postgres=True, docker=True)
    needs = [must("postgres"), must("docker", "unknown"), must("mysql", "unknown")]
    decision = run(ash, birch, cedar, needs=needs, at=size(active_hours=(50, 100, 200)))
    assert decision.flip and decision.flip.sentence.endswith(
        "the pick becomes Cedar Plan, of the plans proven to fit."
    )
    assert [n.sentence for n in decision.open_needs] == [
        "If you need “docker”, the pick becomes Cedar Plan at $10.00 a month, "
        "of the plans proven to fit.",
        "If you need “mysql”, no plan is proven to fit any more.",
    ]


@pytest.mark.parametrize(
    "unproven",
    [
        tool("ash", price(None)),
        tool("ash", price("1"), limits=[limit("storage_gb", "50")]),
        tool("ash", price("1"), limits=[limit("storage_gb", None), limit("transfer_gb", "50")]),
        tool("ash", price("1"), use("storage_gb", None), limits=[limit("transfer_gb", "50")]),
        tool("ash", price("1"), price(None, "credit")),
        tool("ash", price("1"), price(None, "minimum")),
        # Past 5 GB: no price, or no word on what happens.
        tool(
            "ash",
            price("1"),
            limits=[limit("storage_gb", "5", "pay_as_you_go"), limit("transfer_gb", "50")],
        ),
        tool(
            "ash",
            price("1"),
            limits=[limit("storage_gb", "5", "unknown"), limit("transfer_gb", "50")],
        ),
    ],
)
def test_an_unknown_bill_is_missing_proof(unproven: Product) -> None:
    found = only(unproven)
    assert (found.status, found.bill.usd) == ("missing_proof", None)
    assert found.bill.missing and found.reasons


def test_an_unknown_that_cannot_matter_is_ignored() -> None:
    limits = [
        limit("storage_gb", "50", "unknown"),
        limit("transfer_gb", "50", "pay_as_you_go"),
    ]
    found = only(tool("ash", price("1"), use("transfer_gb", None), limits=limits))
    assert (found.status, found.bill.usd) == ("fits", 1)


def test_no_use_does_not_hide_an_unknown_key_price() -> None:
    plan = tool("ash", use("storage_gb", None), limits=[limit("transfer_gb", "50")])
    found = only(plan, size(storage_gb=0))
    assert (found.status, found.bill.usd) == ("missing_proof", None)


def test_an_unknown_machine_size_is_missing_proof_but_the_bill_is_known() -> None:
    plan = tool("ash", price("5"), use("storage_gb", "0"), use("transfer_gb", "0"))
    plan.plans[0].limits = [limit("memory_gb", None)]
    found = only(plan)
    assert (found.status, found.bill.usd) == ("missing_proof", 5)


def test_a_price_without_an_exchange_rate_is_unknown() -> None:
    euros = price("5")
    assert euros.price
    euros.price.value = Money(amount=Decimal(5), currency="EUR", usd=None)
    assert only(tool("ash", euros)).status == "missing_proof"
    euros.price.value = Money(
        amount=Decimal(5),
        currency="EUR",
        usd=Decimal("5.85"),
        usd_rate=Decimal("1.17"),
        usd_rate_date=date(2026, 12, 22),
    )
    assert only(tool("ash", euros)).bill.usd == Decimal("5.85")


def test_no_fit() -> None:
    decision = run(tool("ash", price("5"), postgres=False), needs=[must("postgres")])
    assert (decision.outcome, decision.pick, decision.runner_up) == ("no_verified_fit", None, None)
    assert decision.summary == (
        "No verified fit among 1 plan. What blocked them: no support for “postgres” (1 plan)."
    )
    assert decision.results[0].chart == {}


def test_no_fit_names_what_blocked_the_most_plans() -> None:
    # As in the server audit: only the proof about Docker was missing, and the summary did not say.
    needs = [must("docker"), must("postgres", "unknown")]
    tools = [tool(id, price("5"), postgres=False) for id in ("ash", "birch", "cedar")]
    decision = run(*tools, tool("dogwood", price("5"), docker=False), needs=needs)
    assert decision.summary == (
        "No verified fit among 4 plans. What blocked them: "
        "no proof for “docker” (3 plans), no support for “docker” (1 plan)."
    )
    small = tool("ash", price("5"), limits=[limit("memory_gb", "1"), limit("storage_gb", "50")])
    old = tool("birch", price("5"), checked=NOW - timedelta(days=31))
    assert run(small, old, at=size(memory_gb=2)).summary.endswith(
        "What blocked them: less than 2 GB of memory (1 plan), prices too old to trust (1 plan)."
    )


def test_a_budget_removes_a_plan_only_when_it_is_a_must() -> None:
    plan = tool("ash", price("50.01"))
    assert only(plan, needs=[budget("50.01")]).status == "fits"
    assert only(plan, needs=[budget("50")]).status == "fails"
    nice = only(plan, needs=[budget("50", "nice")])
    assert (nice.status, nice.checks[0].status) == ("fits", "fail")
    assert only(tool("ash", price(None)), needs=[budget("50")]).status == "missing_proof"


@pytest.mark.parametrize(
    ("age", "status", "warning"),
    [
        (timedelta(days=7), "fits", False),
        (timedelta(days=7, seconds=1), "fits", True),
        (timedelta(days=30), "fits", True),
        (timedelta(days=30, seconds=1), "price_too_old", True),
    ],
)
def test_old_prices(age: timedelta, status: str, warning: bool) -> None:
    decision = run(tool("ash", price("1"), checked=NOW - age), tool("birch", price("9")))
    old = result(decision, "ash")
    assert (old.status, old.price_warning, old.price_age_days) == (status, warning, age.days)
    assert decision.pick == ("ash/plan" if status == "fits" else "birch/plan")


def test_prices_never_checked_cannot_win() -> None:
    found = only(tool("ash", price("1"), checked=None))
    assert (found.status, found.price_age_days) == ("missing_proof", None)


# --- Limits ------------------------------------------------------------------


@pytest.mark.parametrize("past", ["cutoff", "pause"])
def test_a_ceiling_crossed_by_one_unit(past: str) -> None:
    limits = [limit("storage_gb", "10", past), limit("transfer_gb", "50")]
    plan = tool("ash", price("5"), limits=limits)
    assert only(plan, size(storage_gb=10)).status == "fits"
    over = only(plan, size(storage_gb=11))
    assert over.status == "fails"
    assert over.breaks_first
    assert (over.breaks_first.limit, over.breaks_first.usage) == (10, 11)


def test_an_included_amount_crossed_by_one_unit() -> None:
    limits = [
        limit("storage_gb", "10", "pay_as_you_go"),
        limit("storage_gb", "12"),
        limit("transfer_gb", "50"),
    ]
    plan = tool("ash", price("5"), use("storage_gb", "0.3"), limits=limits)
    bills = [only(plan, size(storage_gb=n)).bill.usd for n in (10, 11, 12)]
    assert bills == [Decimal(5), Decimal("5.3"), Decimal("5.6")]
    assert only(plan, size(storage_gb=13)).status == "fails"


def test_disk_is_ignored_for_app_hosting() -> None:
    limits = [limit("storage_gb", "1"), limit("transfer_gb", "50")]
    plan = tool("ash", price("5"), use("storage_gb", "9"), limits=limits, category="app_hosting")
    found = only(plan)
    assert (found.status, found.bill.usd, found.breaks_first) == ("fits", 5, None)
    assert "storage_gb" not in found.chart


# --- Bills -------------------------------------------------------------------


def test_a_free_plan_is_a_proven_zero() -> None:
    decision = run(tool("ash", price("0")), tool("birch", price("5")))
    assert (decision.pick, decision.results[0].bill.usd) == ("ash/plan", 0)
    assert [line.usd for line in decision.results[0].bill.lines] == [0]


def test_hours_years_and_units() -> None:
    plan = tool(
        "ash",
        price("0.01", id="hourly", per="hour"),  # 7.30
        price("120", id="yearly", per="year"),  # 10
        use("memory_gb", "0.002", per="hour", units=Decimal("0.5")),  # 2 GB x 730 x 0.001 = 1.46
        use("active_hours", "0.1", per="hour", units=Decimal("0.25")),  # 100 hours x 0.025 = 2.50
        use("transfer_gb", "0.05", per="hour"),  # 10 GB x 0.05 = 0.50
    )
    assert only(plan, size(memory_gb=2)).bill.usd == Decimal("21.76")


def sold(price: str, step: str | None, units: str = "1", smallest: str | None = None) -> Price:
    least = None if smallest is None else Decimal(smallest)
    return use("storage_gb", price, sold_in=steps(step), units=Decimal(units), smallest_step=least)


GIB = "0.215", "10.73741824", "10"  # $0.215 per GiB, 10 GiB at a time
ONE_OR_FIVES = "0.30", "5", "5", "1"  # $0.30 per GB, 1 GB or any multiple of 5 GB


@pytest.mark.parametrize(
    ("step", "usd_by_use"),
    [
        (GIB, {"0": "0", "0.01": "2.15", "10.73741824": "2.15", "10.73741825": "4.30"}),
        (ONE_OR_FIVES, {"0.5": "0.30", "1": "0.30", "1.01": "1.50", "2": "1.50", "5.01": "3.00"}),
        (("0", None), {"0": "0", "7": "0"}),  # Free, so the step cannot matter
        (("0.30", None), {"0": "0", "0.01": None}),
    ],
)
def test_prices_sold_in_steps(step: Any, usd_by_use: dict[str, str | None]) -> None:
    # Render's 2 GB of storage came to $0.60. It sells 5 GB, so the bill is $1.50.
    plan = tool("ash", sold(*step))
    beyond = [limit("storage_gb", "3", "pay_as_you_go"), limit("transfer_gb", "1000")]
    past_three = tool("ash", sold(*step), limits=beyond)
    for used, usd in usd_by_use.items():
        expected = None if usd is None else Decimal(usd)
        assert only(plan, size(storage_gb=used)).bill.usd == expected
        # Only what is past the included amount is sold in steps.
        assert only(past_three, size(storage_gb=Decimal(used) + 3)).bill.usd == expected


def test_free_up_to_an_amount_and_all_of_it_past_that() -> None:
    five = price("5").price
    found = only(tool("ash", price("3.69"), use("transfer_gb", "0.02"), free=five))
    assert (found.bill.usd, sum(line.usd for line in found.bill.lines)) == (0, 0)
    assert found.bill.lines[-1].label == "Free up to $5.00 a month"
    for usd, bill in (("5", "0"), ("5.01", "5.01")):
        assert only(tool("ash", price(usd), free=five)).bill.usd == Decimal(bill)
        assert only(tool("ash", price(usd, "minimum"), free=five)).bill.usd == Decimal(bill)
    unknown = MoneyFact(status="unknown")
    assert only(tool("ash", price("1"), free=unknown)).status == "missing_proof"
    assert only(tool("ash", price("0"), free=unknown)).bill.usd == 0
    # An unknown credit cannot matter while the whole bill is free.
    credit = price(None, "credit")
    assert only(tool("ash", price("4"), credit, free=five)).bill.usd == 0
    assert only(tool("ash", price("6"), credit, free=five)).status == "missing_proof"


def test_a_used_up_free_plan_gives_way_to_the_plan_it_becomes() -> None:
    """Fly.io's free amount and the same machine, paid, tied at the same bill once it ran out."""
    ash = tool("ash", price("4"), use("transfer_gb", "0.1"), free=price("5").price)
    paid = ash.plans[0].model_copy(update={"id": "ash/paid", "name": "Paid", "free_up_to": None})
    ash.plans.append(paid)
    ash.plans[0].becomes = "ash/paid"
    assert run(ash).pick == "ash/plan"
    used_up = run(ash, at=size(transfer_gb=11))
    assert (used_up.pick, used_up.tied) == ("ash/paid", [])
    free = next(r for r in used_up.results if r.plan_id == "ash/plan")
    assert (free.status, free.bill.usd) == ("fails", Decimal("5.1"))
    assert free.reasons == [
        "The $5.00 a month that is free is used up. You are then billed for Ash Paid."
    ]
    # What is not known to be used up is not said to be.
    ash.plans[0].free_up_to = MoneyFact(status="unknown")
    assert {r.plan_id: r.status for r in run(ash).results}["ash/plan"] == "missing_proof"


def test_a_project_that_must_never_sleep_is_billed_all_month() -> None:
    # As in the database audit: $7.86 for 270 hours, on a plan that would run for all 730.
    hourly = use("active_hours", "0.106", units=Decimal("0.25"))
    sleepy = tool("ash", hourly, use("storage_gb", "0.35"), always_on=True)
    flat = tool("birch", price("10"), always_on=True)
    at = size("side_project", storage_gb=2, active_hours=(100, 270, 730))
    sizes = [at, size("launch", active_hours=500)]

    def ask(level: str) -> Decision:
        inputs = DecisionInputs(category="database", needs=[must("always_on", level)], size=at)
        return decide([sleepy, flat], inputs, sizes, NOW)

    asleep, awake = ask("unknown"), ask("must")
    assert (asleep.pick, result(asleep, "ash").bill.usd) == ("ash/plan", Decimal("7.855"))
    assert asleep.flip and asleep.flip.to_value == Decimal("350.95")
    ash = result(awake, "ash")
    assert (awake.pick, ash.bill.usd) == ("birch/plan", Decimal("20.045"))
    assert [step.bill and step.bill.usd for step in ash.growth] == [
        Decimal("20.045"),
        Decimal("22.845"),
    ]
    assert ash.chart["needs_met"].extra_usd == Decimal("10.045")
    assert awake.flip is None  # The hours are no longer in doubt
    assert asleep.summary.endswith(
        "This price is for only 270 hours of busy time a month, so the plan must sleep when quiet."
    )
    assert "only 270 hours" in result(asleep, "ash").checks[0].reason
    assert awake.summary.endswith("$10.00 a month.")
    assert ash.checks[0].reason == "“always_on” is offered."


def _noted(text: str) -> Limit:
    included = limit("transfer_gb", "5", "pay_as_you_go")
    assert included.past_limit
    included.past_limit.note = text
    return included


@pytest.mark.parametrize(
    ("plan", "level", "says"),
    [
        (
            tool("ash", price("0"), always_on=False),
            "unknown",
            "This plan does not stay on all the time: it can sleep or stop by itself.",
        ),
        (tool("ash", price("0"), always_on=False), "not_needed", None),
        (tool("ash", price("0"), always_on=True), "unknown", None),
        (tool("ash", price("0"), always_on=None), "unknown", None),
        (
            tool(
                "ash",
                use("transfer_gb", "0.15"),
                limits=[limit("storage_gb", "50"), _noted("Without a card, everything stops")],
            ),
            "not_needed",
            "This size goes past 5 GB of data transfer, and more costs extra: without a card, "
            "everything stops.",
        ),
        (
            tool(
                "ash",
                use("transfer_gb", "0.15"),
                limits=[limit("storage_gb", "50"), _noted("Once you switch off the spend cap")],
            ),
            "not_needed",
            "This size goes past 5 GB of data transfer, and more costs extra: once you switch off "
            "the spend cap.",
        ),
        (
            tool("ash", price("3.85"), free=price("5").price),
            "not_needed",
            "Past $5.00 a month, all of it is charged.",
        ),
    ],
)
def test_the_summary_says_what_to_know_about_the_pick(
    plan: Product, level: str, says: str | None
) -> None:
    # As in the hosting audit: the pick slept, and nothing said so.
    summary = run(plan, needs=[must("always_on", level)]).summary
    assert summary.partition(" a month. ")[2] == (says or "")


def test_the_summary_says_what_a_vendor_says_about_the_pick() -> None:
    told = YesNoFact(status="verified", value=True, evidence=[QUOTE], note="Meant for testing")
    ash = tool("ash", price("4"))
    ash.plans[0].good_to_know = [told]
    assert run(ash, tool("birch", price("5"))).summary.endswith("$4.00 a month. Meant for testing.")
    # It never changes the pick, and is not said about a plan that lost.
    assert "testing" not in run(ash, tool("birch", price("3"))).summary


def test_the_price_in_europe_counts_only_when_europe_is_a_must() -> None:
    # As with Fly.io: the same $0 at first, but the free amount is used up sooner in Europe.
    five = price("5").price
    ash = tool("ash", price("3.69"), use("transfer_gb", "0.1"), free=five, eu_region=True)
    europe = tool("ash", price("4.26"), use("transfer_gb", "0.1"), free=five, eu_region=True)
    copy = europe.plans[0].model_copy(update={"id": "ash/plan-eu", "eu_copy_of": "ash/plan"})
    ash.plans.append(copy)
    for level, pick, usd in (
        ("must", "ash/plan-eu", "5.26"),
        ("nice", "ash/plan", "0"),
        ("unknown", "ash/plan", "0"),
    ):
        decision = run(ash, needs=[must("eu_region", level)])
        found = [(r.plan_id, r.bill.usd) for r in decision.results]
        assert (decision.pick, found) == (pick, [(pick, Decimal(usd))])


def test_an_unknown_price_gives_the_real_reason() -> None:
    fact = MoneyFact(status="unknown", note="Sold by the call, not by the month")
    ash = tool("ash", price("1").model_copy(update={"price": fact}))
    assert only(ash).reasons == [
        'The price of "fixed" is not stated. Sold by the call, not by the month.'
    ]


def test_amounts_in_gib_are_said_in_the_vendors_unit() -> None:
    limits = [limit("storage_gb", "50"), limit("transfer_gb", "53.6870912")]
    found = only(tool("ash", price("5"), limits=limits), size(transfer_gb=60))
    assert found.reasons == ["Needs 60 GB of data transfer. This plan stops at 53.69 GB (50 GiB)."]


def test_a_monthly_minimum() -> None:
    plan = tool("ash", use("storage_gb", "0.4"), price("5", "minimum"))
    low, high = only(plan, size(storage_gb=10)).bill, only(plan, size(storage_gb=20)).bill
    assert (low.usd, high.usd) == (5, 8)
    assert [(line.price_id, line.usd) for line in low.lines] == [("storage_gb", 4), (None, 1)]
    assert [line.price_id for line in high.lines] == ["storage_gb"]


def test_a_credit_lowers_one_price_to_zero_at_most() -> None:
    plan = tool(
        "ash", price("20"), use("storage_gb", "1"), price("15", "credit", offsets="storage_gb")
    )
    small, large = only(plan, size(storage_gb=10)).bill, only(plan, size(storage_gb=40)).bill
    assert (small.usd, large.usd) == (20, 45)
    for bill in (small, large):
        assert sum(line.usd for line in bill.lines) == bill.usd


def test_a_credit_lowers_the_whole_bill_to_zero_at_most() -> None:
    plan = tool("ash", price("5"), price("8", "credit"))
    assert only(plan).bill.usd == 0
    with_minimum = tool("ash", price("5"), price("8", "credit"), price("3", "minimum"))
    assert only(with_minimum).bill.usd == 3


def test_an_unknown_credit_counts_only_when_it_could_change_the_bill() -> None:
    credits = [
        price("7", "credit", id="known", offsets="storage_gb"),
        price(None, "credit", id="unknown", offsets="storage_gb"),
    ]
    for order in (credits, credits[::-1]):
        plan = tool("ash", price("1"), use("storage_gb", "1"), *order)
        assert only(plan, size(storage_gb=7)).bill.usd == 1
        assert only(plan, size(storage_gb=8)).status == "missing_proof"
        flip = run(plan, tool("birch", price("25")), at=size(storage_gb=(5, 5, 20))).flip
        assert flip and (flip.to_value, flip.new_pick) == (Decimal("7.01"), "birch/plan")
    below_minimum = tool("ash", price("5"), price("10", "minimum"), price(None, "credit"))
    assert only(below_minimum).bill.usd == 10
    assert only(tool("ash", price("1"), price(None, "credit", units=Decimal(0)))).bill.usd == 1
    # Only the credit on a price that is charged is worth mentioning.
    used, unused = (price(None, "credit", id=f"on {x}", offsets=x) for x in ("fixed", "storage_gb"))
    plan = tool("ash", price("5"), use("storage_gb", "1"), used, unused)
    assert len(only(plan, size(storage_gb=0)).bill.missing) == 1


def test_credits_are_applied_in_the_same_order_however_they_are_listed() -> None:
    credits = [price("4", "credit", id="a"), price("3", "credit", id="b")]
    for order in (credits, credits[::-1]):
        lines = only(tool("ash", price("5"), *order)).bill.lines
        assert [(line.price_id, line.usd) for line in lines] == [("fixed", 5), ("a", -4), ("b", -1)]


def test_a_tiny_bill_never_reads_as_free() -> None:
    assert "under $0.01 a month" in run(tool("ash", price("0.0015"))).summary
    assert "$0.01 a month" in run(tool("ash", price("0.005"))).summary


def test_a_bill_is_never_rounded() -> None:
    exact = "1.0000000000000000000000000001"
    found = only(tool("ash", price(exact)), needs=[budget("1")])
    assert (found.status, found.bill.usd) == ("fails", Decimal(exact))


def test_per_process_counts_twice_only_when_a_worker_is_a_must() -> None:
    plan = tool(
        "ash",
        price("7", per_process=True),
        price("2", id="team"),
        category="app_hosting",
        background_workers=True,
    )
    assert only(plan).bill.usd == 9
    assert only(plan, needs=[must("background_workers", "nice")]).bill.usd == 9
    assert only(plan, needs=[must("background_workers")]).bill.usd == 16


# --- Growth and charts -------------------------------------------------------


def test_growth_uses_the_edited_size_and_the_cheapest_plan_that_fits() -> None:
    product = tool("ash", price("0"), limits=[limit("storage_gb", "5"), limit("transfer_gb", "50")])
    for name, usd in (("dear", "90"), ("cheap", "20")):
        bigger = tool("ash", price(usd)).plans[0]
        product.plans.append(bigger.model_copy(update={"id": f"ash/{name}"}))
    edited = size("demo", storage_gb=6)
    inputs = DecisionInputs(category="database", needs=[], size=edited)
    saved = [size("launch", storage_gb=5000), size("demo", storage_gb=1)]
    growth = next(
        r.growth for r in decide([product], inputs, saved, NOW).results if r.plan_id == "ash/plan"
    )
    demo, launch = growth
    assert (demo.size, demo.moves_to) == ("demo", "ash/cheap")
    assert demo.bill and demo.bill.usd == 20
    assert demo.breaks_first and demo.breaks_first.usage == 6
    assert (launch.size, launch.moves_to, launch.bill) == ("launch", None, None)


def test_extra_you_pay() -> None:
    transfer = use("transfer_gb", "0")
    decision = run(
        tool("ash", price("5"), transfer, limits=[limit("storage_gb", "20")]),
        tool("birch", price("8"), transfer, limits=[limit("storage_gb", "20")]),
        tool("cedar", price("9"), transfer, limits=[limit("storage_gb", "50")]),
        tool("dogwood", price("1"), transfer, limits=[limit("storage_gb", "9")]),
    )
    points = {r.product_id: r.chart["storage_gb"] for r in decision.results if r.chart}
    assert {k: (p.extra_usd, p.best_buy) for k, p in points.items()} == {
        "ash": (0, True),
        "birch": (3, False),
        "cedar": (0, True),
    }


# --- Overturning the pick ----------------------------------------------------


def test_flip_at_the_exact_crossing() -> None:
    # 2 + 0.3 x storage passes 9 at 23.33...
    decision = run(
        tool("ash", price("2"), use("storage_gb", "0.3")),
        tool("birch", price("9")),
        at=size(storage_gb=(1, 10, 40)),
    )
    assert decision.flip == Flip(
        metric="storage_gb",
        from_value=Decimal(10),
        to_value=Decimal("23.34"),
        new_pick="birch/plan",
        sentence="At 23.34 GB of storage instead of 10 GB, the pick becomes Birch Plan.",
    )


def test_flip_where_a_bill_jumps() -> None:
    flat = tool("birch", price("9"))
    # $2.15 for each 10 GiB: the fifth step makes it 10.75.
    stepped = run(tool("ash", sold(*GIB)), flat, at=size(storage_gb=(1, 10, 60))).flip
    assert stepped and (stepped.to_value, stepped.new_pick) == (Decimal("42.95"), "birch/plan")
    # Free until $5, which is 25 GB. Then all of it is charged, but that is still the cheapest.
    free = tool("ash", use("storage_gb", "0.2"), free=price("5").price)
    later = run(free, flat, at=size(storage_gb=(1, 10, 60))).flip
    assert later and later.to_value == Decimal("45.01")
    sooner = run(free, tool("birch", price("4")), at=size(storage_gb=(1, 10, 60))).flip
    assert sooner and (sooner.to_value, sooner.new_pick) == (Decimal("25.01"), "birch/plan")


@pytest.mark.parametrize(
    ("one", "other", "moving", "to"),
    [
        # Storage is held still, so its whole step is still charged.
        (
            [sold(*ONE_OR_FIVES), use("transfer_gb", "1")],
            [price("5"), use("storage_gb", "0"), use("transfer_gb", "0")],
            {"storage_gb": 2, "transfer_gb": (2, 2, 7)},
            "3.51",
        ),
        # The two repeat the same differences, but only once neither is free.
        (
            [price("0.40"), use("storage_gb", "1")],
            [sold("1", "1")],
            {"storage_gb": (1, 1, 20)},
            "5.61",
        ),
        # The difference shows at one amount in ten, as amounts have two decimals.
        (
            [sold("1", "0.033", "0.033")],
            [price("0.031"), use("storage_gb", "1")],
            {"storage_gb": ("0.01", "0.01", 1)},
            "0.1",
        ),
        # Rounded up, both charge for 2 GB, which is past the end of the range.
        (
            [sold("2", "1")],
            [price("1.75"), sold("1", "1")],
            {"storage_gb": (0, "0.5", "1.4")},
            "1.01",
        ),
    ],
)
def test_flip_between_steps(
    one: list[Price], other: list[Price], moving: dict[str, Any], to: str
) -> None:
    free = price("5.50").price if to == "5.61" else None
    plenty = [limit("transfer_gb", "1000")]
    tools = [tool("ash", *one, limits=plenty, free=free)]
    tools.append(tool("birch", *other, limits=plenty, free=free))
    flip = run(*tools, at=size(**moving), uses=["ash"]).flip
    assert flip and (flip.to_value, flip.new_pick) == (Decimal(to), "birch/plan")


def test_flip_from_a_tie_to_one_of_two_that_take_turns() -> None:
    flip = run(
        tool("ash", sold("1", "1")),
        tool("birch", sold("1", "2", "2")),
        tool("cedar", price("20.5"), use("storage_gb", "0")),
        tool("dogwood", price("20.5"), use("storage_gb", "0")),
        at=size(storage_gb=(0, 50, 50)),
    ).flip
    # Ash and birch both cost $20 at 20 GB. Only ash costs $19 at 19 GB.
    assert flip and (flip.to_value, flip.new_pick) == (Decimal("19"), "ash/plan")


@pytest.mark.parametrize("first", [None, "0.03"])
@pytest.mark.parametrize("nearly", ["1", "1.000001"])
def test_flip_does_not_walk_every_step_of_an_endless_range(nearly: str, first: str | None) -> None:
    endless = [limit("transfer_gb", "1000")]
    same = [
        tool(id, price(usd), sold(each, "0.1", "0.1", first), limits=endless)
        for id, usd, each in (("ash", "5", "1"), ("birch", "5.05", nearly))
    ]
    assert run(*same, at=size(storage_gb=(0, 10, 10**12))).flip is None


def test_flip_that_leaves_nothing_that_fits() -> None:
    limits = [limit("storage_gb", "12"), limit("transfer_gb", "50")]
    flip = run(tool("ash", price("5"), limits=limits), at=size(storage_gb=(1, 10, 40))).flip
    assert flip
    assert (flip.to_value, flip.new_pick) == (Decimal("12.01"), None)
    assert flip.sentence.endswith("nothing fits any more.")


def test_flip_into_a_tie_says_so() -> None:
    limits = [limit("storage_gb", "12"), limit("transfer_gb", "1000")]
    flip = run(
        tool("ash", price("1"), limits=limits),
        tool("birch", price("2")),
        tool("cedar", price("2")),
        at=size(storage_gb=(10, 10, 30)),
    ).flip
    assert flip and flip.to_value == Decimal("12.01")
    assert (flip.new_pick, flip.tied) == (None, ["birch/plan", "cedar/plan"])
    assert flip.sentence.endswith("Birch Plan and Cedar Plan tie for first place.")


def test_no_flip_outside_the_likely_range() -> None:
    limits = [limit("storage_gb", "12"), limit("transfer_gb", "50")]
    plan = tool("ash", price("5"), limits=limits)
    assert run(plan, at=size(storage_gb=(1, 10, 12))).flip is None
    assert run(plan, at=size(storage_gb=10)).flip is None


def test_flip_when_a_bill_passes_a_budget() -> None:
    plan = tool("ash", use("storage_gb", "0.5"))
    flip = run(plan, needs=[budget("8")], at=size(storage_gb=(1, 10, 40))).flip
    assert flip and (flip.to_value, flip.new_pick) == (Decimal("16.01"), None)


def test_open_questions_that_change_the_pick() -> None:
    # As for keeper.sh: "no amount changes it", while one answer did.
    ash = tool("ash", price("1"), postgres=True, docker=False, mysql=False, websockets=None)
    birch = tool("birch", price("2"), postgres=True, docker=True, mysql=False, websockets=True)
    cedar = tool("cedar", price("2"), postgres=True, docker=True, mysql=False, websockets=False)
    tools = [ash, birch, cedar]
    asked = must("pgvector", "nice").model_copy(update={"question": "Is it?"})
    needs = [
        *(must(f, "unknown") for f in ("postgres", "docker", "mysql", "websockets")),
        asked,
        must("backups", "nice"),
        must("eu_region", "not_needed"),
        must("us_region", "unknown").model_copy(update={"categories": ["server"]}),
        budget("0.5", "unknown"),
    ]
    decision = run(*tools, needs=needs)
    assert [(n.need_id, n.new_pick, n.sentence) for n in decision.open_needs] == [
        (
            "docker",
            None,
            "If you need “docker”, Birch Plan and Cedar Plan tie for first place at $2.00 a month.",
        ),
        ("mysql", None, "If you need “mysql”, nothing fits any more."),
        (
            "websockets",
            "birch/plan",
            "If you need “websockets”, the pick becomes Birch Plan at $2.00 a month, "
            "of the plans proven to fit.",
        ),
        ("pgvector", None, "If you need “pgvector”, no plan is proven to fit any more."),
    ]
    # Said once, not in the summary too.
    assert decision.summary == "Ash Plan costs the least of the plans that fit: $1.00 a month."
    # With no fit, one more must changes nothing.
    assert not run(*tools, needs=[must("backups"), must("docker", "unknown")]).open_needs


@pytest.mark.parametrize("category", get_args(Category))
def test_open_questions_agree_with_answering_them(category: Category) -> None:
    """The real price list, every question open, at each size."""
    tools, sizes = [x.product for x in listings().values()], sizes_for(category)
    checked = [plan.prices_checked_at for tool in tools for plan in tool.plans]
    now = max(at for at in checked if at)
    features = {f for t in tools if t.category == category for p in t.plans for f in p.features}
    needs = [
        must(f, "unknown").model_copy(update={"categories": [category]})
        for f in get_args(Feature)
        if f in features
    ]
    for at in sizes:
        asked = DecisionInputs(category=category, needs=needs, size=at)
        decision = decide(tools, asked, sizes, now)
        expected: dict[str, tuple[str | None, bool]] = {}
        for need in needs:
            yes = [n.model_copy(update={"level": "must"}) if n is need else n for n in needs]
            answer = decide(tools, asked.model_copy(update={"needs": yes}), sizes, now)
            if _winners(answer) != _winners(decision):
                expected[need.id] = (answer.pick, answer.outcome == "no_verified_fit")
        assert expected == {
            n.need_id: (n.new_pick, "nothing fits" in n.sentence) for n in decision.open_needs
        }


def _winners(decision: Decision) -> set[str]:
    return {decision.pick} if decision.pick else set(decision.tied)


def test_flip_agrees_with_trying_every_step() -> None:
    """Random tools with credits, minimums, limits, steps and free amounts. Walk 0.01 at a time
    and compare."""
    rng = random.Random(7)
    flips = 0
    for _ in range(60):
        tools: list[Product] = []
        for id in ("ash", "birch", "cedar"):
            past = rng.choice(["cutoff", "pay_as_you_go", "unknown"])
            prices = [price(str(rng.randint(0, 3)))]
            if past != "cutoff" or rng.random() < 0.5:
                usd = rng.choice(["0", "1", "1.5", "3"])
                smallest = rng.choice([None, "0.1"])
                prices.append(
                    sold(usd, rng.choice(["0.25", "0.33554432", None]), "0.5", smallest)
                    if rng.random() < 0.5
                    else use("storage_gb", usd)
                )
                if rng.random() < 0.5:
                    prices.append(price("1", "credit", offsets="storage_gb"))
            if rng.random() < 0.3:
                prices.append(price("2", "credit", id="whole"))
            if rng.random() < 0.3:
                target = rng.choice([None, prices[-1].id if prices[-1].kind == "usage" else None])
                prices.append(price(None, "credit", id="unknown", offsets=target))
            if rng.random() < 0.3:
                prices.append(price(str(rng.randint(1, 4)), "minimum"))
            stated = limit("storage_gb", str(rng.randint(1, 8) / 4), past)
            transfer = limit("transfer_gb", str(rng.choice([15, 20, 30])))
            free = price(rng.choice(["1", "2.5", None])).price if rng.random() < 0.3 else None
            tools.append(tool(id, *prices, limits=[stated, transfer], free=free))
        needs = [budget("4")] if rng.random() < 0.3 else []
        start = Decimal(rng.randint(20, 180)) / 100
        decision = run(*tools, needs=needs, at=size(storage_gb=(0, start, 2)))
        before = _winners(decision)

        expected: Decimal | None = None
        for step in range(1, 201):
            for there in (start - Decimal(step) / 100, start + Decimal(step) / 100):
                if expected is None and 0 <= there <= 2:
                    after = _winners(run(*tools, needs=needs, at=size(storage_gb=there)))
                    still = before <= after if len(before) == 1 else before == after
                    if not still and not (len(before) > 1 and len(after) > 1):
                        expected = there
        found = decision.flip.to_value if decision.flip else None
        if decision.flip:
            there = _winners(run(*tools, needs=needs, at=size(storage_gb=found)))
            named = [decision.flip.new_pick] if decision.flip.new_pick else decision.flip.tied
            assert set(named) == there
        if found is None or expected is None:
            assert found == expected
        else:  # The same distance up or down is equally near
            assert abs(found - start) == abs(expected - start)
            flips += 1
    assert flips > 20
