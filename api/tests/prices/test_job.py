from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from stack_finder.db import Conn
from stack_finder.prices import job, list_products, refresh, store
from stack_finder.prices.job import run
from stack_finder.shapes import (
    Evidence,
    Money,
    MoneyFact,
    NumberFact,
    Plan,
    SpendLimitReached,
)

from .conftest import DOCS, PRICES, Web


async def plan(db: Conn, name: str) -> Plan:
    (product,) = await list_products(db)
    return next(p for p in product.plans if p.name == name)


async def price(db: Conn, name: str = "Small") -> Money:
    value = (await plan(db, name)).prices[0].price.value
    assert value
    return value


async def states(db: Conn, plan_id: str = "acme-db/small") -> list[str]:
    rows = await db.execute(
        "select state from plan_versions where plan_id = %s order by id", [plan_id]
    )
    return [state for (state,) in await rows.fetchall()]


def answer(amount: str, currency: str = "USD", quote: str = "now") -> MoneyFact:
    n = Decimal(amount)
    return MoneyFact(
        status="verified",
        value=Money(amount=n, currency=currency, usd=n if currency == "USD" else None),
        evidence=[Evidence(quote=quote, url=PRICES, section="Small", checked_at=datetime.now(UTC))],
    )


async def test_unchanged_pages_cost_nothing(db: Conn, web: Web) -> None:
    await refresh(db)
    web.tomorrow()
    assert await run(db) == []
    assert web.asked == []
    assert await states(db) == ["published"]
    small = await plan(db, "Small")
    assert small.prices_checked_at == web.now
    assert small.prices[0].price.evidence[0].checked_at == web.now


async def test_other_changes_on_the_page_cost_nothing(db: Conn, web: Web) -> None:
    await refresh(db)
    web.edit("$20 / month", "New this week!\n$20 / month")
    assert await run(db) == []
    assert web.asked == []


async def test_a_small_move_is_published_without_ai(db: Conn, web: Web) -> None:
    await refresh(db)
    web.tomorrow()
    web.edit("$20", "$24.50")
    assert await run(db) == ["acme-db/small: published, base 20 USD -> 24.5 USD"]
    assert web.asked == []
    assert await price(db) == Money(amount=Decimal("24.50"), currency="USD", usd=Decimal("24.50"))
    assert (await plan(db, "Small")).prices[0].price.evidence[0].quote == "$24.50 / month"
    assert await states(db) == ["replaced", "published"]  # the old price is history
    assert await states(db, "acme-db/big") == ["published"]


async def test_the_ai_reads_what_code_cannot(db: Conn, web: Web) -> None:
    await refresh(db)
    web.edit("$20 / month", "Now only 22 dollars")
    web.answers["Small money"] = answer("22")
    await refresh(db)
    assert [a.plan_name for a in web.asked] == ["Small"]
    assert (await price(db)).amount == 22


@pytest.mark.parametrize(
    ("old", "new", "found", "because"),
    [
        ("$20", "$25.01", None, "moved more than 25%"),
        ("$20", "$14.99", None, "moved more than 25%"),
        ("$20", "$0", None, "moved more than 25%"),
        ("# Small", "# Tiny", None, "not on the page any more"),
        ("$20 / month", "€20 / month", answer("20", "EUR"), "changed currency"),
        ("$20 / month", "Contact us", None, "the quote for base is gone"),
        ("10 GB of storage", "Lots of storage", None, "the quote for storage_gb is gone"),
    ],
)
async def test_odd_changes_are_held(
    db: Conn, web: Web, old: str, new: str, found: MoneyFact | None, because: str
) -> None:
    await refresh(db)
    before = await plan(db, "Small")
    web.tomorrow()
    web.edit(old, new)
    web.edit("€50", "€51")
    if found:
        web.answers["Small money"] = found
    said = await run(db)
    assert because in next(line for line in said if line.startswith("acme-db/small: held"))
    assert await plan(db, "Small") == before
    assert (await price(db, "Big")).amount == 51  # the rest is published
    asked = len(web.asked)

    web.tomorrow()
    await refresh(db)
    assert len(web.asked) == asked  # not asked again while it waits
    assert await states(db) == ["published", "held"]


async def test_exactly_a_quarter_is_not_held(db: Conn, web: Web) -> None:
    await refresh(db)
    web.edit("$20", "$25")
    await refresh(db)
    assert (await price(db)).amount == 25


async def test_a_corrected_price_is_never_overwritten(db: Conn, web: Web) -> None:
    await refresh(db)
    version = (await store.published(db))["acme-db/small"]
    assert await store.publish(db, version.plan, replacing=version, by_person=True)
    web.edit("$20", "$21")
    assert "a person set this plan" in (await run(db))[0]
    assert (await price(db)).amount == 20


async def test_approve_and_reject(db: Conn, web: Web) -> None:
    await refresh(db)
    web.edit("$20", "$40")
    await refresh(db)
    assert await store.approve(db, "acme-db/small")
    assert not await store.approve(db, "acme-db/small")
    assert (await price(db)).amount == 40

    web.edit("$40", "$90")
    await refresh(db)
    assert await store.reject(db, "acme-db/small")
    web.tomorrow()
    assert await run(db) == []  # the same page is not held twice
    assert (await price(db)).amount == 40
    assert (await plan(db, "Small")).prices_checked_at == web.now


async def test_a_change_while_a_plan_waits_is_seen_later(db: Conn, web: Web) -> None:
    await refresh(db)
    web.edit("$20", "$40")
    await refresh(db)
    web.edit("$40", "$60")
    await refresh(db)
    await store.reject(db, "acme-db/small")
    assert "20 USD to 60 USD" in (await run(db))[0]


async def test_a_failed_page_keeps_its_old_price(db: Conn, web: Web) -> None:
    await refresh(db)
    before = await plan(db, "Small")
    web.tomorrow()
    web.failing[PRICES] = "blocked"
    web.edit("$20", "$21")
    assert await run(db) == [f"acme-db: blocked, kept the last facts: {PRICES}"]
    assert (await plan(db, "Small")).prices == before.prices
    assert (await plan(db, "Small")).prices_checked_at == before.prices_checked_at
    rows = await db.execute(
        "select last_failure, last_checked_at < last_tried_at from source_checks where url = %s",
        [PRICES],
    )
    assert await rows.fetchone() == ("blocked", True)

    web.failing.clear()  # tried again the next day
    await refresh(db)
    assert (await price(db)).amount == 21


@pytest.mark.parametrize("error", [SpendLimitReached("no money"), RuntimeError("no key")])
async def test_without_ai_the_price_stays_and_is_tried_again(
    db: Conn, web: Web, error: Exception
) -> None:
    await refresh(db)
    before = await plan(db, "Small")
    web.tomorrow()
    web.edit("$20 / month", "Only 22 dollars")
    web.ai_error = error
    assert "kept the last facts" in (await run(db))[0]
    assert await plan(db, "Small") == before

    web.ai_error = None
    web.answers["Small money"] = answer("22")
    await refresh(db)
    assert (await price(db)).amount == 22


async def test_docs_are_read_once_a_week(db: Conn, web: Web) -> None:
    web.now = datetime.now(UTC)
    await refresh(db)
    assert DOCS in web.read
    await refresh(db)
    assert PRICES in web.read and DOCS not in web.read
    await db.execute("update source_checks set last_checked_at = now() - interval '8 days'")
    await refresh(db)
    assert DOCS in web.read


async def test_euros_keep_their_price_and_get_todays_rate(db: Conn, web: Web) -> None:
    assert (await price(db, "Big")).usd == 55
    await refresh(db)
    big = await price(db, "Big")
    assert (big.amount, big.currency, big.usd) == (50, "EUR", 60)
    assert big.usd_rate_date == date(2026, 12, 2)
    assert await states(db, "acme-db/big") == ["published"]  # a new rate is not a new price

    web.failing[job.RATES_URL] = "timed_out"
    web.edit("€50", "€55")
    assert "exchange rate: could not be read" in (await run(db))[0]
    assert (await price(db, "Big")).usd == 66


async def test_a_new_limit_is_published(db: Conn, web: Web) -> None:
    await refresh(db)
    web.edit("1 GB of memory", "2 GB of memory")
    web.answers["Small number"] = NumberFact(
        status="verified",
        value=Decimal(2),
        evidence=answer("2", quote="2 GB of memory").evidence,
    )
    await refresh(db)
    assert (await plan(db, "Small")).limits[0].value.value == 2


async def test_only_tools_on_the_list(db: Conn, web: Web) -> None:
    with pytest.raises(ValueError, match="nope"):
        await refresh(db, ["nope"])
