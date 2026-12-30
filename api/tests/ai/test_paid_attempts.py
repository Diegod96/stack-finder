"""One row for each attempt: what is sent once, what is answered again, and what a month holds."""

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpcore2
import httpx2
import psycopg
import pytest
from conftest import Claude, message

from stack_finder import deletion
from stack_finder.ai import (
    AIError,
    MayBePaid,
    TakenOver,
    end_run_calls,
    find_facts,
    set_limit,
    spending,
)
from stack_finder.ai.claude import CHEAP, ask
from stack_finder.db import Conn, connect
from stack_finder.prices import job, store, vendors
from stack_finder.shapes import SpendLimitReached
from stack_finder.workflow.events import add_event
from stack_finder.workflow.steps import STOPPED
from tests.ai.test_facts import PRODUCT, asks, page
from tests.conftest import save_project, save_run
from tests.prices.conftest import DOCS, PRICES, PRICING, VENDORS, Web
from tests.workflow.conftest import request

SCHEMA: dict[str, Any] = {"type": "object"}
ONE = Decimal("0.01")


async def a_run(db: Conn) -> str:
    asked = request()
    await save_project(db, asked.project)
    run = await save_run(db, asked)
    await db.commit()
    return run.id


async def a_price_day(db: Conn, day: str) -> str:
    scope = f"prices:{day}"
    await set_limit(db, scope, Decimal(1))
    await db.commit()
    return scope


async def call(conn: Conn, scope: str, text: str = "Hi", purpose: str = "explain") -> Any:
    content = [{"type": "text", "text": text}]
    return await ask(
        conn, scope, purpose=purpose, model=CHEAP, system="S", content=content, schema=SCHEMA
    )


async def rows(db: Conn) -> list[tuple[Any, ...]]:
    found = await db.execute("select state, actual_usd is null, reply from ai_calls order by id")
    all = await found.fetchall()
    await db.commit()
    return all


async def test_an_answer_is_given_again_and_not_paid_for_again(db: Conn, ai: Claude) -> None:
    scope = await a_run(db)
    ai.replies = [message({"a": "x\0y"})]
    assert await call(db, scope) == {"a": "x\0y"}
    assert await call(db, scope) == {"a": "x\0y"}
    assert len(ai.asked) == 1
    assert await rows(db) == [("answered", False, {"a": "x\0y"})]


async def test_another_request_under_the_same_key_is_not_sent(db: Conn, ai: Claude) -> None:
    scope = await a_run(db)
    ai.replies = [message({})]
    await call(db, scope)
    with pytest.raises(RuntimeError, match="another request"):
        await call(db, scope, "Changed")
    assert len(ai.asked) == 1


@pytest.mark.parametrize("state", ["dispatching", "unsure"])
async def test_what_may_have_been_charged_is_not_sent_again(
    db: Conn, ai: Claude, state: str
) -> None:
    scope = await a_run(db)
    ai.replies = [message({})]
    await call(db, scope)
    await db.execute("update ai_calls set state = %s, reply = null", [state])
    await db.commit()
    with pytest.raises(MayBePaid):
        await call(db, scope)
    assert len(ai.asked) == 1 and len(await rows(db)) == 1


async def test_one_unsure_call_stops_every_other_call_of_its_run(db: Conn, ai: Claude) -> None:
    scope, other = await a_run(db), await a_run(db)
    ai.replies = [message({})]
    await call(db, scope)
    await db.execute("update ai_calls set state = 'unsure'")
    await db.commit()
    with pytest.raises(MayBePaid):
        await call(db, scope, purpose="facts:another")
    await call(db, other)
    assert len(ai.asked) == 2


@pytest.mark.parametrize("fails", [500, "refused"])
@pytest.mark.parametrize("kind", ["run", "price"])
async def test_a_definite_failure_is_told_again_in_a_run_only(
    db: Conn, ai: Claude, monkeypatch: pytest.MonkeyPatch, fails: int | str, kind: str
) -> None:
    scope = await a_run(db) if kind == "run" else await a_price_day(db, "2026-12-01")
    sent = 0

    async def handle(request: httpx2.Request) -> httpx2.Response:
        nonlocal sent
        sent += 1
        if fails == "refused":
            raise httpx2.ConnectError("refused", request=request)
        return httpx2.Response(500, json={"type": "error", "error": {"type": "x", "message": ""}})

    monkeypatch.setattr(ai, "handle", handle)
    for _ in range(2):
        with pytest.raises(AIError, match="did not answer"):
            await call(db, scope)
    # A price may be tried again another time.
    assert sent == (1 if kind == "run" else 2)
    assert {state for state, _, _ in await rows(db)} == {"answered" if kind == "run" else "closed"}


@pytest.mark.parametrize("lost", [httpx2.ReadTimeout, httpx2.WriteTimeout, ValueError])
async def test_a_lost_answer_leaves_the_call_unsure(
    db: Conn, ai: Claude, monkeypatch: pytest.MonkeyPatch, lost: type[Exception]
) -> None:
    scope = await a_run(db)

    async def handle(request: httpx2.Request) -> httpx2.Response:
        raise lost("gone")

    monkeypatch.setattr(ai, "handle", handle)
    for _ in range(2):
        with pytest.raises(MayBePaid):
            await call(db, scope)
    assert await rows(db) == [("unsure", True, None)]


@pytest.mark.parametrize("answer", [200, 500])
async def test_a_late_reply_revives_nothing(
    db: Conn, db_url: str, ai: Claude, monkeypatch: pytest.MonkeyPatch, answer: int
) -> None:
    scope = await a_run(db)

    async def handle(sent: httpx2.Request) -> httpx2.Response:
        async with await psycopg.AsyncConnection.connect(db_url) as other:
            await other.execute("update runs set status = 'failed' where id = %s", [scope])
            assert await end_run_calls(other, scope)
        return httpx2.Response(answer, json=message({}) if answer == 200 else {})

    monkeypatch.setattr(ai, "handle", handle)
    with pytest.raises(TakenOver):
        await call(db, scope)
    assert await rows(db) == [("unsure", True, None)]
    with pytest.raises(TakenOver):  # the run is over
        await call(db, scope, purpose="facts:another")


async def test_only_one_claims_an_attempt(db: Conn, db_url: str) -> None:
    scope = await a_run(db)
    made = await spending.reserve(db, scope, "explain", CHEAP, ONE, "key", "digest")
    assert isinstance(made, int)
    async with await psycopg.AsyncConnection.connect(db_url) as other:
        won = await asyncio.gather(
            spending.claim(db, made), spending.claim(other, made), return_exceptions=True
        )
    assert sorted(type(x).__name__ for x in won) == ["NoneType", "TakenOver"]


async def test_two_at_once_send_one_request(db: Conn, db_url: str, ai: Claude) -> None:
    scope = await a_run(db)
    ai.replies = [message({})]
    async with await psycopg.AsyncConnection.connect(db_url) as other:
        got = await asyncio.gather(call(db, scope), call(other, scope), return_exceptions=True)
    assert len(ai.asked) == 1 and len(await rows(db)) == 1
    assert all(x == {} or isinstance(x, MayBePaid | TakenOver) for x in got), got


async def test_a_price_attempt_is_the_same_the_next_day(db: Conn, ai: Claude) -> None:
    before, after = await a_price_day(db, "2026-12-01"), await a_price_day(db, "2026-12-02")
    ai.replies = [message({"a": 1})]
    assert await call(db, before) == {"a": 1}
    assert await call(db, after) == {"a": 1}
    assert len(ai.asked) == 1
    await db.execute("update ai_calls set state = 'dispatching'")
    await db.commit()
    with pytest.raises(MayBePaid):
        await call(db, after)
    await call(db, after, "A changed page")
    assert len(ai.asked) == 2


# --- The month ------------------------------------------------------------------------------


async def month(db: Conn, bucket: str, usd: Decimal) -> None:
    await db.execute("update month_limits set limit_usd = %s where bucket = %s", [usd, bucket])
    await db.commit()


@pytest.mark.parametrize("bucket", ["research", "prices"])
async def test_the_last_of_a_months_money_goes_to_one(db: Conn, db_url: str, bucket: str) -> None:
    if bucket == "research":
        one, two = await a_run(db), await a_run(db)
    else:
        one, two = await a_price_day(db, "a"), await a_price_day(db, "b")
    await month(db, bucket, ONE)
    async with await psycopg.AsyncConnection.connect(db_url) as other:
        async with db.transaction():
            await spending._reserve(db, one, "p", CHEAP, ONE, None, None)  # pyright: ignore[reportPrivateUsage]
            second = asyncio.create_task(spending.set_aside(other, two, "p", CHEAP, ONE))
            await asyncio.wait([second], timeout=0.5)
            assert not second.done()  # it waits for the first
        await db.commit()
        with pytest.raises(SpendLimitReached, match="this month"):
            await second


async def test_a_month_is_a_utc_month_and_each_bucket_is_its_own(db: Conn) -> None:
    run, price = await a_run(db), await a_price_day(db, "a")
    await db.execute("set timezone = 'Pacific/Kiritimati'")  # the server's zone must not matter
    start = "date_trunc('month', now(), 'UTC')"
    for scope, usd in ((run, 1), (price, 2)):
        await set_limit(db, scope, Decimal(100))  # only the month holds here
        await db.execute(
            "insert into ai_calls (scope, purpose, model, estimate_usd, created_at) values "
            f"(%s, 'p', 'm', 9, {start} - interval '1 second'), "
            f"(%s, 'p', 'm', %s, {start})".encode(),
            [scope, scope, Decimal(usd) / 100],
        )
    await db.execute(
        "insert into purged_charges values "
        "(date_trunc('month', now() at time zone 'UTC')::date - 1, 'm', 1, 9, 0, 0), "
        "(date_trunc('month', now() at time zone 'UTC')::date, 'm', 1, 0.03, 1, 0.04)"
    )
    await db.commit()
    for scope, bucket, used in ((run, "research", "0.08"), (price, "prices", "0.02")):
        await month(db, bucket, Decimal(used) + ONE)
        await spending.set_aside(db, scope, "p", "m", ONE)
        with pytest.raises(SpendLimitReached, match="this month"):
            await spending.set_aside(db, scope, "p", "m", Decimal("0.001"))


async def test_a_month_with_no_row_refuses(db: Conn) -> None:
    run = await a_run(db)
    await db.execute("delete from month_limits")
    await db.commit()
    with pytest.raises(ValueError, match="month_limits"):
        await spending.set_aside(db, run, "p", "m", ONE)


async def test_deleting_a_run_does_not_free_month_money(db: Conn) -> None:
    run, after = await a_run(db), await a_run(db)
    await spending.set_aside(db, run, "p", "m", ONE)
    await db.execute("insert into run_inputs values (%s, 'alpha', '{}')", [run])
    await db.commit()
    tables = set(deletion.OF_A_RUN) - set(deletion.CHECKPOINTS)
    assert await deletion._purge_run(db, run, tables)  # pyright: ignore[reportPrivateUsage]
    await db.commit()
    await month(db, "research", ONE)
    with pytest.raises(SpendLimitReached, match="this month"):
        await spending.set_aside(db, after, "p", "m", ONE)


async def test_the_months_as_proposed(db: Conn) -> None:
    found = await db.execute("select bucket, limit_usd from month_limits order by bucket")
    assert await found.fetchall() == [("prices", 3), ("research", 4)]


# --- Two price checks of one tool -------------------------------------------------------------

NOW = "Every plan now costs $22 per month"


@pytest.fixture
async def web(db: Conn, ai: Claude, monkeypatch: pytest.MonkeyPatch) -> Web:
    """An invented vendor, read once, whose price then changed in a way only the AI can read."""
    listed = vendors.parse(VENDORS)
    web = Web(
        pages={
            PRICES: PRICING,
            DOCS: "# Connecting\nDirect connections keep session locks.",
            job.RATES_URL: "<Cube time='2026-12-02'><Cube currency='USD' rate='1.20'/></Cube>",
        }
    )
    for module in (job, store):
        monkeypatch.setattr(module, "listings", lambda: listed)
    monkeypatch.setattr(job, "read_pages", web.read_pages)
    await job.run(db)
    web.edit("$20 / month", NOW)
    web.tomorrow()
    answer = {"id": "q0", "page": 1, "quote": NOW, "value": "22", "currency": "USD"}
    ai.replies = [message({"answers": [answer], "not_stated": []})]
    return web


async def test_a_page_that_fails_leaves_the_paid_answer_for_the_next_check(
    db: Conn, ai: Claude, web: Web, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def crash(*args: object) -> None:
        raise RuntimeError("lost before the price was saved")

    with monkeypatch.context() as broken:
        broken.setattr(job, "_save_check", crash)
        await job.run(db)
    web.tomorrow()
    web.failing[PRICES] = "timed_out"
    await job.run(db)
    assert [state for state, _, _ in await rows(db)] == ["answered"]
    web.failing.clear()
    web.tomorrow()
    said = await job.run(db)
    assert len(ai.asked) == 1 and any("published" in line for line in said), said
    assert await rows(db) == [("closed", False, None)]


async def test_no_stronger_model_is_asked_after_the_run_said_that_it_stops(
    db: Conn, db_url: str, ai: Claude, monkeypatch: pytest.MonkeyPatch
) -> None:
    scope = await a_run(db)
    await set_limit(db, scope, Decimal(1))
    await db.commit()
    ai.replies = [message({"answers": [], "not_stated": []})]  # so the stronger model is next
    answer = ai.handle

    async def while_another_tool_stops(request: httpx2.Request) -> httpx2.Response:
        async with connect(db_url) as other:
            await add_event(other, scope, "other_tools", STOPPED)
        return await answer(request)

    monkeypatch.setattr(ai, "handle", while_another_tool_stops)
    with pytest.raises(SpendLimitReached, match="has stopped"):
        await find_facts(db, scope, PRODUCT, [page()], asks())
    assert ai.models == [CHEAP]


class Connecting(httpcore2.AsyncMockBackend):
    """In place of the network. It does `meanwhile` first, and nobody answers."""

    def __init__(self, meanwhile: Callable[[], Awaitable[None]]) -> None:
        self.meanwhile, self.sent = meanwhile, list[bytes]()

    async def connect_tcp(self, *_: Any, **__: Any) -> httpcore2.AsyncNetworkStream:
        await self.meanwhile()
        stream = httpcore2.AsyncMockStream([])

        async def write(buffer: bytes, timeout: float | None = None) -> None:  # noqa: ASYNC109
            self.sent.append(buffer)

        stream.write = write
        return stream


@pytest.fixture
def connecting(monkeypatch: pytest.MonkeyPatch) -> Callable[..., Connecting]:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "made-up")

    def set_up(meanwhile: Callable[[], Awaitable[None]]) -> Connecting:
        wire = Connecting(meanwhile)
        monkeypatch.setattr("httpcore2._async.connection_pool.AutoBackend", lambda: wire)
        return wire

    return set_up


@pytest.mark.parametrize("prices", [False, True])
@pytest.mark.parametrize(
    "meanwhile",
    [
        # Midnight at the end of a month, seen from the call.
        "update ai_calls set created_at = date_trunc('month', now(), 'UTC') - interval '1 second'",
        "update month_limits set limit_usd = 0",
        # What another took of the month after this one was set aside.
        "insert into ai_calls (scope, purpose, model, estimate_usd) "
        "select scope, 'p', 'm', 4 from ai_calls",
    ],
)
async def test_what_does_not_fit_any_more_right_before_the_first_byte_is_not_sent(
    db: Conn, db_url: str, connecting: Callable[..., Connecting], meanwhile: str, prices: bool
) -> None:
    scope = await (a_price_day(db, "2026-12-01") if prices else a_run(db))

    async def change() -> None:
        async with connect(db_url) as other:
            await other.execute(meanwhile.encode())

    wire = connecting(change)
    with pytest.raises(SpendLimitReached, match="does not fit"):
        await call(db, scope)
    assert wire.sent == []
    left = await db.execute(
        "select from ai_calls where scope = %s and purpose = 'explain'", [scope]
    )
    assert left.rowcount == 0  # it costs nothing


@pytest.mark.parametrize("prices", [False, True])
async def test_a_month_that_ends_while_the_claim_itself_waits_is_not_paid_from(
    db: Conn,
    db_url: str,
    connecting: Callable[..., Connecting],
    monkeypatch: pytest.MonkeyPatch,
    prices: bool,
) -> None:
    """After it has looked at Postgres's clock, it adds up the month, which can be held up."""
    scope = await (a_price_day(db, "2026-12-01") if prices else a_run(db))
    now = datetime.now(UTC)
    monkeypatch.setattr(spending, "_now", lambda: now)
    async with connect(db_url) as other:

        async def hold() -> None:
            await other.execute("lock table purged_charges in access exclusive mode")

        async def held() -> bool:
            waits = (
                "select from pg_locks where relation = 'purged_charges'::regclass and not granted"
            )
            return (await other.execute(waits)).rowcount > 0

        wire = connecting(hold)
        calling = asyncio.create_task(call(db, scope))
        async with asyncio.timeout(20):
            while not await held():  # noqa: ASYNC110
                await asyncio.sleep(0.01)
        now += timedelta(days=32)
        await other.rollback()
        with pytest.raises(SpendLimitReached, match="new month"):
            await calling
    assert wire.sent == [] and await rows(db) == []


async def test_a_call_that_never_connects_fails_once_and_keeps_its_estimate(
    db: Conn, connecting: Callable[..., Connecting]
) -> None:
    scope, tried = await a_run(db), 0

    async def refuse() -> None:
        nonlocal tried
        tried += 1
        raise httpcore2.ConnectError("refused")

    wire = connecting(refuse)
    for _ in range(2):  # the second is told what became of the first
        with pytest.raises(AIError, match="did not answer"):
            await call(db, scope)
    assert tried == 1 and wire.sent == [] and await rows(db) == [("answered", True, None)]


async def test_the_daily_job_says_that_the_budget_is_switched_off_on_purpose(
    db: Conn, ai: Claude, web: Web
) -> None:
    await db.execute("update month_limits set limit_usd = 0")
    await db.commit()
    said = "\n".join(await job.run(db))
    assert "This month's AI budget is not available: it is switched off on purpose" in said
    assert job.NOT_CHECKED not in said and ai.asked == []


async def is_free(conn: Conn) -> bool:
    """Whether another check of this tool could start now."""
    name = "hashtextextended('checking:acme-db', 0)"
    taken = await conn.execute(f"select pg_try_advisory_lock({name})".encode())
    [(free,)] = await taken.fetchall()
    if free:
        await conn.execute(f"select pg_advisory_unlock({name})".encode())
    await conn.commit()
    return free


async def test_two_price_checks_of_one_tool_pay_once(
    db: Conn, db_url: str, ai: Claude, web: Web, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first is held just before it asks, and the second starts meanwhile."""
    real, gate = job._ask, asyncio.Event()  # pyright: ignore[reportPrivateUsage]
    held: list[asyncio.Task[Any]] = []

    async def ask_late(*args: Any) -> Any:
        if asyncio.current_task() in held:
            await gate.wait()
        return await real(*args)

    monkeypatch.setattr(job, "_ask", ask_late)
    async with await psycopg.AsyncConnection.connect(db_url) as other:
        held.append(first := asyncio.create_task(job.run(other)))
        await asyncio.sleep(0.5)
        second = asyncio.create_task(job.run(db))
        await asyncio.wait([second], timeout=1)
        assert not second.done()
        gate.set()
        await asyncio.wait_for(asyncio.gather(first, second), 20)
    assert len(ai.asked) == 1


async def test_a_waiting_check_decides_from_what_was_saved_meanwhile(
    db: Conn, db_url: str, ai: Claude, web: Web
) -> None:
    async with await psycopg.AsyncConnection.connect(db_url) as other:
        await other.execute("select pg_advisory_lock(hashtextextended('checking:acme-db', 0))")
        await other.commit()
        waiting = asyncio.create_task(job.run(db))
        await asyncio.wait([waiting], timeout=1)
        assert not waiting.done()
        await other.execute("update source_checks set last_checked_at = now() + interval '1 day'")
        await other.commit()
        # The holder dies, as a crash would end it: Postgres lets the next one through.
        async with await psycopg.AsyncConnection.connect(db_url) as admin:
            await admin.execute("select pg_terminate_backend(%s)", [other.info.backend_pid])
        said = await asyncio.wait_for(waiting, 20)
    assert said == ["acme-db: skipped, another run read newer pages"]
    assert not ai.asked


async def test_a_check_that_breaks_its_transaction_still_lets_go(
    db: Conn, db_url: str, web: Web, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(conn: Conn, *args: Any) -> list[str]:
        with contextlib.suppress(psycopg.errors.DivisionByZero):
            await conn.execute("select 1 / 0")  # and nothing but a rollback works now
        raise RuntimeError("broke")

    monkeypatch.setattr(job, "_check", broken)
    [said] = await job.run(db)
    assert "could not be checked: RuntimeError" in said
    async with await psycopg.AsyncConnection.connect(db_url) as other:
        assert await is_free(other)
