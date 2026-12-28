import asyncio
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from stack_finder.ai import AIError
from stack_finder.ai.claude import AnthropicKeyNotSet
from stack_finder.db import Conn
from stack_finder.permission import NotAllowed
from stack_finder.prices import job, list_products, read, refresh, store, vendors
from stack_finder.prices.job import run
from stack_finder.shapes import (
    Evidence,
    Money,
    MoneyFact,
    NumberFact,
    Page,
    PastLimitFact,
    Plan,
    ReaderSettings,
    Section,
    SpendLimitReached,
)

from .conftest import DOCS, PRICES, VENDORS, Web, nested


async def plan(db: Conn, name: str) -> Plan:
    (product,) = await list_products(db)
    return next(p for p in product.plans if p.name == name)


def first_price(plan: Plan) -> MoneyFact:
    price = plan.prices[0].price
    assert price
    return price


async def price(db: Conn, name: str = "Small") -> Money:
    value = first_price(await plan(db, name)).value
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
    assert first_price(small).evidence[0].checked_at == web.now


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
    assert first_price(await plan(db, "Small")).evidence[0].quote == "$24.50 / month"
    assert await states(db) == ["replaced", "published"]  # the old price is history
    assert await states(db, "acme-db/big") == ["published"]


async def test_an_older_page_never_replaces_a_newer_one(db: Conn, web: Web) -> None:
    await refresh(db)
    old = web.pages[PRICES]
    web.now += timedelta(days=2)
    web.edit("$20", "$24.50")
    await refresh(db)
    web.now += timedelta(days=2)
    web.failing[PRICES] = "timed_out"
    await run(db)  # a failure after it does not hide the newer copy
    web.failing.clear()
    web.now -= timedelta(days=3)  # a slow run that read its pages before both of the above
    web.pages[PRICES] = old
    assert await run(db) == ["acme-db: skipped, another run read newer pages"]
    assert (await price(db)).amount == Decimal("24.50")
    assert await states(db) == ["replaced", "published"]


async def test_a_run_that_saves_at_the_same_time_is_seen(db: Conn, db_url: str, web: Web) -> None:
    await refresh(db)
    await db.commit()
    web.edit("$20", "$24.50")
    async with await Conn.connect(db_url) as other:
        assert not await job._read_since(other, "acme-db", {})
        slow = asyncio.create_task(run(db))
        await asyncio.sleep(0.5)
        assert not slow.done()  # it waits for the other run to save
        await other.execute("update source_checks set last_checked_at = now() + interval '1 day'")
        await other.commit()
        assert await slow == ["acme-db: skipped, another run read newer pages"]
    assert (await price(db)).amount == 20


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


RATES_PAGE = "https://acme.example.com/rates"


@pytest.mark.parametrize(
    ("change", "failing", "gone"),
    [
        # The price needs both pages. Only the rate changed, and that page names no plan.
        ({RATES_PAGE: "| Frankfurt | 1.2 |"}, set[str](), False),
        # The page that names the plan could not be read, so nobody knows.
        ({RATES_PAGE: "| Frankfurt | 1.2 |"}, {PRICES}, False),
        ({PRICES: "# Big\n€50 / month", RATES_PAGE: "| Paris | 1.2 |"}, set[str](), True),
    ],
)
async def test_a_plan_is_gone_only_when_no_page_of_its_price_shows_it(
    db: Conn,
    web: Web,
    monkeypatch: pytest.MonkeyPatch,
    change: dict[str, str],
    failing: set[str],
    gone: bool,
) -> None:
    text = VENDORS.replace(
        "docs = {", f'rates = {{ url = "{RATES_PAGE}", covers = "prices" }}\ndocs = {{', 1
    ).replace(
        'quote = "$20 / month" }]',
        'quote = "$20 / month", under = "", '
        'also = [{ from = "rates", quote = "| Frankfurt | 1.1 |" }] }]',
        1,
    )
    # The list's own name for it. The page says only "Small".
    text = text.replace('name = "Small"', 'name = "Small in Frankfurt"', 1)
    for quote in ("1 GB of memory", "10 GB of storage"):
        text = text.replace(f'"{quote}"', f'"{quote}", under = "Small"')
    listing = vendors.parse(text)
    for module in (job, store):
        monkeypatch.setattr(module, "listings", lambda: listing)
    web.pages[RATES_PAGE] = "| Frankfurt | 1.1 |"
    await refresh(db)
    web.tomorrow()
    web.pages |= change
    web.failing = dict.fromkeys(failing, "blocked")
    (said,) = [line for line in await run(db) if line.startswith("acme-db/small: held")]
    assert ("not on the page any more" in said) == gone
    assert ("the quote for base is gone" in said) != gone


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
    assert not await store.approve(db, "acme-db/small")
    # The page does not say 40 any more, so 40 is not dated as read today.
    assert (await plan(db, "Small")).prices_checked_at == web.now - timedelta(days=1)
    assert (await plan(db, "Big")).prices_checked_at == web.now


async def test_a_change_while_a_plan_waits_replaces_what_is_held(db: Conn, web: Web) -> None:
    await refresh(db)
    web.edit("$20", "$40")
    await refresh(db)
    web.edit("$40", "$60")
    assert "20 USD to 60 USD" in (await run(db))[0]
    assert await states(db) == ["published", "replaced", "held"]

    web.edit("$60", "$20")
    assert await run(db) == ["acme-db/small: not held any more, the page is as published"]
    assert await store.held(db) == {}


async def test_a_rejected_answer_is_not_asked_for_again(db: Conn, web: Web) -> None:
    await refresh(db)
    web.edit("$20 / month", "Contact us")
    await refresh(db)
    assert len(web.asked) == 1
    await store.reject(db, "acme-db/small")
    web.tomorrow()
    assert await run(db) == []
    assert len(web.asked) == 1


async def test_a_price_approved_as_unknown_can_come_back(db: Conn, web: Web) -> None:
    await refresh(db)
    web.edit("$20 / month", "Contact us")
    await refresh(db)
    assert await store.approve(db, "acme-db/small")
    assert first_price(await plan(db, "Small")).status == "unknown"
    web.edit("Contact us", "Call us")
    assert await run(db) == []  # still unknown, so nothing to decide
    web.edit("Call us", "$20 / month")
    await refresh(db)
    assert (await price(db)).amount == 20


async def test_approving_another_fact_keeps_a_corrected_price_protected(db: Conn, web: Web) -> None:
    await refresh(db)
    version = (await store.published(db))["acme-db/small"]
    await store.publish(db, version.plan, replacing=version, by_person=True)
    web.edit("10 GB of storage", "Lots of storage")
    await refresh(db)
    assert await store.approve(db, "acme-db/small")
    assert (await store.published(db))["acme-db/small"].set_by_person

    web.edit("$20", "$21")
    await refresh(db)
    assert await store.approve(db, "acme-db/small")  # a person chose the new price
    assert not (await store.published(db))["acme-db/small"].set_by_person


async def test_an_edited_file_keeps_a_corrected_price(
    db: Conn, web: Web, monkeypatch: pytest.MonkeyPatch
) -> None:
    await refresh(db)
    version = (await store.published(db))["acme-db/small"]
    slot = vendors.Slot("price", "base")
    fixed = vendors.with_facts(version.plan, {slot: answer("23")})
    await store.publish(db, fixed, replacing=version, by_person=True)

    text = VENDORS.replace("2026-12-01T", "2026-12-03T")
    was = 'value = 1, from = "pricing", quote = "1 GB'
    assert was in text
    text = text.replace(was, was.replace("1", "2"))
    edited = vendors.parse(text)
    for module in (job, store):
        monkeypatch.setattr(module, "listings", lambda: edited)
    # Published before the edit. The database has the real time, not the test's.
    await db.execute("update plan_versions set created_at = '2026-12-02'")
    web.edit("1 GB", "2 GB")
    assert (await price(db)).amount == 23
    assert (await plan(db, "Small")).prices_checked_at == web.now  # not the file's date
    web.tomorrow()
    await refresh(db)
    assert (await price(db)).amount == 23
    assert (await plan(db, "Small")).prices_checked_at != web.now  # the page says 20
    assert (await plan(db, "Small")).limits[0].value.value == 2
    assert (await store.published(db))["acme-db/small"].set_by_person


async def test_an_edited_file_reaches_a_database_that_has_the_old_plans(
    db: Conn, web: Web, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Also when `checked` was left as it was. What the job read itself since then stays."""
    await refresh(db)
    web.tomorrow()
    web.edit("$20", "$21")
    await refresh(db)
    read_at = web.now

    def edit(text: str, old: str, new: str) -> str:
        assert text.count(old) == 1
        text = text.replace(old, new)
        for module in (job, store):
            monkeypatch.setattr(module, "listings", lambda: vendors.parse(text))
        return text

    async def says(memory: int, storage: int, dollars: int) -> None:
        small = await plan(db, "Small")
        assert [x.value.value for x in small.limits] == [memory, storage]
        assert (await price(db)).amount == dollars

    ten = 'value = 10, from = "pricing", quote = "10 GB'
    text = edit(VENDORS, ten, ten.replace("10", "15"))
    web.edit("10 GB", "15 GB")
    await says(1, 15, 21)
    assert (await plan(db, "Small")).prices_checked_at == read_at
    await refresh(db)
    await says(1, 15, 21)
    assert (await states(db)) == ["replaced", "replaced", "published"]
    assert await states(db, "acme-db/big") == ["published"]  # its part of the file is the same

    # A version from before the list was saved with it: the list wins.
    await db.execute("update plan_versions set listed = null")
    text = edit(
        text,
        'value = 1, from = "pricing", quote = "1 GB',
        'value = 2, from = "pricing", quote = "2 GB',
    )
    web.edit("1 GB", "2 GB")
    assert (await plan(db, "Small")).limits[0].value.value == 2
    await refresh(db)
    await says(2, 15, 21)

    # An edited price wins over the one the job read.
    edit(
        text,
        'value = 20, from = "pricing", quote = "$20',
        'value = 22, from = "pricing", quote = "$22',
    )
    web.edit("$21", "$22")
    await says(2, 15, 22)
    await refresh(db)
    await says(2, 15, 22)
    assert not await store.held(db)


async def test_new_dates_and_rates_in_the_file_are_not_an_edit(
    db: Conn, web: Web, monkeypatch: pytest.MonkeyPatch
) -> None:
    await refresh(db)
    before = await list_products(db)
    text = VENDORS.replace("usd = 1.10", "usd = 1.30").replace("2026-12-01T", "2026-12-02T")
    for module in (job, store):
        monkeypatch.setattr(module, "listings", lambda: vendors.parse(text))
    assert await list_products(db) == before


async def test_a_held_price_survives_a_failed_page(db: Conn, web: Web) -> None:
    await refresh(db)
    web.edit("$20", "$40")
    await refresh(db)
    web.failing[PRICES] = "blocked"
    web.pages[DOCS] = "# Connecting\nSession locks are gone."
    await refresh(db)
    held = (await store.held(db))["acme-db/small"].plan
    assert first_price(held).value != await price(db)

    web.failing.clear()
    await refresh(db)  # now both changes wait for one decision
    waiting = (await store.held(db))["acme-db/small"]
    assert "moved more than 25%" in waiting.because and "session_locks" in waiting.because


async def test_a_change_in_the_docs_does_not_ask_about_prices_again(db: Conn, web: Web) -> None:
    await refresh(db)
    web.edit("$20 / month", "Contact us")
    await refresh(db)
    await store.reject(db, "acme-db/small")
    web.asked.clear()
    web.pages[DOCS] = "# Connecting\nSession locks are gone."
    await db.execute("update source_checks set last_checked_at = now() - interval '8 days'")
    await refresh(db)
    assert [a.answer for a in web.asked] == ["yes_no"]


async def test_approving_one_price_keeps_the_others_protected(db: Conn, web: Web) -> None:
    await refresh(db)
    version = (await store.published(db))["acme-db/small"]
    extra = version.plan.prices[0].model_copy(update={"id": "extra", "price": answer("1")})
    old = version.plan.model_copy(update={"prices": [*version.plan.prices, extra]})
    await store.publish(db, old, replacing=version, by_person=True)
    version = (await store.published(db))["acme-db/small"]
    new = vendors.with_facts(old, {vendors.Slot("price", "extra"): answer("2")})
    await store.hold(db, new, "a person set this plan", instead_of=version)
    assert await store.approve(db, "acme-db/small")
    assert (await store.published(db))["acme-db/small"].set_by_person


@pytest.mark.parametrize(
    ("quote", "amount", "currency", "ok"),
    [
        ("$9 or €8", "9", "USD", True),
        ("$9 or €8", "9", "EUR", False),
        ("10 GB of storage", "10", "USD", False),
        ('"monthly": 12.0', "12", "USD", True),
        ("Price: 12 EUR", "12", "EUR", True),
    ],
)
def test_a_quote_must_say_the_amount(quote: str, amount: str, currency: str, ok: bool) -> None:
    assert read.says(quote, Decimal(amount), currency) is ok


async def test_an_allowance_and_a_ceiling_are_different_questions(db: Conn, web: Web) -> None:
    small = await plan(db, "Small")
    cutoff = PastLimitFact(
        status="verified", value="cutoff", evidence=small.limits[1].value.evidence
    )
    small.limits.append(small.limits[1].model_copy(update={"past_limit": cutoff}))
    questions = [job._question(small, vendors.Slot("limit", i)) for i in "12"]  # pyright: ignore[reportPrivateUsage]
    assert questions == [
        "How much storage in GB is included?",
        "What is the maximum storage in GB?",
    ]


async def test_two_products_on_one_page_do_not_share_a_quote(web: Web) -> None:
    """Both sell a plan at $20, and only the first one's price went up."""
    sections = [Section(heading="Postgres", text="$22"), Section(heading="Apps", text="$20")]
    page = Page(
        url=PRICES, settings=ReaderSettings(), status="ok", sections=sections, fetched_at=web.now
    )
    old = answer("20", quote="$20")
    old.evidence[0].section = "Postgres"
    assert read.still_there(old, {PRICES: page}, None) is None
    new = read.new_price(old, {PRICES: page}, None, {})
    assert new and isinstance(new.value, Money) and new.value.amount == 22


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


@pytest.mark.parametrize(
    ("error", "why"),
    [
        (SpendLimitReached("canary"), "AI limit reached"),
        (AnthropicKeyNotSet("canary"), "AnthropicKeyNotSet"),
        (nested(AIError), "AIError from ValueError"),
        (nested(RuntimeError), "RuntimeError from ValueError"),
    ],
    ids=["no money", "no key", "no answer", "anything"],
)
async def test_without_ai_the_price_stays_and_is_tried_again(
    db: Conn, web: Web, error: Exception, why: str
) -> None:
    await refresh(db)
    before = await plan(db, "Small")
    web.tomorrow()
    web.edit("$20 / month", "Only 22 dollars")
    web.ai_error = error
    said = "acme-db: the AI could not read a changed page, kept the last facts. "
    assert (await run(db))[0] == said + why
    assert await plan(db, "Small") == before

    web.ai_error = None
    web.answers["Small money"] = answer("22")
    await refresh(db)
    assert (await price(db)).amount == 22


async def test_it_stops_as_a_whole_when_it_may_not_pay_any_more(db: Conn, web: Web) -> None:
    await refresh(db)
    before = await plan(db, "Small")
    web.tomorrow()
    web.edit("$20 / month", "Only 22 dollars")
    web.ai_error = NotAllowed()
    with pytest.raises(NotAllowed):
        await refresh(db)
    await db.rollback()
    assert await plan(db, "Small") == before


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


async def test_only_tools_on_the_list(db: Conn) -> None:
    with pytest.raises(ValueError, match="nope"):
        await refresh(db, ["nope"])
