"""The last step before money is spent, or something private is saved or sent. The real code that
asks Claude and the paid reader runs here, up to stand-ins that listen on this machine."""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock

import httpx
import psycopg
import pytest
from fastapi import HTTPException
from psycopg import AsyncConnection

from stack_finder import ai as ai_folder
from stack_finder import auth, prices, projects, reader, workflow
from stack_finder.ai import claude, facts
from stack_finder.db import Conn
from stack_finder.permission import NotAllowed, only_while
from stack_finder.reader import pages
from stack_finder.shapes import Project, ProjectSource, Run
from stack_finder.workflow import runs

from .ai.conftest import Claude, ai, message
from .conftest import save_project, start
from .people import A_ID, A, Clerk, acting_as, token
from .prices.conftest import nested
from .reader.test_pages import Reader, scraped
from .test_access import DESCRIPTION, SIZE, Clock, clock, until, written
from .workflow.conftest import World, body, finished, request, two_days_ago, world

__all__ = ["ai", "clock", "world"]  # fixtures


@pytest.fixture(autouse=True)
def database(db_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", db_url)


async def remove_a(db: Conn) -> None:
    await db.execute("update members set disabled_at = now() where id = %s", [A_ID])
    await db.commit()


async def saved(db: Conn) -> list[int]:
    counts = "select (select count(*) from runs), (select count(*) from spend_limits)"
    row = await (await db.execute(counts)).fetchone()
    await db.commit()
    assert row
    return [*row]


# --- Before a run is saved ----------------------------------------------------


@pytest.mark.parametrize(
    ("how", "status"), [("token", 401), ("removed", 403), ("revoked", 401), ("broken", 500)]
)
async def test_a_refused_start_leaves_nothing_behind(
    how: str,
    status: int,
    db: Conn,
    world: World,
    clerk: Clerk,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await save_project(db, request().project)
    real = ai_folder.set_limit

    async def meanwhile(conn: Conn, scope: str, limit_usd: Decimal) -> None:
        await real(conn, scope, limit_usd)
        if how == "token":
            clock.now += 61
        elif how == "removed":
            await remove_a(db)
        elif how == "revoked":
            clerk.status["sess_a"] = "revoked"
            clock.now += 10
        else:
            raise OSError("the database went away")

    monkeypatch.setattr(ai_folder, "set_limit", meanwhile)
    async with acting_as(A) as client:
        answer = await client.post("/api/runs", json=body(request()))
    assert answer.status_code == status
    assert await saved(db) == [0, 0]
    assert not [t for t in asyncio.all_tasks() if t.get_name().startswith("run ")]
    assert world.untouched()


async def test_a_run_is_saved_before_it_starts(
    db: Conn, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    await save_project(db, request().project)
    seen: list[tuple[str, str]] = []
    monkeypatch.setattr(workflow, "start_run", lambda id, _, session: seen.append((id, session)))
    async with acting_as(A) as client:
        run = (await client.post("/api/runs", json=body(request()))).json()
    assert seen == [(run["id"], "sess_a")] and await saved(db) == [1, 1]


@pytest.mark.parametrize(
    ("how", "status"),
    [
        ("nothing", 202),
        ("token", 401),
        ("removed", 403),
        ("revoked", 401),
        ("outage", 503),
        ("revoked, asked by another tab", 401),
        ("outage, seen by another tab", 503),
        ("lost connection", 500),
    ],
)
async def test_a_start_that_is_refused_after_it_was_saved_never_spends(
    how: str,
    status: int,
    db: Conn,
    db_url: str,
    world: World,
    clerk: Clerk,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The commit itself is slow, and access ends before it returns. Then all is well again, and
    our Worker asks for the runs that are not finished."""
    await save_project(db, request().project)
    real = AsyncConnection.commit
    slow = 0

    async def commit(conn: Any) -> None:
        nonlocal slow
        await real(conn)
        if slow or not (await db.execute("select from runs")).rowcount:
            return await db.rollback()
        slow += 1
        await db.rollback()
        if how == "token":
            clock.now += 61
        elif how == "removed":
            await remove_a(db)
        elif how == "lost connection":
            raise psycopg.OperationalError("canary")
        elif how != "nothing":
            await sign_in_ends(how, clerk, clock)

    monkeypatch.setattr(AsyncConnection, "commit", commit)
    async with acting_as(A) as client:
        answer = await client.post("/api/runs", json=body(request()))
    monkeypatch.setattr(AsyncConnection, "commit", real)
    assert slow == 1 and answer.status_code == status
    found = await (await db.execute("select id, session_id from runs")).fetchone()
    await db.commit()
    assert found  # it was saved, and that cannot be undone for certain
    if status == 202:
        assert (await finished(db, found[0])).status == "done"
        return
    assert found[0] not in answer.text and found[1] is None
    assert not [t for t in asyncio.all_tasks() if t.get_name().startswith("run ")]

    clerk.broken, clerk.status["sess_a"] = None, "active"
    await db.execute("update members set disabled_at = null where id = %s", [A_ID])
    await db.commit()
    asked = clerk.asked.copy()
    async with acting_as(None) as cloud:
        assert (await cloud.get("/api/unfinished-runs")).json() == [found[0]]
        assert not [t for t in asyncio.all_tasks() if t.get_name().startswith("run ")]
        await db.execute("update runs set created_at = created_at - interval '1 min'")
        await db.commit()
        await cloud.get("/api/unfinished-runs")
        run = await finished(db, found[0])
        assert (await cloud.get("/api/unfinished-runs")).json() == []
    assert run.status == "failed" and run.cost_usd == 0 and run.report is None
    assert world.untouched() and clerk.asked == asked


async def test_asking_what_is_unfinished_does_not_end_a_run_that_is_just_starting(
    db: Conn, db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    await save_project(db, request().project)
    real = workflow.start_run

    async with acting_as(None) as cloud, acting_as(A) as client:
        waiting: list[tuple[str, str, str | None]] = []
        monkeypatch.setattr(workflow, "start_run", lambda *args: waiting.append(args))
        started = (await client.post("/api/runs", json=body(request()))).json()
        assert (await cloud.get("/api/unfinished-runs")).json() == [started["id"]]
        real(*waiting[0])
        assert (await finished(db, started["id"])).status == "done"


# --- While Clerk is asked for the last time -----------------------------------


@pytest.mark.parametrize("what", ["read", "decide", "import", "start"])
async def test_a_member_who_is_removed_during_the_last_question(
    what: str,
    db: Conn,
    db_url: str,
    world: World,
    clerk: Clerk,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = await finished(db, (await start(db, request(), db_url=db_url)).id)
    before = await written(db)

    def then_ask_again(real: Callable[..., Awaitable[Any]]) -> Any:
        async def slow(*args: Any, **more: Any) -> Any:
            found = await real(*args, **more)
            clock.now += 10
            clerk.asked.clear()
            clerk.answering.clear()
            return found

        return slow

    async def read_project(_: ProjectSource) -> Project:
        return request().project.model_copy(update={"id": "new"})

    monkeypatch.setattr(workflow, "get_report", then_ask_again(workflow.get_report))
    monkeypatch.setattr(workflow, "save_run", then_ask_again(workflow.save_run))
    monkeypatch.setattr(projects, "read_project", then_ask_again(read_project))
    how, url, sent = {
        "read": ("GET", f"/api/reports/{run.id}", None),
        "decide": ("POST", "/api/decide", {"report_id": run.id, "size": SIZE}),
        "import": ("POST", "/api/projects", DESCRIPTION),
        "start": ("POST", "/api/runs", body(request())),
    }[what]
    async with acting_as(A) as client:
        asking = asyncio.create_task(client.request(how, url, json=sent))
        await until(lambda: clerk.asked and not clerk.answering.is_set())
        await remove_a(db)
        clerk.answering.set()  # Clerk still says that the session is active
        answer = await asking
    assert answer.status_code == 403 and "beta" not in answer.text
    assert await written(db) == before + (what == "import")  # only that they tried


async def test_a_run_whose_member_is_removed_while_clerk_is_asked(
    db: Conn, db_url: str, clerk: Clerk
) -> None:
    """The check itself, as this one may be the last before a paid request."""
    await save_project(db, request().project)
    run = await workflow.save_run(db, request(), owner_id=A_ID)
    await db.execute("update runs set session_id = %s", [A.session])
    await db.commit()
    still_allowed = runs._still_allowed  # pyright: ignore[reportPrivateUsage]
    await still_allowed(run.id, db_url)
    auth._yes.clear()  # pyright: ignore[reportPrivateUsage]
    clerk.asked.clear()
    clerk.answering.clear()
    asking = asyncio.create_task(still_allowed(run.id, db_url))
    await until(lambda: clerk.asked)
    await remove_a(db)
    clerk.answering.set()
    with pytest.raises(NotAllowed):
        await asking


# --- While the membership is looked up for the last time -----------------------

HOW = ["revoked", "outage", "revoked, asked by another tab", "outage, seen by another tab"]


async def sign_in_ends(how: str, clerk: Clerk, clock: Clock) -> None:
    """Within the ten seconds only another tab's question can tell."""
    if how.startswith("revoked"):
        clerk.status["sess_a"] = "revoked"
    else:
        clerk.broken = httpx.Response(500)
    if how.endswith("tab"):
        with pytest.raises(HTTPException):
            await auth.check_session(A, fresh=True)
    else:
        clock.now += 10


@pytest.mark.parametrize("how", HOW)
@pytest.mark.parametrize(
    ("what", "last"),
    [("read", 2), ("read", 3), ("decide", 3), ("import", 2), ("start", 2)],
    ids=["read", "read, to send", "decide, to send", "import, to save", "start, to save"],
)
async def test_a_sign_in_that_ends_during_the_last_look_at_the_members(
    what: str,
    last: int,
    how: str,
    db: Conn,
    db_url: str,
    world: World,
    clerk: Clerk,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = await finished(db, (await start(db, request(), db_url=db_url)).id)
    before, did, looks = await written(db), await saved(db), 0
    real = auth.owner

    async def slow(*args: Any) -> Any:
        nonlocal looks
        found = await real(*args)
        looks += 1
        if looks == last:
            await sign_in_ends(how, clerk, clock)
        return found

    async def read_project(_: ProjectSource) -> Project:
        nonlocal looks
        looks = 0  # the ones after this are for saving it
        return request().project.model_copy(update={"id": "new"})

    monkeypatch.setattr(auth, "owner", slow)
    monkeypatch.setattr(projects, "read_project", read_project)
    if what == "import":
        monkeypatch.setattr("stack_finder.app.count_import", AsyncMock())
    how_sent, url, sent = {
        "read": ("GET", f"/api/reports/{run.id}", None),
        "decide": ("POST", "/api/decide", {"report_id": run.id, "size": SIZE}),
        "import": ("POST", "/api/projects", DESCRIPTION),
        "start": ("POST", "/api/runs", body(request())),
    }[what]
    async with acting_as(A) as client:
        answer = await client.request(how_sent, url, json=sent)
    assert answer.status_code == (401 if how.startswith("revoked") else 503)
    assert "beta" not in answer.text
    assert await written(db) == before and await saved(db) == did
    assert not [t for t in asyncio.all_tasks() if t.get_name().startswith("run ")]


async def test_a_slow_last_look_is_made_again_but_not_for_ever(
    clerk: Clerk, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    real, looks, slow_ones = auth.owner, 0, 1

    async def slow(*args: Any) -> Any:
        nonlocal looks
        looks += 1
        if 1 < looks <= 1 + slow_ones:
            clock.now += 10
        return await real(*args)

    monkeypatch.setattr(auth, "owner", slow)
    async with acting_as(A) as client:
        assert (await client.get("/api/categories")).status_code == 200
        assert clerk.asked == {"sess_a": 2} and looks == 4  # one of each was repeated
        looks, slow_ones = 0, 1000
        client.headers["x-stack-user-token"] = token(A, exp=int(clock.now) + 300)
        assert (await client.get("/api/categories")).status_code == 503
        assert looks == 1 + auth.CHECKS_AT_MOST


@pytest.mark.parametrize("how", [*HOW, "revoked while leaving", "outage while leaving"])
async def test_nothing_is_bought_when_the_sign_in_ends_during_the_last_look(
    how: str,
    db: Conn,
    db_url: str,
    ai: Claude,
    clerk: Clerk,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Through the real code that reserves the money and asks Claude."""
    monkeypatch.setattr(runs, "ASK_AGAIN_S", 0.01)
    await save_project(db, request().project)
    run = await workflow.save_run(db, request(), owner_id=A_ID)
    await db.execute("update runs set session_id = %s", [A.session])
    await db.commit()
    real_look, real_connect = runs._starter, runs.connect  # pyright: ignore[reportPrivateUsage]
    looks = left = 0
    leaving = how.endswith("leaving")

    async def slow(*args: Any) -> Any:
        nonlocal looks
        found = await real_look(*args)
        looks += 1
        if looks == 4 and not leaving:  # two for each check, and the second check is the last
            await sign_in_ends(how, clerk, clock)
        return found

    @asynccontextmanager
    async def connect(url: str) -> AsyncIterator[Conn]:
        nonlocal left
        async with real_connect(url) as conn:
            yield conn
        left += 1
        if left == 2 and leaving:
            await sign_in_ends(how, clerk, clock)

    monkeypatch.setattr(runs, "_starter", slow)
    monkeypatch.setattr(runs, "connect", connect)
    ai.replies = [message({})]

    async def pay() -> object:
        only_while(lambda: runs._still_allowed(run.id, db_url))  # pyright: ignore[reportPrivateUsage]
        return await claude.ask(
            db, run.id, purpose="x", model=claude.CHEAP, system="S", content=[], schema={}
        )

    paying = asyncio.create_task(pay())
    if how.startswith("revoked"):
        with pytest.raises(NotAllowed):
            await paying
        assert not ai.asked and await ai_folder.spent(db, run.id) == 0
        return
    asked = clerk.asked["sess_a"]
    await until(lambda: clerk.asked["sess_a"] > asked + 3)
    assert not ai.asked and not paying.done()
    clerk.broken = None  # and then it is asked once
    assert await paying == {} and len(ai.asked) == 1


# --- While a report is saved --------------------------------------------------


@pytest.mark.parametrize("how", ["removed", "revoked", "outage"])
@pytest.mark.parametrize("wait", ["adding up the costs", "the last write"])
async def test_no_report_is_saved_when_access_ends_meanwhile(
    wait: str,
    how: str,
    db: Conn,
    db_url: str,
    world: World,
    clerk: Clerk,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(runs, "ASK_AGAIN_S", 0.01)
    real_spent, real_finish = ai_folder.spent, runs._finish  # pyright: ignore[reportPrivateUsage]
    ended = False

    async def end() -> None:
        nonlocal ended
        if ended or not world.stories_read:  # the costs are also added up for each event
            return
        ended = True
        if how == "removed":
            await remove_a(db)
        else:
            await sign_in_ends(how, clerk, clock)

    async def spent(*args: Any) -> Decimal:
        found = await real_spent(*args)
        if wait == "adding up the costs":
            await end()
        return found

    async def finish(conn: Conn, run_id: str, status: str, error: str | None = None) -> None:
        await real_finish(conn, run_id, status, error)
        if wait == "the last write" and status == "done":
            await end()

    monkeypatch.setattr(ai_folder, "spent", spent)
    monkeypatch.setattr(runs, "_finish", finish)
    started = await start(db, request(), db_url=db_url)
    paid = "select count(*), sum(actual_usd) from ai_calls"
    reports = "select from reports where run_id = %s"
    costs = None
    if how == "outage":
        await until(lambda: ended)
        asked = clerk.asked["sess_a"]
        await until(lambda: clerk.asked["sess_a"] > asked + 3)
        # It waits with nothing saved, and nothing locked.
        locked = "select status from runs where id = %s for update nowait"
        assert await (await db.execute(locked, [started.id])).fetchone() == ("running",)
        assert (await db.execute(reports, [started.id])).rowcount == 0
        costs = await (await db.execute(paid)).fetchone()
        await db.commit()
        clerk.broken = None
    run = await finished(db, started.id)
    if how == "outage":
        assert run.status == "done" and run.report
        assert (await db.execute(reports, [started.id])).rowcount == 1
        assert await (await db.execute(paid)).fetchone() == costs  # nothing was paid for again
        assert world.explained == world.stories_read == 1
    else:
        assert run.status == "failed" and run.error and "sign-in" in run.error
        assert run.report is None and (await db.execute(reports, [started.id])).rowcount == 0
    assert ended


async def test_a_yes_ends_with_the_token_it_was_given_for(clerk: Clerk, clock: Clock) -> None:
    ends = int(clock.now) + 5
    async with acting_as(A) as client:
        client.headers["x-stack-user-token"] = token(A, exp=ends)
        assert (await client.get("/api/categories")).status_code == 200
        renewed = token(A, exp=ends + 60)
        client.headers["x-stack-user-token"] = renewed
        clock.now = ends - 0.1
        assert (await client.get("/api/categories")).status_code == 200
        assert clerk.asked["sess_a"] == 1
        clerk.status["sess_a"] = "revoked"
        clock.now = ends  # well within the ten seconds
        assert (await client.get("/api/categories")).status_code == 401
        assert clerk.asked["sess_a"] == 2


async def test_only_one_audience_will_do(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLERK_AUDIENCE", "convex")  # and the token agrees with it
    async with acting_as(A) as client:
        for audience in ("convex", "stack-finder"):
            client.headers["x-stack-user-token"] = token(A, aud=audience)
            assert (await client.get("/api/categories")).status_code == 401
    assert auth.settings() is None


# --- Before a paid request ----------------------------------------------------


@pytest.fixture
async def outside(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[tuple[Reader, Reader]]:
    """The page reader and the paid backup."""
    both = Reader(), Reader()
    servers = [await asyncio.start_server(r.handle, "127.0.0.1", 0) for r in both]
    urls = [f"http://127.0.0.1:{s.sockets[0].getsockname()[1]}" for s in servers]
    monkeypatch.setenv("FIRECRAWL_LOCAL_URL", urls[0])
    monkeypatch.setattr(pages, "BACKUP_URL", f"{urls[1]}/v2/scrape")
    monkeypatch.setenv("FIRECRAWL_API_KEY", "fc-made-up")
    yield both
    for server in servers:
        server.close()


@pytest.mark.parametrize("how", ["nothing", "revoked", "removed"])
@pytest.mark.parametrize("wait", ["reader", "turn", "price reader"])
async def test_nothing_more_is_bought_after_a_long_wait(
    wait: str,
    how: str,
    db: Conn,
    db_url: str,
    world: World,
    ai: Claude,
    outside: tuple[Reader, Reader],
    clerk: Clerk,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Access ends while the free reader is slow to fail, or while another call holds the budget."""
    local, backup = outside
    url = "https://alpha.example.com/docs"
    good, bad = scraped("It runs Postgres."), (500, {"success": False, "error": "no"})
    local.replies = {url: good if wait == "turn" else bad}
    backup.replies = {url: good}
    ai.replies = [message({"answers": [], "not_stated": ["q0"]})]
    local.pause = 0.4
    if wait == "price reader":  # the same reader, for the price job inside a run
        world.products[0].plans[0].prices_checked_at = two_days_ago()

        async def refresh(conn: Conn, product_ids: list[str] | None = None) -> None:
            await pages.read_pages(conn, [pages.PageRequest(url=url)], max_age_hours=0)

        monkeypatch.setattr(prices, "refresh", refresh)
    else:
        monkeypatch.setattr(reader, "read_pages", pages.read_pages)
        monkeypatch.setattr(ai_folder, "find_facts", facts.find_facts)
    started = await start(db, request(product_ids=["alpha"]), db_url=db_url)

    async with await psycopg.AsyncConnection.connect(db_url) as other:
        if wait == "turn":  # someone else is spending in this scope
            await other.execute("update spend_limits set limit_usd = limit_usd")
        await until(lambda: local.asked)
        if wait == "turn":
            await until_blocked(db)
        if how == "revoked":
            clerk.status["sess_a"] = "revoked"
        elif how == "removed":
            await remove_a(db)
        clock.now += 10
    run = await finished(db, started.id)

    paid = "select purpose, actual_usd is null from ai_calls where purpose like 'facts%'"
    calls = await (await db.execute(paid)).fetchall()
    if how == "nothing":  # or the rest would prove nothing
        assert run.status == "done", run.error
        assert len(backup.asked) == (0 if wait == "turn" else 1)
        assert len(ai.asked) == (0 if wait == "price reader" else 1)
    else:
        assert run.status == "failed" and run.error and "sign-in" in run.error
        assert not backup.asked and not ai.asked
        assert world.explained == world.stories_read == 0
        assert calls == ([("facts:alpha", False)] if wait == "price reader" else [])


async def until_blocked(db: Conn) -> None:
    async with asyncio.timeout(10):
        while True:
            waiting = await db.execute(
                "select from pg_stat_activity where wait_event_type = 'Lock' "
                "and datname = current_database()"
            )
            await db.commit()
            if waiting.rowcount:
                return
            await asyncio.sleep(0.02)


# --- What a run writes down when it goes wrong --------------------------------


async def test_the_log_never_says_what_an_error_said(
    db: Conn,
    db_url: str,
    world: World,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caplog.set_level(logging.DEBUG)
    ran: list[Run] = []
    world.facts_error = nested(ai_folder.AIError)
    ran.append(await finished(db, (await start(db, request(), db_url=db_url)).id))
    world.facts_error = None

    for listed in world.products:
        listed.plans[0].prices_checked_at = two_days_ago()
    world.explain_error = nested(ai_folder.AIError)
    world.refresh_error = nested(httpx.ConnectError)
    world.stories_error = nested(RuntimeError)
    ran.append(await finished(db, (await start(db, request(), db_url=db_url)).id))
    assert [run.status for run in ran] == ["done", "done"]

    monkeypatch.setattr(runs, "products_of", _breaks)
    ran.append(await finished(db, (await start(db, request(), db_url=db_url)).id))
    assert ran[2].status == "failed"

    monkeypatch.setattr(runs, "_finish", _breaks)
    await start(db, request(), db_url=db_url)
    await until(lambda: "could not be ended" in caplog.text)

    for said in (
        "no AI for alpha: AIError from ValueError",
        "could not read prices again: ConnectError from ValueError",
        "no explanation: AIError from ValueError",
        "skipping stories: RuntimeError from ValueError",
        "failed: OSError from ValueError",
    ):
        assert said in caplog.text
    for text in (caplog.text, *(r.model_dump_json() for r in ran)):
        assert "canary" not in text
    assert ".py" not in "\n".join(caplog.messages)  # no line of code, and no path


def _breaks(*_: Any) -> Any:
    raise nested(OSError)  # canary, for a log that shows the line
