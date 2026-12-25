"""Prices for payments, users, emails and tokens, and prices that change with use. The vendors are
invented, and each bill was worked out by hand."""

import random
from decimal import Decimal
from fractions import Fraction
from typing import Any

import pytest
from pydantic import ValidationError

from stack_finder.rules import decide
from stack_finder.shapes import (
    KEY_METRICS,
    ONLY_WHEN_USED,
    Category,
    Decision,
    DecisionInputs,
    Feature,
    Metric,
    Need,
    PlanResult,
    Price,
    Product,
    Size,
)
from stack_finder.sizes import SIZES, for_category, sizes_for

from .test_rules import NOW, limit, must, price, steps, tool, use


def share(percent: str | None, usd: str | None = None, **rest: Any) -> Price:
    """A percentage of each payment, and `usd` on top."""
    whole = use("payments", usd, percent=steps(percent), **rest)
    return whole if usd else whole.model_copy(update={"price": None})


def band(
    metric: Metric, usd: str, above: str | None = None, up_to: str | None = None, **rest: Any
) -> Price:
    ends = {k: steps(v) for k, v in (("above", above), ("up_to", up_to)) if v is not None}
    return use(metric, usd, id=f"from {above or 0}", **ends, **rest)


def run(
    category: Category, *tools: Product, needs: tuple[Need, ...] = (), **amounts: Any
) -> Decision:
    """The launch size with other amounts: a number, or (low, value, high)."""
    usage = {m: {"value": 0, "low": 0, "high": 0} for m in for_category(SIZES[2], category).usage}
    for metric, given in amounts.items():
        low, value, high = given if isinstance(given, tuple) else (given, given, given)
        usage[metric] = {"low": low, "value": value, "high": high}  # type: ignore[index]
    size = Size.model_validate({"name": "launch", "label": "Launch", "usage": usage})
    asked = DecisionInputs(category=category, needs=list(needs), size=size)
    return decide(list(tools), asked, [size], NOW)


def of(category: Category, id: str, *prices: Price, **rest: Any) -> Product:
    return tool(id, *prices, category=category, limits=rest.pop("limits", []), **rest)


def only(category: Category, *prices: Price, limits: Any = (), **amounts: Any) -> PlanResult:
    return run(category, of(category, "ash", *prices, limits=list(limits)), **amounts).results[0]


# --- Bills, on both sides of each edge -----------------------------------------

FEES = [price("0"), share("2.9", "0.30")]
USERS = [
    band("monthly_users", "0", up_to="50000"),
    band("monthly_users", "0.0055", above="50000", up_to="100000"),
    band("monthly_users", "0.0046", above="100000"),
]
EMAILS = [price("20"), use("emails", "0.90", units=Decimal("0.001"))]
INCLUDED = [limit("emails", "50000", "pay_as_you_go")]
TOKENS = [use("input_mtok", "3"), use("output_mtok", "15")]
TIB = Decimal("1099.511627776")
PER_GIB = 1 / Decimal("1.073741824")
TRANSFER = [
    band("transfer_gb", "0.09", up_to=str(10 * TIB), units=PER_GIB),
    band("transfer_gb", "0.05", above=str(10 * TIB), units=PER_GIB),
]


@pytest.mark.parametrize(
    ("category", "prices", "limits", "amounts", "usd"),
    [
        # 1,000 x ($0.30 + 2.9% of $30)
        ("payments", FEES, [], {"payments": 1000, "payment_usd": 30}, "1170"),
        ("payments", FEES, [], {"payments": 0, "payment_usd": 30}, "0"),
        ("payments", FEES, [], {"payments": 1, "payment_usd": 0}, "0.30"),
        ("payments", [share("5")], [], {"payments": 1000, "payment_usd": 30}, "1500"),
        # Two prices for the same payment: 2.9% + $0.30, and 0.7% more for a subscription.
        (
            "payments",
            [*FEES, share("0.7", id="subscriptions")],
            [],
            {"payments": 100, "payment_usd": 10},
            "66",
        ),
        ("logins", USERS, [], {"monthly_users": 50_000}, "0"),
        ("logins", USERS, [], {"monthly_users": 50_001}, "0.0055"),
        ("logins", USERS, [], {"monthly_users": 100_000}, "275"),
        ("logins", USERS, [], {"monthly_users": 100_001}, "275.0046"),
        ("logins", USERS, [], {"monthly_users": 200_000}, "735"),
        ("email", EMAILS, INCLUDED, {"emails": 50_000}, "20"),
        ("email", EMAILS, INCLUDED, {"emails": 50_001}, "20.0009"),
        ("email", EMAILS, INCLUDED, {"emails": 100_000}, "65"),
        # What is included covers part of a band: 60,000 to 80,000, then 5,000 more.
        (
            "email",
            [band("emails", "0.002", up_to="80000"), band("emails", "0.001", above="80000")],
            [limit("emails", "60000", "pay_as_you_go")],
            {"emails": 85_000},
            "45",
        ),
        ("ai_models", TOKENS, [], {"input_mtok": 200, "output_mtok": 40}, "1200"),
        ("ai_models", TOKENS, [], {"input_mtok": "0.2", "output_mtok": "0.05"}, "1.35"),
        # A database whose price for data transfer drops past 10 TiB: 10,240 GiB, then 100 GiB.
        ("database", TRANSFER, [limit("storage_gb", "9")], {"transfer_gb": 10 * TIB}, "921.6"),
        (
            "database",
            TRANSFER,
            [limit("storage_gb", "9")],
            {"transfer_gb": 10 * TIB + 100 / PER_GIB},
            "926.6",
        ),
    ],
)
def test_bills(
    category: Category, prices: list[Price], limits: Any, amounts: Any, usd: str
) -> None:
    bill = only(category, *prices, limits=limits, **amounts).bill
    assert bill.missing == []
    assert bill.usd is not None and round(bill.usd, 12) == Decimal(usd)
    assert round(sum(line.usd for line in bill.lines), 12) == Decimal(usd)


@pytest.mark.parametrize(
    ("category", "prices", "limits", "amounts", "missing"),
    [
        (
            "payments",
            [share(None, "0.30")],
            [],
            {"payments": 1},
            'The percentage of "usage" is not stated',
        ),
        ("payments", [price("9")], [], {"payments": 1}, "Payments limit is not stated"),
        ("email", [price("9")], [], {"emails": 1}, "Emails limit is not stated"),
        (
            "email",
            [band("emails", "1", up_to="5")],
            [],
            {"emails": 6},
            "The price past 5 emails a month is not stated",
        ),
        (
            "email",
            [band("emails", "1", up_to="5"), band("emails", "1", above="7")],
            [],
            {"emails": 8},
            "The price past 5 emails a month is not stated",
        ),
        (
            "logins",
            [use("monthly_users", "0")],
            [],
            {"sso_connections": 1},
            "Company sign-in limit is not stated",
        ),
        ("ai_models", TOKENS[:1], [], {"input_mtok": 1}, "Output tokens limit is not stated"),
    ],
)
def test_a_price_that_is_not_known_is_never_free(
    category: Category, prices: list[Price], limits: Any, amounts: Any, missing: str
) -> None:
    result = only(category, *prices, limits=limits, **amounts)
    assert (result.status, result.bill.usd) == ("missing_proof", None)
    assert result.bill.missing == [missing]


def test_a_band_whose_end_is_not_known() -> None:
    first = use("emails", "1", id="first", above=steps("5"), up_to=NOT_KNOWN)
    prices = [band("emails", "0", up_to="5"), first]
    assert only("email", *prices, emails=5).bill.usd == 0
    assert only("email", *prices, emails=6).bill.missing == ['Where "first" ends is not stated']


NOT_KNOWN = steps(None)


@pytest.mark.parametrize(
    "bad",
    [
        {"kind": "usage", "metric": "emails", "percent": steps("2")},
        {"kind": "fixed", "up_to": steps("2")},
        {"kind": "usage", "metric": "emails", "above": steps("5"), "up_to": steps("5")},
        {"kind": "usage", "metric": "emails", "above": steps("5"), "sold_in": steps("5")},
        {"kind": "usage", "metric": "payments", "percent": steps("5"), "sold_in": steps("5")},
    ],
)
def test_shapes_that_mean_nothing(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        price("1", **bad)
    with pytest.raises(ValidationError):
        Price(id="none", label="None", kind="usage", metric="payments", price=None)


def test_a_tool_uses_only_the_amounts_of_its_category() -> None:
    with pytest.raises(ValidationError, match="is not used for email"):
        of("email", "ash", use("payments", "1"))
    with pytest.raises(ValidationError, match="does not set every amount"):
        DecisionInputs(category="email", needs=[], size=sizes_for("logins")[0])


# --- What fits ------------------------------------------------------------------


def test_the_longest_prompt_and_the_busiest_day_must_fit() -> None:
    small = of("ai_models", "ash", *TOKENS, limits=[limit("prompt_ktok", "128")])
    decision = run("ai_models", small, input_mtok=1, output_mtok=1, prompt_ktok=200)
    assert decision.results[0].reasons == [
        "Needs 200 thousand tokens in one prompt. This plan takes up to 128 thousand tokens."
    ]
    daily = [limit("emails_per_day", "100")]
    result = only("email", use("emails", "0"), limits=daily, emails=300, emails_per_day=101)
    assert result.reasons == ["Needs 101 emails in one day. This plan stops at 100 emails."]


def test_past_a_size_the_next_one_is_another_plan() -> None:
    sizes = [limit("monthly_users", "500", "next_size")]
    result = only("logins", price("35"), limits=sizes, monthly_users=501)
    assert (result.status, result.bill.usd) == ("fails", 35)
    assert result.reasons == [
        "Needs 501 users a month. This plan is for up to 500 users, "
        "and past that you pay for the next size."
    ]
    assert result.breaks_first and result.breaks_first.past_limit == "next_size"
    assert only("logins", price("35"), limits=sizes, monthly_users=500).status == "fits"


def test_teams_count_only_when_they_are_a_must() -> None:
    need = must("organizations").model_copy(update={"categories": ["logins"]})
    free = use("monthly_users", "0")
    ash = of("logins", "ash", free, limits=[limit("teams", "100")], organizations=True)
    birch = of("logins", "birch", price("9"), free, use("teams", "0"), organizations=True)
    cedar = of("logins", "cedar", price("12"), free, organizations=True)
    without = run("logins", ash, birch, cedar, teams=(1, 101, 500))
    assert (without.pick, without.flip) == ("ash/plan", None)
    assert not without.results[0].reasons
    counted = run("logins", ash, birch, cedar, needs=(need,), teams=(1, 101, 500))
    assert counted.pick == "birch/plan"
    found = {r.product_id: r.reasons for r in counted.results}
    assert found["ash"] == ["Needs 101 teams. This plan stops at 100 teams."]
    assert found["cedar"] == ["Teams limit is not stated."]
    assert flip_of(counted) == ("teams", 100, "ash/plan", [])


def test_company_sign_in_as_a_must_counts_one_company() -> None:
    need = must("enterprise_sso").model_copy(update={"categories": ["logins"]})
    free = use("monthly_users", "0")
    ash = of("logins", "ash", free, use("sso_connections", "125"), enterprise_sso=True)
    birch = of("logins", "birch", price("99"), free, enterprise_sso=True)
    assert run("logins", ash, birch).pick == "ash/plan"  # $0, and birch needs no such price
    decision = run("logins", ash, birch, needs=(need,))
    bills = {r.product_id: r.bill.usd for r in decision.results}
    assert bills == {"ash": 125, "birch": None}  # what birch asks for a company is not known
    assert decision.pick == "ash/plan"
    assert "This price counts 1 company with their own sign-in" in decision.summary
    # Some charge for each person who signs in that way, and not for each company.
    cedar = of(
        "logins",
        "cedar",
        free,
        use("sso_connections", "0"),
        use("sso_users", "0.015"),
        limits=[limit("sso_users", "50", "pay_as_you_go")],
        enterprise_sso=True,
    )
    for people, usd in ((0, "0"), (50, "0"), (60, "0.15")):
        found = run("logins", cedar, needs=(need,), sso_users=people).results[0]
        assert found.bill.usd == Decimal(usd)


def test_an_open_question_says_the_amounts_that_its_price_counts() -> None:
    # As for petdex: "becomes Google Identity Platform at $0.00 a month", for one company with one
    # person.
    def sentences(category: Category, feature: Feature, prices: list[Price], **amounts: Any):
        need = must(feature, "unknown").model_copy(update={"categories": [category]})
        key = [use(m, "0") for m in KEY_METRICS[category] if m not in ONLY_WHEN_USED]
        ash = of(category, "ash", *key, *prices, **{feature: False})
        birch = of(category, "birch", price("1"), *key, *prices, **{feature: True})
        found = run(category, ash, birch, needs=(need,), **amounts).open_needs
        return [n.sentence.partition("a month.")[2] for n in found]

    company = [use("sso_connections", "0"), use("sso_users", "0")]
    one = " That price counts 1 company with their own sign-in and 1 person signing in through a "
    assert sentences("logins", "enterprise_sso", company) == [one + "company."]
    assert sentences("logins", "enterprise_sso", company[:1]) == [one.partition(" and")[0] + "."]
    # The person set these amounts, or no must adds one.
    assert sentences("logins", "enterprise_sso", company, sso_connections=1, sso_users=2) == [""]
    assert sentences("logins", "passkeys", company) == [""]
    teams = [use("teams", "0")]
    assert sentences("logins", "organizations", teams, teams=100) == [
        " That price counts 100 teams."
    ]
    hours = [use("active_hours", "0.01")]
    assert sentences("database", "always_on", hours, active_hours=270) == [
        " That price counts 730 hours of busy time."
    ]
    each = [price("3", id="each", per_process=True)]
    assert sentences("app_hosting", "background_workers", each) == [
        " That price counts 2 processes of the same size."
    ]


def test_a_tie_says_the_amounts_that_its_price_counts() -> None:
    need = must("enterprise_sso").model_copy(update={"categories": ["logins"]})
    tools = [
        of(
            "logins",
            id,
            use("monthly_users", "0"),
            use("sso_connections", "5"),
            enterprise_sso=True,
        )
        for id in ("ash", "birch")
    ]
    decision = run("logins", *tools, needs=(need,))
    assert decision.outcome == "tie"
    assert "These prices count 1 company with their own sign-in, as" in decision.summary


def test_a_size_saved_before_an_amount_was_added_still_opens() -> None:
    size = sizes_for("logins")[0].model_dump(mode="json")
    del size["usage"]["sso_users"], size["usage"]["teams"]
    opened = Size.model_validate(size)
    # No teams, so that a saved pick and its bill stay as they were.
    assert opened.usage["sso_users"].high == opened.usage["teams"].high == 0
    assert opened.usage["monthly_users"] == sizes_for("logins")[0].usage["monthly_users"]


def test_no_starting_size_can_be_nudged_to_nothing() -> None:
    # A tip would say "At 0 payments a month ...".
    for size in SIZES:
        assert not [m for m, x in size.usage.items() if x.low == 0 < x.high], size.name


def test_ai_models_say_what_was_not_compared() -> None:
    note = "This compares price, limits and stated features, not how good the answers are."
    ash = of("ai_models", "ash", *TOKENS)
    birch = of("ai_models", "birch", *TOKENS)
    used: dict[str, Any] = {"input_mtok": 1, "output_mtok": 1}
    assert run("ai_models", ash, **used).summary.endswith(note)
    assert run("ai_models", ash, birch, **used).summary.endswith(note)  # a tie
    assert note in run("ai_models", of("ai_models", "ash", price(None))).summary
    assert note not in run("email", of("email", "ash", use("emails", "1")), emails=1).summary


# --- What would change the pick ---------------------------------------------------


def flip_of(decision: Decision) -> tuple[str, Decimal, str | None, list[str]] | None:
    flip = decision.flip
    return flip and (flip.metric, flip.to_value, flip.new_pick, flip.tied)


def test_a_flip_and_a_tie_for_each_new_price() -> None:
    # $0.30 + 2.8% and 4% cost the same for a payment of $25.
    both, half = of("payments", "ash", share("2.8", "0.30")), of("payments", "birch", share("4"))
    decision = run("payments", both, half, payments=1000, payment_usd=(10, 30, 50))
    assert decision.pick == "ash/plan"
    assert flip_of(decision) == ("payment_usd", Decimal("24.99"), "birch/plan", [])
    assert decision.flip and decision.flip.sentence == (
        "At $24.99 for an average payment instead of $30.00, the pick becomes Birch Plan."
    )
    tie = run("payments", both, half, payments=1000, payment_usd=(10, 25, 50))
    assert (tie.outcome, tie.tied) == ("tie", ["ash/plan", "birch/plan"])
    assert flip_of(tie) == ("payment_usd", Decimal("24.99"), "birch/plan", [])

    # $20 with 50,000 included and $0.90 for 1,000 more, or $0.50 for every 1,000: level at
    # 40,000 for $20, and again at 62,500 for $31.25.
    past = band("emails", "0.90", above="50000", units=Decimal("0.001"))
    ash = of("email", "ash", price("20"), band("emails", "0", up_to="50000"), past)
    birch = of("email", "birch", use("emails", "0.50", units=Decimal("0.001")))
    decision = run("email", ash, birch, emails=(10_000, 45_000, 100_000))
    assert decision.pick == "ash/plan"
    assert flip_of(decision) == ("emails", Decimal(39_999), "birch/plan", [])
    decision = run("email", ash, birch, emails=(45_000, 60_000, 100_000))
    assert flip_of(decision) == ("emails", Decimal(62_501), "birch/plan", [])
    tie = run("email", ash, birch, emails=(10_000, 40_000, 100_000))
    assert tie.outcome == "tie"
    assert flip_of(tie) == ("emails", Decimal(39_999), "birch/plan", [])

    # Users: free up to 50,000 and then two bands, or $300 for any number. Level at 105,434.78.
    ash, birch = (
        of("logins", "ash", *USERS),
        of("logins", "birch", price("300"), use("monthly_users", "0")),
    )
    decision = run("logins", ash, birch, monthly_users=(5000, 90_000, 200_000))
    assert flip_of(decision) == ("monthly_users", Decimal(105_435), "birch/plan", [])
    level = of("logins", "birch", price("275"), use("monthly_users", "0"))
    assert run("logins", ash, level, monthly_users=100_000).outcome == "tie"

    # Tokens: $3 in and $15 out, or $5 for both. Level when there is 5 times as much input.
    ash, birch = (
        of("ai_models", "ash", *TOKENS),
        of("ai_models", "birch", use("input_mtok", "5"), use("output_mtok", "5")),
    )
    decision = run("ai_models", ash, birch, input_mtok=(50, 210, 400), output_mtok=40)
    assert decision.pick == "ash/plan"
    assert flip_of(decision) == ("input_mtok", Decimal("199.99"), "birch/plan", [])
    assert run("ai_models", ash, birch, input_mtok=200, output_mtok=40).outcome == "tie"


def test_bands_and_shares_agree_with_trying_every_amount() -> None:
    """Random tools with bands, gaps, included amounts, credits, minimums and limits."""
    rng = random.Random(11)
    flips = {"emails": 0, "payment_usd": 0}
    for i in range(110):
        category: Category = "email" if i % 2 else "payments"
        metric: Metric = "emails" if i % 2 else "payment_usd"
        grain = Fraction(1) if i % 2 else Fraction(1, 100)
        tools: list[Product] = []
        for id in ("ash", "birch", "cedar"):
            prices = [price(str(rng.randint(0, 12)))]
            limits: list[Any] = []
            if category == "email":
                edge = rng.randint(5, 40)
                second = edge + rng.choice([0, 0, 0, 6])  # sometimes a gap
                prices.append(band("emails", rng.choice(["0", "0.5", "1"]), up_to=str(edge)))
                prices.append(band("emails", rng.choice(["0.1", "0.25", "2"]), above=str(second)))
                if rng.random() < 0.3:
                    offsets = prices[-1].id
                    prices.append(price("3", "credit", offsets=offsets))
                if rng.random() < 0.3:
                    limits.append(limit("emails", str(rng.randint(1, 60)), "pay_as_you_go"))
                if rng.random() < 0.3:
                    limits.append(limit("emails", str(rng.randint(40, 80))))
            else:
                percent = str(rng.randint(5, 60))
                prices.append(share(percent, rng.choice([None, "0.5", "1"])))
            if rng.random() < 0.3:
                prices.append(price(str(rng.randint(5, 20)), "minimum"))
            if rng.random() < 0.3:
                prices.append(price("2", "credit", id="whole"))
            tools.append(of(category, id, *prices, limits=limits))
        top = 80 if i % 2 else 2
        start = rng.randint(1, int(top / grain) - 1) * grain
        more = {} if i % 2 else {"payments": 10}

        def at(amount: Any) -> Decision:
            return run(category, *tools, **more, **{metric: amount})  # noqa: B023

        exact = Decimal(start.numerator) / start.denominator
        decision = at((0, exact, top))
        before = {decision.pick} if decision.pick else set(decision.tied)
        expected: Fraction | None = None
        for step in range(1, int(top / grain) + 1):
            for there in (start - step * grain, start + step * grain):
                if expected is None and 0 <= there <= top:
                    other = at(Decimal(there.numerator) / there.denominator)
                    after = {other.pick} if other.pick else set(other.tied)
                    still = before <= after if len(before) == 1 else before == after
                    if not still and not (len(before) > 1 and len(after) > 1):
                        expected = there
            if expected is not None:
                break
        found = decision.flip and Fraction(decision.flip.to_value)
        if found is None or expected is None:
            assert found == expected
        else:
            assert abs(found - start) == abs(expected - start)
            flips[metric] += 1
    assert min(flips.values()) > 10
