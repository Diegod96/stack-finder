"""The login prices, against the vendors' own pages saved on 24 December 2026, and bills worked out
by hand from those pages."""

from fractions import Fraction

import pytest

from stack_finder.prices import read
from stack_finder.prices.vendors import facts, listings
from stack_finder.rules import decide
from stack_finder.rules.bill import cost
from stack_finder.shapes import Decision, DecisionInputs, FeatureTest, Need, Size, SizeName
from stack_finder.sizes import sizes_for

from .proof import check_fact, check_note, saved_pages

PAGES = saved_pages("logins_pages.md")
TIERS = (
    "essentials-500 essentials-1000 essentials-2500 essentials-5000 essentials-7500 "
    "essentials-10000 essentials-20000 essentials-30000 essentials-40000"
)
B2B = (
    "b2b-essentials-500 b2b-essentials-1000 b2b-essentials-2500 b2b-essentials-5000 "
    "b2b-essentials-7500 b2b-essentials-10000"
)
PRO = "b2b-professional-5000 b2b-professional-7500"

# As in test_audit.py: product, plans, part of the plan, value, words the quote must hold
CASES: list[tuple[str, str, str, object, str]] = [
    ("clerk", "hobby", "limit monthly_users", 50000, "50,000 MRU"),
    ("clerk", "hobby", "past monthly_users", "cutoff", "required to upgrade"),
    ("clerk", "hobby", "feature mfa", False, "| No"),
    ("clerk", "hobby", "feature passkeys", False, "| No"),
    ("clerk", "hobby pro", "feature organizations", True, "Admin & Member roles"),
    ("clerk", "hobby pro", "limit teams", 100, "100 MRO included"),
    ("clerk", "hobby pro", "past teams", "cutoff", "required to upgrade"),
    ("clerk", "hobby-b2b pro-b2b", "past teams", "pay_as_you_go", "Additional $1/mo each"),
    ("clerk", "hobby-b2b pro-b2b", "price teams-addon", ("100", 1), "$100/mo"),
    ("clerk", "hobby-b2b pro-b2b", "price teams-addon", ("100", 1), "available on all plans"),
    ("clerk", "hobby-b2b pro-b2b", "price teams-101", ("1", 1), "101 - 1,000"),
    ("clerk", "hobby-b2b pro-b2b", "price teams-1k", ("0.90", 1), "1,001 - 10,000"),
    ("clerk", "hobby-b2b pro-b2b", "price teams-10k", ("0.75", 1), "10,001 - 100,000"),
    ("clerk", "hobby-b2b pro-b2b", "price teams-100k", ("0.60", 1), "100,001+"),
    ("clerk", "pro", "price base", ("25", 1), "$25/mo"),
    ("clerk", "pro", "price users-50k", ("0.02", 1), "50,001 - 100,000"),
    ("clerk", "pro", "price users-100k", ("0.018", 1), "100,001 - 1,000,000"),
    ("clerk", "pro", "limit sso_connections", 1, "1 SSO connection included"),
    ("clerk", "pro", "price sso-2", ("75", 1), "2 - 15"),
    ("auth0", "free", "limit monthly_users", 25000, "25,000"),
    ("auth0", "free", "past monthly_users", "next_size", "three consecutive months"),
    ("auth0", "free", "feature mfa", False, "Pro MFA Factors"),
    ("auth0", "free", "feature organizations", False, "Role Management"),
    ("auth0", "free", "feature social_login", True, "maximum of two social connections"),
    ("auth0", TIERS, "feature organizations", True, "Organizations | 10"),
    ("auth0", "b2b-essentials-500", "price base", ("150", 1), "500 | $150"),
    ("auth0", "b2b-essentials-1000", "price base", ("300", 1), "1,000 | $300"),
    ("auth0", B2B, "price sso", ("100", 1), "$100/month"),
    ("auth0", B2B, "limit sso_connections", 3, "3 included"),
    ("auth0", B2B, "ceiling sso_connections", 30, "max 30 total"),
    ("auth0", B2B, "feature enterprise_sso", True, "3 + ADD-ON"),
    ("auth0", TIERS, "feature enterprise_sso", False, "Not available"),
    ("auth0", TIERS, "feature enterprise_sso", False, "Okta Connections"),
    ("auth0", f"{TIERS} {B2B} {PRO}", "past monthly_users", "next_size", "the next tier up"),
    ("auth0", "essentials-50000", "past monthly_users", "next_size", "Custom User & SSO Tiers"),
    ("auth0", "b2b-essentials-20000", "past monthly_users", "next_size", "30,000+ | Contact"),
    ("auth0", "essentials-7500", "price base", ("525", 1), "7,500"),
    ("auth0", "essentials-20000", "price base", ("1400", 1), "20,000 | $1,400"),
    ("auth0", "essentials-30000", "price base", ("2100", 1), "30,000 | $2,100"),
    ("auth0", "essentials-40000", "price base", ("2800", 1), "40,000 | $2,800"),
    ("auth0", "essentials-50000", "price base", ("3500", 1), "50,000 | $3,500"),
    ("auth0", "b2b-essentials-2500", "price base", ("700", 1), "2,500 | $700"),
    ("auth0", "b2b-essentials-5000", "price base", ("1300", 1), "5,000 | $1,300"),
    ("auth0", "b2b-essentials-7500", "price base", ("1725", 1), "7,500 | $1,725"),
    ("auth0", "b2b-essentials-10000", "price base", ("2100", 1), "10,000 | $2,100"),
    ("auth0", "b2b-essentials-20000", "price base", ("3800", 1), "20,000 | $3,800"),
    ("auth0", "b2b-professional-5000", "price base", ("1500", 1), "5,000 | $1,500"),
    ("auth0", "b2b-professional-7500", "price base", ("1800", 1), "7,500 | $1,800"),
    ("auth0", PRO, "limit sso_connections", 5, "5 included"),
    ("auth0", PRO, "feature enterprise_sso", True, "5 + ADD-ON"),
    ("auth0", "free", "limit teams", 5, "Organizations | 5"),
    ("auth0", TIERS, "limit teams", 10, "Organizations | 10"),
    ("auth0", "free", "past teams", "next_size", "we will not break your app"),
    ("auth0", "free", "past sso_connections", "next_size", "Adding SAML, OIDC"),
    ("auth0", TIERS, "past teams", "next_size", "we will not break your app"),
    ("auth0", f"{B2B} {PRO}", "limit teams", 100000, "Organizations per Tenant"),
    ("supabase-auth", "free", "limit monthly_users", 50000, "50,000"),
    ("supabase-auth", "pro", "limit monthly_users", 100000, "100,000"),
    ("supabase-auth", "pro", "price users", ("0.00325", 1), "per MAU"),
    ("supabase-auth", "free", "feature enterprise_sso", False, "Not included"),
    ("supabase-auth", "pro", "feature enterprise_sso", True, "50 included"),
    ("supabase-auth", "pro", "price sso", ("0", 1), "charged by SSO MAU"),
    ("supabase-auth", "pro", "limit sso_users", 50, "| Pro | 50 |"),
    ("supabase-auth", "pro", "price sso-users", ("0.015", 1), "per SSO MAU"),
    ("supabase-auth", "pro", "feature mfa", True, "Everything in the Free Plan"),
    ("supabase-auth", "pro", "feature mfa", True, "$75 per month for first project"),
    ("supabase-auth", "pro", "feature social_login", True, "Everything in the Free Plan"),
    ("supabase-auth", "", "feature organizations", None, ""),
    ("google-identity-platform", "", "price users-50k", ("0.0055", 1), "50,000 count to 100,000"),
    ("google-identity-platform", "", "price users-100k", ("0.0046", 1), "100,000 count to"),
    ("google-identity-platform", "", "price teams", ("0", 1), "Billing instrument | Unlimited"),
    ("google-identity-platform", "", "price sso", ("0", 1), "charges per Monthly Active User"),
    ("google-identity-platform", "", "limit sso_users", 50, "0 count to 50 count"),
    ("google-identity-platform", "", "price sso-users", ("0.015", 1), "50 count and above"),
    ("google-identity-platform", "", "feature mfa", True, "Multi-factor"),
    ("google-identity-platform", "", "feature passkeys", None, ""),
    ("workos-authkit", "", "limit monthly_users", 1000000, "First 1M MAUs"),
    ("workos-authkit", "", "price users", ("2500", 1), "Each additional 1M"),
    ("workos-authkit", "", "sold_in users", 1000000, "additional 1M"),
    ("workos-authkit", "", "price teams", ("0", 1), "no limit to the number of organizations"),
    ("workos-authkit", "", "price sso-1", ("125", 1), "$125/ea"),
    ("workos-authkit", "", "feature organizations", True, "members"),
    ("workos-authkit", "pay-as-you-go", "feature passkeys", None, ""),
    ("workos-authkit", "pay-as-you-go-domain", "feature passkeys", True, "before enabling"),
    ("workos-authkit", "pay-as-you-go-domain", "price base", ("99", 1), "Custom domain | $99/mo"),
]


@pytest.mark.parametrize(("product", "plans", "where", "value", "words"), CASES)
def test_facts(product: str, plans: str, where: str, value: object, words: str) -> None:
    if value is not None:
        return check_fact(PAGES, product, plans, where, value, words)
    part, _, key = where.partition(" ")
    for plan in listings()[product].product.plans:
        if not plans or plan.id == f"{product}/{plans}":
            limit = next(x for x in plan.limits if x.metric == "monthly_users")
            fact = plan.features[key] if part == "feature" else limit.past_limit  # pyright: ignore
            assert fact and fact.value is None and fact.note and not fact.evidence


def test_clerk_says_what_its_month_of_grace_is() -> None:
    """The AI once took "after a month to upgrade in" for an upgrade that takes a month."""
    for where, move in (("past monthly_users", "move to Pro"), ("past teams", "$100 a month")):
        for words in ("keeps working for one more month", move):
            check_note(PAGES, "clerk", "hobby", where, words, "one-month grace period")


def test_auth0_says_how_long_a_plan_carries_more() -> None:
    for where in ("past monthly_users", "past teams", "past sso_connections"):
        check_note(PAGES, "auth0", "free", where, "three months in a row", "consecutive months")
    check_note(PAGES, "auth0", TIERS, "past teams", "three months in a row", "consecutive months")


@pytest.mark.parametrize(
    ("plan", "metric", "most"),
    [
        ("free", "monthly_users", 25_000),
        ("free", "sso_connections", 1),
        ("essentials-500", "teams", 10),
    ],
)
def test_auth0_does_not_fit_past_its_limits(plan: str, metric: str, most: int) -> None:
    """It works for three months more, but a bill is for every month."""
    for use, fits in ((most, True), (most + 1, False)):
        size = sizes_for("logins")[0].model_dump()
        size["usage"][metric] = {"low": use, "value": use, "high": use}
        needs = [TEAMS] if metric == "teams" else []
        inputs = DecisionInputs(category="logins", needs=needs, size=Size.model_validate(size))
        products = [listings()["auth0"].product]
        found = decide(products, inputs, [], listings()["auth0"].checked)
        assert (found.pick == f"auth0/{plan}") is fits


def test_every_quote_is_on_its_page() -> None:
    for listing in listings().values():
        if listing.product.category != "logins":
            continue
        for plan in listing.product.plans:
            for slot, fact in facts(plan):
                assert {e.url for e in fact.evidence} <= PAGES.keys()
                assert read.still_there(fact, PAGES, listing.under[plan.id, slot]), (plan.id, slot)


@pytest.mark.parametrize(
    ("plan_id", "users", "companies", "usd"),
    [
        # Demo is 50 users, side project 1,000 and launch 20,000.
        ("clerk/hobby", 50, 0, "0"),
        ("clerk/hobby", 20_000, 0, "0"),
        ("clerk/pro", 50, 0, "25"),
        ("clerk/pro", 1_000, 0, "25"),
        ("clerk/pro", 20_000, 0, "25"),
        ("clerk/pro", 50_000, 0, "25"),
        ("clerk/pro", 50_001, 0, "25.02"),
        ("clerk/pro", 100_000, 0, "1025"),  # 25 + 50,000 x 0.02
        ("clerk/pro", 100_001, 0, "1025.018"),
        ("clerk/pro", 1_000, 1, "25"),
        ("clerk/pro", 1_000, 3, "175"),  # 25 + 2 x 75, as Clerk's own example
        ("clerk/pro", 1_000, 50, "3175"),  # 25 + 14 x 75 + 35 x 60, as Clerk's own example
        ("clerk/pro", 1_000, 251, None),  # "Contact us"
        ("auth0/free", 50, 0, "0"),
        ("auth0/free", 25_000, 0, "0"),
        ("auth0/free", 25_001, 0, "0"),
        ("auth0/essentials-500", 50, 0, "35"),
        ("auth0/essentials-500", 500, 0, "35"),
        ("auth0/essentials-1000", 1_000, 0, "70"),
        ("auth0/essentials-10000", 10_000, 0, "700"),
        ("auth0/b2b-essentials-500", 500, 3, "150"),
        ("auth0/b2b-essentials-1000", 1_000, 5, "500"),  # 300 + 2 x 100
        ("supabase-auth/pro", 50, 0, "25"),
        ("supabase-auth/pro", 1_000, 0, "25"),
        ("supabase-auth/pro", 20_000, 0, "25"),
        ("supabase-auth/pro", 100_000, 0, "25"),
        ("supabase-auth/pro", 100_001, 0, "25.00325"),
        ("supabase-auth/pro", 160_000, 0, "220"),  # 25 + 195, as Supabase's own example
        # Charged for each person who signs in through a company, and here each has 20 of them.
        ("supabase-auth/pro", 1_000, 1, "25"),
        ("supabase-auth/pro", 1_000, 3, "25.15"),  # 60 people: 10 x 0.015, Supabase's own example
        ("google-identity-platform/pay-as-you-go", 50, 0, "0"),
        ("google-identity-platform/pay-as-you-go", 1_000, 0, "0"),
        ("google-identity-platform/pay-as-you-go", 20_000, 0, "0"),
        ("google-identity-platform/pay-as-you-go", 50_000, 0, "0"),
        ("google-identity-platform/pay-as-you-go", 50_001, 0, "0.0055"),
        ("google-identity-platform/pay-as-you-go", 100_000, 0, "275"),
        # 50,000 x 0.0055 + 125,000 x 0.0046 = 275 + 575, as Google's own example
        ("google-identity-platform/pay-as-you-go", 225_000, 0, "850"),
        # 275 + 900,000 x 0.0046 + 1 x 0.0032
        ("google-identity-platform/pay-as-you-go", 1_000_001, 0, "4415.0032"),
        ("google-identity-platform/pay-as-you-go", 1_000, 1, "0"),
        ("google-identity-platform/pay-as-you-go", 1_000, 100, "29.25"),  # 1,950 x 0.015
        ("workos-authkit/pay-as-you-go", 50, 0, "0"),
        ("workos-authkit/pay-as-you-go", 1_000, 1, "125"),
        ("workos-authkit/pay-as-you-go", 20_000, 0, "0"),
        ("workos-authkit/pay-as-you-go", 1_000_000, 0, "0"),
        ("workos-authkit/pay-as-you-go", 1_000_001, 0, "2500"),
        ("workos-authkit/pay-as-you-go", 2_000_001, 0, "5000"),
        ("workos-authkit/pay-as-you-go", 20_000, 15, "1875"),
        ("workos-authkit/pay-as-you-go", 20_000, 16, "1975"),
        ("workos-authkit/pay-as-you-go", 20_000, 25, "2875"),  # WorkOS's own example
        # 15 x 125 + 15 x 100 + 20 x 80 + 50 x 65, WorkOS's own example
        ("workos-authkit/pay-as-you-go", 20_000, 100, "8225"),
        ("workos-authkit/pay-as-you-go", 20_000, 101, None),  # "Custom"
    ],
)
def test_bills(plan_id: str, users: int, companies: int, usd: str | None) -> None:
    assert _bill(plan_id, users, companies) == (None if usd is None else Fraction(usd))


@pytest.mark.parametrize(
    ("plan_id", "companies", "teams", "usd"),
    [
        ("clerk/hobby", 0, 100, "0"),
        ("clerk/hobby-b2b", 0, 100, "100"),
        ("clerk/hobby-b2b", 0, 101, "101"),
        ("clerk/hobby-b2b", 0, 500, "500"),  # 100 + 400 x 1, as in docs/accuracy/logins.md
        ("clerk/hobby-b2b", 0, 2_000, "1900"),  # 100 + 900 x 1 + 1,000 x 0.90
        ("clerk/pro-b2b", 3, 2_000, "2075"),  # 25 + 2 x 75 more
        ("clerk/hobby-b2b", 0, 20_000, "16600"),  # 100 + 900 + 9,000 x 0.90 + 10,000 x 0.75
        ("auth0/essentials-20000", 0, 10, "1400"),
        ("auth0/b2b-essentials-20000", 5, 2_000, "4000"),  # 3,800 + 2 x 100
        ("auth0/b2b-professional-7500", 5, 2_000, "1800"),
        ("supabase-auth/pro", 0, 1, None),  # Not stated
        ("google-identity-platform/pay-as-you-go", 0, 2_000, "0"),
        ("workos-authkit/pay-as-you-go", 0, 2_000, "0"),
    ],
)
def test_bills_with_teams(plan_id: str, companies: int, teams: int, usd: str | None) -> None:
    total = _bill(plan_id, 5_000, companies, teams)
    assert total == (None if usd is None else Fraction(usd))


def _bill(plan_id: str, users: int, companies: int, teams: int = 0) -> Fraction | None:
    plans = listings()[plan_id.split("/")[0]].product.plans
    plan = next(p for p in plans if p.id == plan_id)
    use = {
        "monthly_users": Fraction(users),
        "teams": Fraction(teams),
        "sso_connections": Fraction(companies),
        "sso_users": Fraction(20 * companies),
    }
    return cost(plan, use, "logins", 1).total  # pyright: ignore[reportArgumentType]


TEAMS = Need(
    id="teams",
    label="Teams",
    categories=["logins"],
    test=FeatureTest(feature="organizations"),
    level="must",
    source="person",
    why="You said so.",
)


def decided(name: SizeName, *needs: Need, uses: list[str] | None = None) -> Decision:
    sizes = sizes_for("logins")
    size = next(s for s in sizes if s.name == name)
    inputs = DecisionInputs(category="logins", needs=list(needs), size=size, uses=uses or [])
    products = [x.product for x in listings().values()]
    return decide(products, inputs, sizes, listings()["auth0"].checked)


def test_clerk_is_not_free_for_a_launch_with_teams() -> None:
    """next-shadcn-dashboard-starter: it uses Clerk, and teams are a must."""
    side = decided("side_project", TEAMS, uses=["clerk"])
    assert side.pick == "clerk/hobby"
    assert side.flip and side.flip.sentence == (
        "At 101 teams instead of 100 teams, the pick becomes WorkOS AuthKit Pay as You Go."
    )
    launch = side.results[0].growth[2]
    assert (launch.moves_to, launch.bill and launch.bill.usd) == ("clerk/hobby-b2b", 1900)
    assert launch.breaks_first and launch.breaks_first.metric == "teams"
    assert decided("launch", TEAMS, uses=["clerk"]).pick == "workos-authkit/pay-as-you-go"
    # Without teams, their number changes nothing.
    alone = decided("launch", uses=["clerk"])
    assert (alone.pick, alone.results[0].bill.usd) == ("clerk/hobby", 0)


def test_passkeys_from_workos_count_its_custom_domain() -> None:
    """WorkOS says to set up its custom domain, $99 a month, before passkeys in production."""
    passkeys = TEAMS.model_copy(
        update={"id": "passkeys", "label": "Passkeys", "test": FeatureTest(feature="passkeys")}
    )
    assert decided("side_project", TEAMS, passkeys).pick == "clerk/pro"  # $25
    launch = decided("launch", TEAMS, passkeys)
    assert (launch.pick, launch.results[0].bill.usd) == ("workos-authkit/pay-as-you-go-domain", 99)


def test_auth0_moves_up_a_size_and_has_one_for_a_launch() -> None:
    mfa = TEAMS.model_copy(update={"id": "mfa", "test": FeatureTest(feature="mfa")})
    side = {r.plan_id: r for r in decided("side_project", mfa).results}
    small = side["auth0/essentials-500"]
    assert small.reasons == [
        "Needs 1,000 users a month. This plan is for up to 500 users, "
        "and past that you pay for the next size."
    ]
    steps = [(g.moves_to, g.bill and g.bill.usd) for g in small.growth]
    assert steps == [(None, 35), ("auth0/essentials-1000", 70), ("auth0/essentials-20000", 1400)]


def test_a_small_app_for_three_companies_with_teams_gets_auth0s_business_price() -> None:
    size = sizes_for("logins")[0].model_dump()
    for metric, value in (("monthly_users", 500), ("sso_connections", 3), ("sso_users", 60)):
        size["usage"][metric] = {"low": value, "value": value, "high": value}
    inputs = DecisionInputs(category="logins", needs=[TEAMS], size=Size.model_validate(size))
    products = [x.product for x in listings().values()]
    found = decide(products, inputs, [], listings()["auth0"].checked)
    assert found.pick == "auth0/b2b-essentials-500"  # $150, and Clerk Pro is 25 + 100 + 2 x 75
    assert found.results[0].bill.usd == 150
