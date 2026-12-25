"""Prices with a percentage, and prices that start or end at an amount."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from stack_finder.db import Conn
from stack_finder.prices import job, store, vendors
from stack_finder.prices.vendors import Slot, facts
from stack_finder.shapes import Evidence, NumberFact, Plan

from .conftest import PRICES, Web

LIST = f"""
rates = {{}}
[[product]]
id = "acme-pay"
name = "Acme Pay"
vendor = "Acme"
category = "payments"
url = "https://acme.example.com"
checked = 2026-12-01T00:00:00Z
sources.pricing = {{ url = "{PRICES}", covers = "prices" }}
[[product.plans]]
id = "card"
name = "Card"
limits = []
[[product.plans.prices]]
id = "card"
label = "Card payment"
kind = "usage"
metric = "payments"
value = 0.30
from = "pricing"
quote = "2.9% + 30¢ per payment"
percent = {{ value = 2.9, from = "pricing", quote = "2.9% + 30¢ per payment" }}
[[product.plans.prices]]
id = "tax"
label = "Tax"
kind = "usage"
metric = "payments"
percent = {{ value = 0.5, from = "pricing", quote = "0.5% for tax" }}

[[product]]
id = "acme-db"
name = "Acme DB"
vendor = "Acme"
category = "database"
url = "https://acme.example.com"
checked = 2026-12-01T00:00:00Z
sources.pricing = {{ url = "{PRICES}", covers = "prices" }}
[[product.plans]]
id = "small"
name = "Small"
limits = []
[[product.plans.prices]]
id = "first"
label = "Transfer, first 10 TiB"
kind = "usage"
metric = "transfer_gb"
value = 0.09
from = "pricing"
quote = "$0.09 per GB for the first 10 TiB"
up_to = {{ value = 10, unit = "TiB", from = "pricing", quote = "first 10 TiB" }}
[[product.plans.prices]]
id = "rest"
label = "Transfer, past 10 TiB"
kind = "usage"
metric = "transfer_gb"
value = 0.07
from = "pricing"
quote = "$0.07 per GB after 10 TiB"
above = {{ value = 10, unit = "TiB", from = "pricing", quote = "after 10 TiB" }}
"""

PAGE = """# Card
2.9% + 30¢ per payment
0.5% for tax
# Small
$0.09 per GB for the first 10 TiB
$0.07 per GB after 10 TiB
"""
TEN_TIB = Decimal("10995.11627776")


@pytest.fixture
def acme(web: Web, monkeypatch: pytest.MonkeyPatch) -> Web:
    listed = vendors.parse(LIST)
    for module in (job, store):
        monkeypatch.setattr(module, "listings", lambda: listed)
    web.pages[PRICES] = PAGE
    return web


async def plan(db: Conn, id: str) -> Plan:
    return (await store.published(db, id.split("/")[0]))[id].plan


def test_the_list_holds_a_percentage_and_both_ends_of_a_band() -> None:
    listed = vendors.parse(LIST)
    card, tax = listed["acme-pay"].product.plans[0].prices
    assert card.price and card.percent and card.percent.value == Decimal("2.9")
    assert tax.price is None and tax.percent and tax.percent.value == Decimal("0.5")
    first, rest = listed["acme-db"].product.plans[0].prices
    assert first.up_to and rest.above and first.up_to.value == rest.above.value == TEN_TIB


def test_every_fact_of_a_price_can_be_replaced() -> None:
    for listing in vendors.parse(LIST).values():
        (old,) = listing.product.plans
        assert vendors.with_facts(old, dict(facts(old))) == old
        unknown = NumberFact(status="unknown")
        slots = [s for s, _ in facts(old) if s.part in ("percent", "above", "up_to")]
        assert slots
        new = dict(facts(vendors.with_facts(old, dict.fromkeys(slots, unknown))))
        assert all(new[slot] == unknown for slot in slots)
        assert all(job.name_of(old, slot) for slot in slots)


async def test_the_same_page_changes_nothing(db: Conn, acme: Web) -> None:
    await job.run(db)
    acme.tomorrow()
    assert await job.run(db) == [] and acme.asked == []


@pytest.mark.parametrize(
    ("id", "old", "quote", "slot", "value", "question", "said"),
    [
        (
            "acme-pay/card",
            "0.5% for tax",
            "0.9% for tax",
            Slot("percent", "tax"),
            "0.9",
            "What percentage is the price of: Tax?",
            "the percentage of tax moved more than 25%, 0.5 to 0.9",
        ),
        (
            "acme-db/small",
            "after 10 TiB",
            "after 5 TB",
            Slot("above", "rest"),
            "5000",
            "How many outbound transfer in GB per month does this price start above: "
            "Transfer, past 10 TiB?",
            "where rest starts changed",
        ),
    ],
)
async def test_a_big_change_waits_for_a_person(
    db: Conn,
    acme: Web,
    id: str,
    old: str,
    quote: str,
    slot: Slot,
    value: str,
    question: str,
    said: str,
) -> None:
    await job.run(db)
    before = await plan(db, id)
    acme.edit(old, quote)
    proof = Evidence(quote=quote, url=PRICES, section=before.name, checked_at=datetime.now(UTC))
    acme.answers[f"{before.name} number"] = NumberFact(
        status="verified", value=Decimal(value), evidence=[proof]
    )
    acme.tomorrow()
    (line,) = await job.run(db)
    assert line.startswith(f"{id}: held, ") and said in line
    assert question in [a.question for a in acme.asked]
    assert await plan(db, id) == before

    assert await store.approve(db, id)
    assert dict(facts(await plan(db, id)))[slot].value == Decimal(value)
