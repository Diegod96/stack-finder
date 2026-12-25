"""The login prices, against the vendors' own pages saved on 24 December 2026, and bills worked out
by hand from those pages."""

from fractions import Fraction

import pytest

from stack_finder.prices import read
from stack_finder.prices.vendors import facts, listings
from stack_finder.rules.bill import cost

from .proof import check_fact, saved_pages

PAGES = saved_pages("logins_pages.md")
TIERS = "essentials-500 essentials-1000 essentials-2500 essentials-5000 essentials-10000"

# As in test_audit.py: product, plans, part of the plan, value, words the quote must hold
CASES: list[tuple[str, str, str, object, str]] = [
    ("clerk", "hobby", "limit monthly_users", 50000, "50,000 MRU"),
    ("clerk", "hobby", "past monthly_users", "cutoff", "required to upgrade"),
    ("clerk", "hobby", "feature mfa", False, "| No"),
    ("clerk", "hobby", "feature passkeys", False, "| No"),
    ("clerk", "hobby pro", "feature organizations", True, "Admin & Member roles"),
    ("clerk", "pro", "price base", ("25", 1), "$25/mo"),
    ("clerk", "pro", "price users-50k", ("0.02", 1), "50,001 - 100,000"),
    ("clerk", "pro", "price users-100k", ("0.018", 1), "100,001 - 1,000,000"),
    ("clerk", "pro", "limit sso_connections", 1, "1 SSO connection included"),
    ("clerk", "pro", "price sso-2", ("75", 1), "2 - 15"),
    ("auth0", "free", "limit monthly_users", 25000, "25,000"),
    ("auth0", "free", "past monthly_users", None, ""),
    ("auth0", "free", "feature mfa", False, "Pro MFA Factors"),
    ("auth0", "free", "feature organizations", False, "Role Management"),
    ("auth0", TIERS, "feature organizations", True, "Organizations | 10"),
    ("auth0", TIERS, "feature enterprise_sso", False, "Not available"),
    ("auth0", TIERS, "past monthly_users", "cutoff", "billed at the next tier up"),
    ("auth0", "essentials-7500", "price base", ("525", 1), "7,500"),
    ("supabase-auth", "free", "limit monthly_users", 50000, "50,000"),
    ("supabase-auth", "pro", "limit monthly_users", 100000, "100,000"),
    ("supabase-auth", "pro", "price users", ("0.00325", 1), "per MAU"),
    ("supabase-auth", "free", "feature enterprise_sso", False, "Not included"),
    ("supabase-auth", "pro", "feature enterprise_sso", True, "50 included"),
    ("supabase-auth", "", "feature organizations", None, ""),
    ("google-identity-platform", "", "price users-50k", ("0.0055", 1), "50,000 count to 100,000"),
    ("google-identity-platform", "", "price users-100k", ("0.0046", 1), "100,000 count to"),
    ("google-identity-platform", "", "feature mfa", True, "Multi-factor"),
    ("google-identity-platform", "", "feature passkeys", None, ""),
    ("workos-authkit", "", "limit monthly_users", 1000000, "First 1M MAUs"),
    ("workos-authkit", "", "price users", ("2500", 1), "Each additional 1M"),
    ("workos-authkit", "", "sold_in users", 1000000, "additional 1M"),
    ("workos-authkit", "", "price sso-1", ("125", 1), "$125/ea"),
    ("workos-authkit", "", "feature organizations", True, "members"),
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
        ("auth0/free", 25_001, 0, None),
        ("auth0/essentials-500", 50, 0, "35"),
        ("auth0/essentials-500", 500, 0, "35"),
        ("auth0/essentials-1000", 1_000, 0, "70"),
        ("auth0/essentials-10000", 10_000, 0, "700"),
        ("supabase-auth/pro", 50, 0, "25"),
        ("supabase-auth/pro", 1_000, 0, "25"),
        ("supabase-auth/pro", 20_000, 0, "25"),
        ("supabase-auth/pro", 100_000, 0, "25"),
        ("supabase-auth/pro", 100_001, 0, "25.00325"),
        ("supabase-auth/pro", 160_000, 0, "220"),  # 25 + 195, as Supabase's own example
        ("supabase-auth/pro", 1_000, 1, None),  # Charged for each person, not each company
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
        ("google-identity-platform/pay-as-you-go", 1_000, 1, None),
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
    plans = listings()[plan_id.split("/")[0]].product.plans
    plan = next(p for p in plans if p.id == plan_id)
    use = {"monthly_users": Fraction(users), "sso_connections": Fraction(companies)}
    total = cost(plan, use, "logins", 1).total  # pyright: ignore[reportArgumentType]
    assert total == (None if usd is None else Fraction(usd))
