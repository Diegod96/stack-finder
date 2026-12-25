"""The real price list of payment services: its facts, its bills and who it picks."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from stack_finder.prices.vendors import listings
from stack_finder.projects.needs import build_needs
from stack_finder.rules import decide
from stack_finder.shapes import Decision, DecisionInputs, Feature, FeatureTest, Need, Size

from .proof import check_fact, check_note, saved_pages

PAGES = saved_pages("payments_pages.md")
TOOLS = [x.product for x in listings().values() if x.product.category == "payments"]

# product, its plans (all of them when empty), part of the plan, value, words the quote must hold
CASES: list[tuple[str, str, str, object, str]] = [
    ("stripe", "", "price card", ("0.30", 1), "2.9% + $0.30"),
    ("stripe", "", "percent card", Decimal("2.9"), "domestic cards"),
    ("stripe", "payments-billing", "percent billing", Decimal("0.7"), "of subscription volume"),
    ("stripe", "payments", "feature subscriptions", False, "Available with Billing"),
    ("stripe", "payments-billing", "feature subscriptions", True, "Power subscriptions"),
    ("stripe", "payments", "feature usage_billing", False, "With Stripe Billing"),
    ("stripe", "payments-billing", "feature usage_billing", True, "With Stripe Billing"),
    ("stripe", "", "feature merchant_of_record", False, "Your business"),
    ("stripe", "", "feature marketplace_payouts", True, "split payments"),
    ("paddle", "", "price checkout", ("0.50", 1), "5% + 50¢"),
    ("paddle", "", "percent checkout", Decimal(5), "5% + 50¢"),
    ("paddle", "", "feature subscriptions", True, "recurring billing"),
    ("paddle", "", "feature usage_billing", True, "metered usage"),
    ("paddle", "", "feature merchant_of_record", True, "submit sales tax returns"),
    ("paddle", "", "feature marketplace_payouts", False, "digital marketplaces"),
    ("polar", "starter", "price base", ("0", 1), "| Free |"),
    ("polar", "starter", "price payment", ("0.50", 1), "5% + 50¢"),
    ("polar", "starter", "percent payment", Decimal(5), "5% + 50¢"),
    ("polar", "pro", "price base", ("20", 1), "$20 /mo"),
    ("polar", "pro", "price payment", ("0.40", 1), "3.8% + 40¢"),
    ("polar", "pro", "percent payment", Decimal("3.8"), "3.8% + 40¢"),
    ("polar", "growth", "price base", ("100", 1), "$100 /mo"),
    ("polar", "growth", "price payment", ("0.35", 1), "3.6% + 35¢"),
    ("polar", "growth", "percent payment", Decimal("3.6"), "3.6% + 35¢"),
    ("polar", "scale", "price base", ("400", 1), "$400 /mo"),
    ("polar", "scale", "price payment", ("0.30", 1), "3.4% + 30¢"),
    ("polar", "scale", "percent payment", Decimal("3.4"), "3.4% + 30¢"),
    ("polar", "", "feature subscriptions", True, "Each renewal"),
    ("polar", "", "feature usage_billing", True, "the usage a meter records"),
    ("polar", "", "feature merchant_of_record", True, "Polar's job, not yours"),
    ("polar", "", "feature marketplace_payouts", False, "marketplaces"),
    ("creem", "", "price base", ("0", 1), "Monthly fees $0"),
    ("creem", "", "price payment", ("0.40", 1), "$0.40 USD"),
    ("creem", "", "percent payment", Decimal("3.9"), "3.9%+40¢"),
    ("creem", "", "feature subscriptions", True, "Subscription management"),
    ("creem", "", "feature usage_billing", True, "Usage-based billing"),
    ("creem", "", "feature merchant_of_record", True, "sales tax collection"),
    ("creem", "", "feature marketplace_payouts", False, "operate marketplaces"),
    ("paypal", "checkout cards", "price payment", ("0.49", 1), "0.49 USD"),
    ("paypal", "expanded", "price payment", ("0.29", 1), "0.29 USD"),
    ("paypal", "checkout", "percent payment", Decimal("3.49"), "PayPal Checkout | 3.49%"),
    ("paypal", "cards", "percent payment", Decimal("2.99"), "Card Payments | 2.99%"),
    ("paypal", "expanded", "percent payment", Decimal("2.89"), "Card Payments | 2.89%"),
    ("paypal", "checkout", "feature subscriptions", True, "at regular intervals"),
    ("paypal", "cards expanded", "feature subscriptions", False, "already built into"),
    ("paypal", "cards expanded", "feature subscriptions", False, "3.49% + $0.49 per USD"),
    ("paypal", "checkout", "feature usage_billing", True, "based on usage or consumption"),
    ("paypal", "checkout", "feature usage_billing", True, "buyers and merchants in the United"),
    ("paypal", "cards", "feature usage_billing", False, "based on usage or consumption"),
    ("paypal", "cards", "feature usage_billing", False, "3.49% + $0.49 per USD"),
    ("paypal", "", "feature merchant_of_record", False, "solely your responsibility"),
    ("paypal", "", "feature marketplace_payouts", True, "for your marketplace"),
    ("paypal", "", "feature marketplace_payouts", True, "PayPal Checkout and Expanded Checkout"),
]


@pytest.mark.parametrize(("product", "plans", "where", "value", "words"), CASES)
def test_the_page_says_it(product: str, plans: str, where: str, value: object, words: str) -> None:
    check_fact(PAGES, product, plans, where, value, words)


def test_what_no_page_says_is_unknown() -> None:
    unknown = {
        (plan.id, name)
        for tool in TOOLS
        for plan in tool.plans
        for name, fact in plan.features.items()
        if fact.value is None and fact.note
    }
    # PayPal states no fee for a saved card that your own code charges later.
    assert unknown == {("paypal/expanded", "usage_billing")}


# product, plans, part of the plan, what its note must say, words its proof must hold. For every
# tool: what a foreign card costs, if the fee is also taken on sales tax, and paying out the money.
NOTES = [
    (
        "stripe",
        "",
        "good_to_know 0",
        "from another country cost 1.5% more",
        "1.5% for international",
    ),
    ("stripe", "", "good_to_know 1", "fee is also taken on the sales tax", "110.00 + 0.30 USD"),
    ("stripe", "", "good_to_know 2", "your bank is free", "initiate normal payouts"),
    (
        "paddle",
        "",
        "good_to_know 0",
        "no extra fee for cards from another country",
        "No added costs",
    ),
    (
        "paddle",
        "",
        "good_to_know 1",
        "fee is also taken on the sales tax",
        "price paid by the Buyer",
    ),
    ("paddle", "", "good_to_know 2", "costs $15", "wire fee of $/€/£15"),
    ("polar", "", "good_to_know 0", "from outside the US cost 1.5% more", "issued outside the US"),
    ("polar", "", "good_to_know 1", "fee is also taken on the sales tax", "tax included"),
    (
        "polar",
        "",
        "good_to_know 2",
        "costs $2 a month and 0.25% + $0.25",
        "0.25% + $0.25 per payout",
    ),
    (
        "creem",
        "",
        "good_to_know 0",
        "from another country cost nothing more",
        "No international card",
    ),
    ("creem", "", "good_to_know 1", "fee is also taken on the sales tax", "total order value"),
    ("creem", "", "good_to_know 2", "costs $7 or 1%", "7 USD/EUR or 1%"),
    ("paypal", "", "good_to_know 0", "from another country cost 1.5% more", "1.50%"),
    ("paypal", "", "good_to_know 0", "does not say if its fee is also taken on the sales tax", ""),
    ("paypal", "", "good_to_know 1", "your bank is free", "No Fee"),
    ("paypal", "expanded", "good_to_know 2", "PayPal must approve", "approval by PayPal"),
    ("paypal", "expanded", "good_to_know 2", "chargebacks", "you'll handle refunds, chargebacks"),
    (
        "paypal",
        "checkout",
        "feature usage_billing",
        "Only when you and the buyer are in the US",
        "",
    ),
    ("paypal", "cards expanded", "feature subscriptions", "a one-time card payment", ""),
    ("paypal", "cards", "feature usage_billing", "each one then costs 3.49%", ""),
    ("paypal", "expanded", "price payment", "costs 3.49% + $0.49", "| 0.49 USD"),
    ("stripe", "", "feature merchant_of_record", "for 3.5% more", "3.5% Managed Payments fee"),
    ("stripe", "", "feature merchant_of_record", "0.5% of each payment", "0.5% per transaction"),
    ("stripe", "", "feature merchant_of_record", "made with Billing, Checkout", "Payment Links"),
    ("stripe", "", "feature merchant_of_record", "50 cents a payment", "payment APIs"),
    ("paddle", "", "good_to_know 0", "changing it costs 2% to 3%", "a foreign exchange margin"),
    ("polar", "", "good_to_know 2", "0.25% to 1% more", "1% in other countries"),
    ("stripe", "", "feature merchant_of_record", "from $90 a month", "Starting at $90 per month"),
    ("paddle", "", "price checkout", "under $10", "contact us for bespoke pricing"),
    # The AI once told these two without their condition.
    ("stripe", "payments-billing", "percent billing", "Only subscription payments pay", "0.7%"),
    ("stripe", "", "feature marketplace_payouts", "nothing extra if Stripe sets", "do not incur"),
    (
        "stripe",
        "",
        "feature marketplace_payouts",
        "Only if you set those fees yourself",
        "| $2 per",
    ),
    ("stripe", "", "feature marketplace_payouts", "0.25% + $0.25 for each payout", "0.25% + 25¢"),
]


@pytest.mark.parametrize(("product", "plans", "where", "note", "words"), NOTES)
def test_the_costs_a_bill_leaves_out_are_named(
    product: str, plans: str, where: str, note: str, words: str
) -> None:
    check_note(PAGES, product, plans, where, note, words)


def run(payments: int, each: int, *needs: Need) -> Decision:
    usage = {
        metric: {"low": n, "value": n, "high": n}
        for metric, n in (("payments", payments), ("payment_usd", each))
    }
    size = Size.model_validate({"name": "launch", "label": "Launch", "usage": usage})
    asked = DecisionInputs(category="payments", needs=list(needs), size=size)
    return decide(TOOLS, asked, [size], datetime(2026, 12, 25, tzinfo=UTC))


# plan, payments, dollars each, the bill, worked out by hand from the vendor's page
BILLS = [
    ("stripe/payments", 5, 20, "4.40"),  # 5 x (0.30 + 2.9% of 20 = 0.58)
    ("stripe/payments", 50, 20, "44.00"),
    ("stripe/payments", 1000, 30, "1170.00"),  # 1,000 x (0.30 + 0.87)
    ("stripe/payments-billing", 5, 20, "5.10"),  # 4.40 + 5 x 0.7% of 20 = 0.70
    ("stripe/payments-billing", 50, 20, "51.00"),
    ("stripe/payments-billing", 1000, 30, "1380.00"),  # 1,170 + 1,000 x 0.21
    ("paddle/pay-as-you-go", 5, 20, "7.50"),  # 5 x (0.50 + 1.00)
    ("paddle/pay-as-you-go", 50, 20, "75.00"),
    ("paddle/pay-as-you-go", 1000, 30, "2000.00"),  # 1,000 x (0.50 + 1.50)
    ("creem/pay-as-you-go", 5, 20, "5.90"),  # 5 x (0.40 + 0.78)
    ("creem/pay-as-you-go", 50, 20, "59.00"),
    ("creem/pay-as-you-go", 1000, 30, "1570.00"),  # 1,000 x (0.40 + 1.17)
    ("paypal/checkout", 5, 20, "5.94"),  # 5 x (0.49 + 0.698)
    ("paypal/checkout", 50, 20, "59.40"),
    ("paypal/checkout", 1000, 30, "1537.00"),  # 1,000 x (0.49 + 1.047)
    ("paypal/cards", 5, 20, "5.44"),  # 5 x (0.49 + 0.598)
    ("paypal/cards", 50, 20, "54.40"),
    ("paypal/cards", 1000, 30, "1387.00"),  # 1,000 x (0.49 + 0.897)
    ("paypal/expanded", 5, 20, "4.34"),  # 5 x (0.29 + 0.578)
    ("paypal/expanded", 50, 20, "43.40"),
    ("paypal/expanded", 1000, 30, "1157.00"),  # 1,000 x (0.29 + 0.867)
    ("polar/starter", 5, 20, "7.50"),  # 5 x (0.50 + 1.00)
    ("polar/pro", 50, 20, "78.00"),  # 20 + 50 x (0.40 + 0.76)
    ("polar/growth", 1000, 30, "1530.00"),  # 100 + 1,000 x (0.35 + 1.08)
    # Where each larger Polar plan becomes the cheaper one. At $30: 2.00, 1.54, 1.43, 1.32 each.
    ("polar/starter", 43, 30, "86.00"),
    ("polar/pro", 43, 30, "86.22"),  # 20 + 43 x 1.54
    ("polar/starter", 44, 30, "88.00"),
    ("polar/pro", 44, 30, "87.76"),
    ("polar/pro", 727, 30, "1139.58"),
    ("polar/growth", 727, 30, "1139.61"),  # 100 + 727 x 1.43
    ("polar/pro", 728, 30, "1141.12"),
    ("polar/growth", 728, 30, "1141.04"),
    ("polar/growth", 2727, 30, "3999.61"),
    ("polar/scale", 2727, 30, "3999.64"),  # 400 + 2,727 x 1.32
    ("polar/growth", 2728, 30, "4001.04"),
    ("polar/scale", 2728, 30, "4000.96"),
]


@pytest.mark.parametrize(("plan", "payments", "each", "usd"), BILLS)
def test_bill_by_hand(plan: str, payments: int, each: int, usd: str) -> None:
    decision = run(payments, each)
    assert next(r.bill.usd for r in decision.results if r.plan_id == plan) == Decimal(usd)


def needs(*must: Feature) -> tuple[Need, ...]:
    """As if the code showed only these."""
    return tuple(
        need.model_copy(update={"level": "must"})
        if isinstance(need.test, FeatureTest) and need.test.feature in must
        else need
        for need in build_needs({})[0]
        if need.categories == ["payments"]
    )


@pytest.mark.parametrize(
    ("must", "payments", "each", "pick"),
    [
        ((), 50, 20, "paypal/expanded"),  # 43.40, and Stripe is 44
        (("subscriptions",), 50, 20, "stripe/payments-billing"),
        (("usage_billing",), 50, 20, "stripe/payments-billing"),  # not PayPal Expanded at 43.40
        (("subscriptions", "merchant_of_record"), 50, 20, "creem/pay-as-you-go"),
        (("subscriptions", "merchant_of_record"), 1000, 30, "polar/growth"),
        (("subscriptions", "marketplace_payouts"), 1000, 30, "stripe/payments-billing"),
        # The seller of record pays only the project itself.
        (("marketplace_payouts", "merchant_of_record"), 50, 20, None),
    ],
)
def test_pick(must: tuple[Feature, ...], payments: int, each: int, pick: str | None) -> None:
    decision = run(payments, each, *needs(*must))
    assert decision.pick == pick
    # A cheap pick that leaves sales tax to the person says what changes if they need it.
    creem = "the pick becomes Creem Pay as you go at $59.00 a month."
    taxes = {
        ("paypal/expanded", 50): creem,
        ("stripe/payments-billing", 50): creem,  # As for keeper.sh
        ("stripe/payments-billing", 1000): "nothing fits any more.",  # As for cobudget
    }.get((pick or "", payments))
    said = {need.need_id: need.sentence for need in decision.open_needs}
    label = "Pays sales tax for you (merchant of record)"
    assert said.get("merchant-of-record") == (taxes and f"If you need “{label}”, {taxes}")
