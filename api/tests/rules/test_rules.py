"""Every tool here is made up. Amounts are small so each answer can be checked by hand."""

import random
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

from stack_finder.rules import decide
from stack_finder.sample import sample_decisions, sample_report
from stack_finder.shapes import (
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

NOW = datetime(2026, 12, 22, 15, tzinfo=UTC)
QUOTE = Evidence(quote="as quoted", url="https://a.example.com", section="Pro", checked_at=NOW)


def price(usd: str | None, kind: Any = "fixed", id: str | None = None, **rest: Any) -> Price:
    fact = MoneyFact(status="unknown")
    if usd is not None:
        money = Money(amount=Decimal(usd), currency="USD", usd=Decimal(usd))
        fact = MoneyFact(status="verified", value=money, evidence=[QUOTE])
    return Price(id=id or rest.get("metric", kind), label=id or kind, kind=kind, price=fact, **rest)


def use(metric: Metric, usd: str | None, **rest: Any) -> Price:
    return price(usd, "usage", metric=metric, **rest)


def limit(metric: Metric, value: str | None, past: Any = "cutoff") -> Limit:
    amount = NumberFact(status="unknown")
    if value is not None:
        amount = NumberFact(status="verified", value=Decimal(value), evidence=[QUOTE])
    after = PastLimitFact(status="unknown")
    if past != "unknown":
        after = PastLimitFact(status="verified", value=past, evidence=[QUOTE])
    machine = metric in ("memory_gb", "vcpu")
    return Limit(metric=metric, value=amount, past_limit=None if machine else after)


def tool(
    id: str,
    *prices: Price,
    limits: list[Limit] | None = None,
    checked: datetime | None = NOW,
    category: Category = "database",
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
    assert found.reasons == ["postgres: not supported."]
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
    assert decision.summary == "No verified fit. Plans checked: 1 ruled out."
    assert decision.results[0].chart == {}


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


def _winners(decision: Decision) -> set[str]:
    return {decision.pick} if decision.pick else set(decision.tied)


def test_flip_agrees_with_trying_every_step() -> None:
    """Random tools with credits, minimums and limits. Walk 0.01 at a time and compare."""
    rng = random.Random(7)
    flips = 0
    for _ in range(60):
        tools: list[Product] = []
        for id in ("ash", "birch", "cedar"):
            past = rng.choice(["cutoff", "pay_as_you_go", "unknown"])
            prices = [price(str(rng.randint(0, 3)))]
            if past != "cutoff" or rng.random() < 0.5:
                prices.append(use("storage_gb", rng.choice(["0", "1", "1.5", "3"])))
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
            tools.append(tool(id, *prices, limits=[stated, transfer]))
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
