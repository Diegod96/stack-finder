"""The email services' facts, checked on `email_pages.md`: the few lines we need of the vendors' own
pages, saved on 24 December 2026. The bills were worked out by hand from those lines."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from stack_finder.prices.vendors import listings
from stack_finder.rules import decide
from stack_finder.shapes import DecisionInputs, PlanResult, Size

from .proof import check_fact, saved_pages

PAGES = saved_pages("email_pages.md")
PER_1000 = Decimal("0.001")
STOPS, CHARGES = "cutoff", "pay_as_you_go"


def at(plan: str, emails: int, in_one_day: int = 0) -> PlanResult:
    """The plan when a project sends exactly this many emails."""
    amounts = {"emails": emails, "emails_per_day": in_one_day}
    usage = {m: {"low": n, "value": n, "high": n} for m, n in amounts.items()}
    size = Size.model_validate({"name": "launch", "label": "Launch", "usage": usage})
    product = listings()[plan.split("/")[0]].product
    asked = DecisionInputs(category="email", needs=[], size=size)
    decision = decide([product], asked, [size], datetime(2026, 12, 25, 3, tzinfo=UTC))
    return next(r for r in decision.results if r.plan_id == plan)


# product, its plans (all of them when empty), part of the plan, value, words the quote must hold
CASES: list[tuple[str, str, str, object, str]] = [
    ("resend", "", "feature smtp", True, "SMTP relay"),
    ("resend", "", "feature email_webhooks", True, "webhooks"),
    ("resend", "", "feature inbound_email", True, "inbound emails"),
    ("resend", "", "feature marketing_email", True, "Can I send my newsletter"),
    ("resend", "free", "price base", ("0", 1), "$0/mo"),
    ("resend", "free", "limit emails", 3000, "3,000 emails/month"),
    ("resend", "free", "past emails", STOPS, "monthly_quota_exceeded"),
    ("resend", "free", "limit emails_per_day", 100, "100 emails/day"),
    ("resend", "free", "past emails_per_day", STOPS, "daily_quota_exceeded"),
    ("resend", "pro-50k", "price base", ("20", 1), "$20/mo"),
    ("resend", "pro-100k", "price base", ("35", 1), "$35/mo"),
    ("resend", "scale-100k", "price base", ("90", 1), "$90/mo"),
    ("resend", "pro-50k", "limit emails", 50000, "50,000"),
    ("resend", "pro-100k scale-100k", "limit emails", 100000, "100,000"),
    ("resend", "pro-50k pro-100k scale-100k", "price emails", ("0.9", 1), "$0.90"),  # each 1,000
    ("resend", "pro-50k pro-100k scale-100k", "sold_in emails", 1000, "buckets of 1,000"),
    ("resend", "pro-50k pro-100k scale-100k", "past emails", CHARGES, "only pay for what you use"),
    ("resend", "pro-50k pro-100k scale-100k", "price daily", ("0", 1), "no daily sending limit"),
    ("postmark", "", "feature smtp", True, "SMTP access"),
    ("postmark", "", "feature email_webhooks", True, "push a JSON event"),
    ("postmark", "", "feature marketing_email", True, "Yes you can!"),
    ("postmark", "free", "feature inbound_email", True, "100 inbound emails"),
    ("postmark", "basic", "feature inbound_email", False, "Need inbound processing?"),
    ("postmark", "pro", "feature inbound_email", True, "Inbound email processing"),
    ("postmark", "free", "price base", ("0", 1), "$0.00/mo"),
    ("postmark", "free", "limit emails", 100, "100 emails/month"),
    ("postmark", "free", "past emails", STOPS, "no monthly overages allowed"),
    ("postmark", "basic", "price base", ("15", 1), "$15.00/mo"),
    ("postmark", "pro", "price base", ("16.5", 1), "$16.50/mo"),
    ("postmark", "basic pro", "limit emails", 10000, "10,000 emails/month"),
    ("postmark", "basic pro", "past emails", CHARGES, "charged overages"),
    ("postmark", "basic", "price emails", ("1.8", PER_1000), "$1.80 / 1,000"),
    ("postmark", "pro", "price emails", ("1.3", PER_1000), "$1.30 / 1,000"),
    ("amazon-ses", "", "feature smtp", True, "SMTP interface"),
    ("amazon-ses", "", "feature email_webhooks", True, "bounce or complaint events"),
    ("amazon-ses", "", "feature inbound_email", True, "configure SES to receive email"),
    ("amazon-ses", "", "feature marketing_email", True, "newsletter emails"),
    ("amazon-ses", "a-la-carte", "price emails", ("0.1", PER_1000), "Outbound email $0.10 / 1,000"),
    ("amazon-ses", "essentials", "price emails-10m", ("0.16", PER_1000), "$0.16 per 1,000"),
    ("amazon-ses", "essentials", "up_to emails-10m", 10_000_000, "10M emails1"),
    ("amazon-ses", "essentials", "price emails-100m", ("0.14", PER_1000), "$0.14 per 1,000"),
    ("amazon-ses", "essentials", "above emails-100m", 10_000_000, "100M emails"),
    ("amazon-ses", "essentials", "up_to emails-100m", 100_000_000, "100M emails"),
    ("amazon-ses", "essentials", "price emails-more", ("0.11", PER_1000), "$0.11 per 1,000"),
    ("amazon-ses", "essentials", "above emails-more", 100_000_000, "> 100M"),
    ("mailgun", "", "feature smtp", True, "SMTP relay"),
    ("mailgun", "", "feature email_webhooks", True, "webhooks"),
    ("mailgun", "", "feature inbound_email", True, "inbound rout"),
    ("mailgun", "", "feature marketing_email", True, "sending email newsletters"),
    ("mailgun", "free", "price base", ("0", 1), "$0/mo"),
    ("mailgun", "free", "limit emails", 3000, "3,000 emails/mo"),
    ("mailgun", "free", "limit emails_per_day", 100, "100 messages per day"),
    ("mailgun", "free", "past emails", STOPS, "stops sending"),
    ("mailgun", "free", "past emails_per_day", STOPS, "stops sending"),
    ("mailgun", "basic", "price base", ("15", 1), "$15/mo"),
    ("mailgun", "basic", "limit emails", 10000, "10,000 emails/mo"),
    ("mailgun", "basic", "price emails", ("1.8", PER_1000), "10,000 $1.80"),
    ("mailgun", "foundation", "price base", ("35", 1), "$35/mo"),
    ("mailgun", "foundation", "limit emails", 50000, "50,000 emails/mo"),
    ("mailgun", "foundation", "price emails-100k", ("1.3", PER_1000), "50,000 $1.80 $1.30"),
    ("mailgun", "foundation", "up_to emails-100k", 100000, "100,000 $1.80 $1.10"),
    ("mailgun", "foundation", "price emails-more", ("1.1", PER_1000), "100,000 $1.80 $1.10"),
    ("mailgun", "foundation", "above emails-more", 100000, "100,000 $1.80 $1.10"),
    ("mailgun", "basic foundation", "past emails", CHARGES, "automatically billed"),
    ("mailgun", "basic", "price daily", ("0", 1), "No daily email limit"),
    ("mailgun", "foundation", "price daily", ("0", 1), "Everything on Basic plus"),
    ("cloudflare-email", "", "feature smtp", True, "SMTP submission endpoint"),
    ("cloudflare-email", "", "feature email_webhooks", True, "publishes bounce"),
    ("cloudflare-email", "", "feature inbound_email", True, "incoming emails"),
    ("cloudflare-email", "", "feature marketing_email", False, "transactional email only"),
    ("cloudflare-email", "", "price base", ("5", 1), "minimum charge of $5"),
    ("cloudflare-email", "", "price emails", ("0.35", PER_1000), "$0.35 per 1,000"),
    ("cloudflare-email", "", "limit emails", 3000, "3,000 included per month"),
    ("cloudflare-email", "", "past emails", CHARGES, "then $0.35"),
]


@pytest.mark.parametrize(("product", "plans", "where", "value", "words"), CASES)
def test_facts_are_right_and_proven(
    product: str, plans: str, where: str, value: object, words: str
) -> None:
    check_fact(PAGES, product, plans, where, value, words)


@pytest.mark.parametrize(
    ("plan", "emails", "usd"),
    [
        # Demo is 200 emails a month, a side project 3,000 and a launch 40,000.
        ("resend/pro-50k", 200, "20"),
        ("resend/pro-50k", 3_000, "20"),
        ("resend/pro-50k", 40_000, "20"),
        ("resend/pro-50k", 50_000, "20"),
        ("resend/pro-50k", 50_001, "20.90"),  # 20 + a whole 1,000 at 0.90
        ("resend/pro-50k", 51_001, "21.80"),  # 20 + 2 x 0.90
        ("postmark/basic", 200, "15"),
        ("postmark/basic", 3_000, "15"),
        ("postmark/basic", 40_000, "69"),  # 15 + 30 x 1.80
        ("postmark/basic", 10_000, "15"),
        ("postmark/basic", 11_000, "16.80"),  # 15 + 1.80
        ("postmark/pro", 40_000, "55.50"),  # 16.50 + 30 x 1.30
        ("amazon-ses/a-la-carte", 200, "0.02"),  # 0.2 x 0.10
        ("amazon-ses/a-la-carte", 3_000, "0.30"),  # 3 x 0.10
        ("amazon-ses/a-la-carte", 40_000, "4"),  # 40 x 0.10
        ("amazon-ses/essentials", 200, "0.032"),  # 0.2 x 0.16
        ("amazon-ses/essentials", 3_000, "0.48"),  # 3 x 0.16
        ("amazon-ses/essentials", 40_000, "6.40"),  # 40 x 0.16
        ("amazon-ses/essentials", 10_000_000, "1600"),  # 10,000 x 0.16
        ("amazon-ses/essentials", 11_000_000, "1740"),  # 1,600 + 1,000 x 0.14
        ("mailgun/basic", 200, "15"),
        ("mailgun/basic", 3_000, "15"),
        ("mailgun/basic", 40_000, "69"),  # 15 + 30 x 1.80
        ("mailgun/foundation", 50_000, "35"),
        ("mailgun/foundation", 51_000, "36.30"),  # 35 + 1.30
        ("mailgun/foundation", 100_000, "100"),  # 35 + 50 x 1.30
        ("mailgun/foundation", 110_000, "111"),  # 100 + 10 x 1.10
        ("cloudflare-email/workers-paid", 200, "5"),
        ("cloudflare-email/workers-paid", 3_000, "5"),
        ("cloudflare-email/workers-paid", 4_000, "5.35"),  # 5 + 0.35
        ("cloudflare-email/workers-paid", 40_000, "17.95"),  # 5 + 37 x 0.35
    ],
)
def test_bills_worked_out_by_hand(plan: str, emails: int, usd: str) -> None:
    result = at(plan, emails)
    assert (result.status, result.bill.usd) == ("fits", Decimal(usd))


@pytest.mark.parametrize("plan", ["resend/free", "mailgun/free"])
@pytest.mark.parametrize(
    ("emails", "in_one_day", "status"),
    [(3_000, 100, "fits"), (3_000, 101, "fails"), (3_001, 100, "fails")],
)
def test_a_free_plan_stops_by_the_day_and_by_the_month(
    plan: str, emails: int, in_one_day: int, status: str
) -> None:
    assert at(plan, emails, in_one_day).status == status
