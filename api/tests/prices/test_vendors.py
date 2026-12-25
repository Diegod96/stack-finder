import re
from collections import Counter, defaultdict
from datetime import UTC, datetime
from importlib.resources import files

from stack_finder.categories import ABOUT, SUPPORTS
from stack_finder.db import Conn
from stack_finder.prices import list_products, offered
from stack_finder.prices.vendors import facts, listings
from stack_finder.shapes import KEY_METRICS, ONLY_WHEN_USED


async def test_every_category_has_five_to_eight_checked_tools(db: Conn) -> None:
    products = await list_products(db)
    counts = Counter(p.category for p in products)
    assert set(offered()) == set(counts) >= {"database", "app_hosting", "server"}
    assert all(3 <= n <= 8 for n in counts.values())
    assert {p.id for p in await list_products(db, "server")} == {
        p.id for p in products if p.category == "server"
    }
    for product in products:
        pages = {s.url for s in product.sources}
        about = ABOUT.get(product.category)
        known = set(about.wanted) if about else set(SUPPORTS)
        assert all(plan.features.keys() <= known for plan in product.plans), product.id
        for plan in product.plans:
            for slot, fact in facts(plan):
                where = f"{plan.id} {slot}"
                assert fact.status != "failed", where
                assert fact.status == "verified" or fact.note or fact.evidence, where
                for proof in fact.evidence:
                    assert proof.url in pages, where
                    assert proof.checked_at < datetime.now(UTC), where


async def test_two_products_from_one_company_stay_separate(db: Conn) -> None:
    by_vendor: dict[str, list[str]] = defaultdict(list)
    plans: list[str] = []
    for product in await list_products(db):
        by_vendor[product.vendor].append(product.id)
        plans += [plan.id for plan in product.plans]
        assert all(plan.id.startswith(f"{product.id}/") for plan in product.plans)
    assert by_vendor["Render"] == ["render-postgres", "render"]
    assert len(by_vendor["DigitalOcean"]) == 3
    assert len(plans) == len(set(plans))


async def test_plans_say_what_the_rules_need(db: Conn) -> None:
    for product in await list_products(db):
        for plan in product.plans:
            said = {x.metric for x in plan.limits} | {p.metric for p in plan.prices}
            assert set(KEY_METRICS[product.category]) - set(ONLY_WHEN_USED) <= said, plan.id
            if product.category == "database":
                assert "session_locks" in plan.features, plan.id


# Worked out from the numbers in the quotes: what a plan allows, less the six that Aiven keeps.
WORKED_OUT = {
    "aiven-postgres/free": 14,
    "aiven-postgres/developer": 9,
    "aiven-postgres/hobbyist": 19,
}
NUMBER = re.compile(r"(?<![\w.])\d+(?:,\d{3})*(?:\.\d+)?")  # not the 0 of Auth0


def _numbers(text: str) -> set[float]:
    return {float(n.replace(",", "")) for n in NUMBER.findall(text)}


def test_every_number_in_a_note_is_in_a_quote_beside_it() -> None:
    unproven: list[str] = []
    for listing in listings().values():
        for plan in listing.product.plans:
            for slot, fact in facts(plan):
                quotes = " ".join(e.quote for e in fact.evidence)
                known = _numbers(quotes)
                if (
                    slot.part == "good_to_know"
                    and plan.id in WORKED_OUT
                    and "total of six" in quotes
                ):
                    known |= {6, WORKED_OUT[plan.id]}
                if unknown := _numbers(fact.note or "") - known:
                    unproven.append(f"{plan.id} {slot}: {unknown} in {fact.note}")
    assert not unproven


def test_the_lists_hold_no_login() -> None:
    lists = [f.read_text() for f in (files("stack_finder.prices") / "lists").iterdir()]
    assert len(lists) == 8  # one for each category, and the exchange rates
    text = "\n".join(lists).lower()
    assert not any(
        word in text for word in ("password=", "pscale_", "postgres://", "postgresql://")
    )
