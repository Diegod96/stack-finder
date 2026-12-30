"""The last step before money is spent, or something private is saved or sent. The real code that
asks Claude and the paid reader runs here, up to stand-ins that listen on this machine."""

import asyncio
import gc
import logging
import os
import time
from collections import Counter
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
from stack_finder import app as app_module
from stack_finder import auth, prices, projects, reader, workflow
from stack_finder import db as db_module
from stack_finder.ai import claude, facts
from stack_finder.auth import Principal
from stack_finder.db import Conn
from stack_finder.permission import NotAllowed, only_while
from stack_finder.reader import pages
from stack_finder.shapes import Project, ProjectSource, Run, Source
from stack_finder.workflow import runs, steps

from .ai.conftest import Claude, ai, message
from .conftest import save_project, save_run, start
from .people import A_ID, B_ID, A, B, Clerk, acting_as, token
from .prices.conftest import nested
from .reader.test_pages import Reader, scraped
from .reader.test_pages import reader as local
from .test_access import DESCRIPTION, SIZE, Clock, clock, until, written
from .workflow.conftest import (
    COST,
    World,
    body,
    finished,
    product,
    request,
    two_days_ago,
    world,
)

__all__ = ["ai", "clock", "local", "world"]  # fixtures


@pytest.fixture(autouse=True)
def database(db_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", db_url)


# There is nothing to go on with, but one is not decided. That is no reason to start the API again,
# nor to forget about it.
WAITING = {"detail": "A run may be about to start. Ask again."}


async def remove_a(db: Conn) -> None:
    await db.execute("update members set disabled_at = now() where id = %s", [A_ID])
    await db.commit()


async def saved(db: Conn) -> list[int]:
    counts = "select (select count(*) from runs), (select count(*) from spend_limits)"
    row = await (await db.execute(counts)).fetchone()
    await db.commit()
    assert row
    return [*row]


# The ways in which access ends, and what the answer is then.
HOW = {
    "revoked": 401,
    "outage": 503,
    "revoked, asked by another tab": 401,
    "outage, seen by another tab": 503,
    "removed, and another tab gets a new yes": 403,
    "removed, and another tab gets a new yes at the same time": 403,
}


async def sign_in_ends(how: str, clerk: Clerk, clock: Clock, db: Conn) -> None:
    """Within the ten seconds only another tab's question can tell."""
    if how.startswith("removed"):
        await remove_a(db)
        clock.now += 0 if how.endswith("same time") else 10.5
        asked = clerk.asked["sess_a"]
        async with acting_as(A) as tab:
            assert (await tab.get("/api/session")).status_code == 403
        assert clerk.asked["sess_a"] == asked + 1 and auth.last_yes(A)
        return
    if how.startswith("revoked"):
        clerk.status["sess_a"] = "revoked"
    else:
        clerk.broken = httpx.Response(500)
    if how.endswith("tab"):
        with pytest.raises(HTTPException):
            await auth.check_session(A, fresh=True)
    else:
        clock.now += 10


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
            clock.now += 120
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
    begin = AsyncMock()
    monkeypatch.setattr(workflow, "start_run", begin)
    async with acting_as(A) as client:
        run = (await client.post("/api/runs", json=body(request()))).json()
    assert begin.await_args and await saved(db) == [1, 1]
    id, _, who = begin.await_args.args
    assert id == run["id"] and who.session == "sess_a"
    assert (await db.execute("select from runs where session_id is null")).rowcount == 1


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
            clock.now += 120
        elif how == "removed":
            await remove_a(db)
        elif how == "lost connection":
            raise psycopg.OperationalError("canary")
        elif how != "nothing":
            await sign_in_ends(how, clerk, clock, db)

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
        # Any run in this answer lets our Worker start the API again, so this one never is.
        assert (await cloud.get("/api/unfinished-runs")).json() == WAITING
        assert not [t for t in asyncio.all_tasks() if t.get_name().startswith("run ")]
        assert (await db.execute("select from runs where status = 'running'")).rowcount == 1
        await db.execute("update runs set created_at = created_at - interval '1 min'")
        await db.commit()
        assert (await cloud.get("/api/unfinished-runs")).json() == []
        run = await finished(db, found[0])
        assert (await cloud.get("/api/unfinished-runs")).json() == []
    assert run.status == "failed" and run.cost_usd == 0 and run.report is None
    assert world.untouched() and clerk.asked == asked


class Held:
    """Stops at one look at the members, until it is let go."""

    def __init__(self, patch: pytest.MonkeyPatch, place: Any, name: str, at: int = 1) -> None:
        self.here, self.go_on = asyncio.Event(), asyncio.Event()
        real, looks = getattr(place, name), 0

        async def slow(*args: Any) -> Any:
            nonlocal looks
            found = await real(*args)
            looks += 1
            if looks == at:
                self.here.set()
                await self.go_on.wait()
            return found

        patch.setattr(place, name, slow)


async def test_a_start_that_took_too_long_is_refused(
    db: Conn, world: World, clerk: Clerk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Our Worker's question comes first: the run was saved, but has no session yet."""
    await save_project(db, request().project)
    held = Held(monkeypatch, auth, "owner", at=3)  # after it was saved
    async with acting_as(A) as client, acting_as(None) as cloud:
        starting = await started_by(client, held)
        assert (await cloud.get("/api/unfinished-runs")).json() == WAITING
        id = await still_running(db)  # it is not ended at once
        await age(db)
        # Whoever asks while another one ends it meets a locked row, and is told to ask again.
        assert all(said in ([], WAITING) for said in await ask_five_times(cloud))
        assert (await cloud.get("/api/unfinished-runs")).json() == []
        held.go_on.set()
        answer = await starting
        assert answer.status_code == 503 and id not in answer.text
        assert (await cloud.get("/api/unfinished-runs")).json() == []
    run = await finished(db, id)
    assert run.status == "failed" and run.cost_usd == 0 and world.untouched()
    assert (await db.execute("select from runs where session_id is not null")).rowcount == 0


@pytest.mark.parametrize("how", ["nothing", "lost connection", *HOW])
async def test_a_start_that_is_being_checked_is_not_ended(
    how: str,
    db: Conn,
    world: World,
    clerk: Clerk,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The start comes first: its session is written, and it waits for its last check."""
    await save_project(db, request().project)
    held = Held(monkeypatch, auth, "owner", at=3)
    last = Held(monkeypatch, runs, "_check_starter")
    async with acting_as(A) as client, acting_as(None) as cloud:
        starting = await started_by(client, held)
        await age(db)
        held.go_on.set()
        await last.here.wait()
        assert await ask_five_times(cloud) == [WAITING] * 5  # it is not accepted yet
        id = await still_running(db)
        assert not [t for t in asyncio.all_tasks() if t.get_name().startswith("run ")]
        if how == "lost connection":
            await db.execute(
                "select pg_terminate_backend(pid) from pg_stat_activity "
                "where state = 'idle in transaction' and pid <> pg_backend_pid() "
                "and datname = current_database()"
            )
            await db.commit()
            clock.now += 10  # so it must look again
        elif how != "nothing":
            await sign_in_ends(how, clerk, clock, db)
        last.go_on.set()
        answer = await starting
        if how == "nothing":
            assert answer.status_code == 202 and answer.json()["id"] == id
            assert (await finished(db, id)).status == "done" and world.explained == 1
            assert world.asked == {"alpha": 1, "beta": 1, "gamma": 1}
            assert (await cloud.get("/api/unfinished-runs")).json() == []
            return
        assert answer.status_code == (HOW | {"lost connection": 500})[how]
        assert id not in answer.text
        # Then all is well again, and it still ends without any work.
        clerk.broken, clerk.status["sess_a"] = None, "active"
        await db.execute("update members set disabled_at = null")
        await db.commit()
        assert (await cloud.get("/api/unfinished-runs")).json() == []
    run = await finished(db, id)
    assert run.status == "failed" and run.cost_usd == 0 and world.untouched()


@pytest.mark.parametrize("ends", ["saved", "failed", "nobody waits for it, but saved"])
async def test_a_start_is_no_reason_to_wake_the_api_until_it_is_saved(
    ends: str, db: Conn, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Our Worker asks while the session is being saved. 503 changes nothing of what it knew."""
    await save_project(db, request().project)
    real, here, go_on = AsyncConnection.commit, asyncio.Event(), asyncio.Event()

    async def commit(conn: Any) -> None:
        task = asyncio.current_task()
        if task and task.get_name().startswith("run ") and not here.is_set():
            here.set()
            await go_on.wait()
            if ends == "failed":
                raise psycopg.OperationalError("canary")
        await real(conn)

    monkeypatch.setattr(AsyncConnection, "commit", commit)
    async with acting_as(A) as client, acting_as(None) as cloud:
        starting = asyncio.create_task(client.post("/api/runs", json=body(request())))
        async with asyncio.timeout(20):
            await here.wait()
        id = await still_running(db)
        asking = (cloud.get("/api/unfinished-runs") for _ in range(5))
        for answer in await asyncio.gather(*asking):
            assert answer.status_code == 503  # and for this reason, not as Postgres is slow
            assert answer.json() == {"detail": "A run may be about to start. Ask again."}
        assert not starting.done() and world.untouched()
        if ends.startswith("nobody"):
            starting.cancel()
            await asyncio.gather(starting, return_exceptions=True)
        world.slow_pages = {"alpha": asyncio.Event()}
        go_on.set()
        if ends == "failed":
            answer = await starting
            assert answer.status_code == 503 and id not in answer.text
            assert (await cloud.get("/api/unfinished-runs")).json() == []
            assert (await finished(db, id)).status == "failed" and world.untouched()
            return
        if ends == "saved":
            answer = await starting
            assert answer.status_code == 202 and answer.json()["id"] == id
            # What the 202 says is already in Postgres.
            accepted = "select from runs where session_id = 'sess_a' and accepted_at is not null"
            assert (await db.execute(accepted)).rowcount == 1
            await db.commit()
        await until(lambda: world.pages_read)
        assert await ask_five_times(cloud) == [[id]] * 5
        world.slow_pages["alpha"].set()
        assert (await finished(db, id)).status == "done"
        assert world.asked == {"alpha": 1, "beta": 1, "gamma": 1}
        assert (await cloud.get("/api/unfinished-runs")).json() == []


async def test_a_start_that_is_being_saved_does_not_hide_an_accepted_run(
    db: Conn, db_url: str, world: World
) -> None:
    world.hang_on = {"alpha"}
    known = await start(db, request(), db_url=db_url)
    await hold_first_commits(db)
    async with acting_as(A) as client, acting_as(None) as cloud:
        starting = asyncio.create_task(client.post("/api/runs", json=body(request())))
        await until_blocked(db)
        assert await ask_five_times(cloud) == [[known.id]] * 5
        await let_them_commit(db)
        assert (await starting).status_code == 202
        assert await ask_five_times(cloud) == [[known.id, (await starting).json()["id"]]] * 5


@pytest.mark.parametrize("fails", ["saving its session", "all that it saves"])
async def test_an_accepted_run_whose_session_cannot_be_saved_never_works(
    fails: str, db: Conn, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """And the person is told so. 202 would let our Worker start the API again for it."""
    await save_project(db, request().project)
    real, failed, free = AsyncConnection.commit, 0, set[int]()

    async def commit(conn: Any) -> None:
        nonlocal failed
        task = asyncio.current_task()
        mine = task and task.get_name().startswith("run ")
        if mine:
            free.add(auth._turns._value)  # pyright: ignore[reportPrivateUsage]
        if mine and (not failed or fails == "all that it saves"):
            failed += 1
            if failed > 1:
                await conn.close()  # it was lost. The first is still good, so the run must close it
            raise psycopg.OperationalError("canary")
        await real(conn)

    monkeypatch.setattr(AsyncConnection, "commit", commit)
    async with acting_as(A) as client, acting_as(None) as cloud:
        answer = await client.post("/api/runs", json=body(request()))
        assert answer.status_code == 503
        await until(lambda: not [t for t in asyncio.all_tasks() if t.get_name()[:4] == "run "])
        [(id,)] = await (await db.execute("select id from runs")).fetchall()
        assert id not in answer.text
        assert free == {auth.CALLS_AT_ONCE - 1}  # what says that it failed is in the same turn
        monkeypatch.setattr(AsyncConnection, "commit", real)
        # Nothing holds the row, and nothing is a reason to start the API again.
        await db.execute("select from runs for update nowait")
        await db.commit()
        said = (await cloud.get("/api/unfinished-runs")).json()
        assert said == (WAITING if fails == "all that it saves" else [])
        if fails == "all that it saves":
            assert failed == 2 and await still_running(db) == id
            await age(db)
            assert (await cloud.get("/api/unfinished-runs")).json() == []
    # Not `finished`, as there is nothing left to wait for.
    run = await workflow.get_run(db, id, A_ID)
    assert run and run.status == "failed" and run.error and "canary" not in run.error
    assert run.report is None and run.cost_usd == 0 and world.untouched()
    assert (await db.execute("select from runs where session_id is null")).rowcount == 1
    assert (await db.execute("select from ai_calls")).rowcount == 0


async def test_a_run_that_is_cancelled_before_it_begins_lets_go_of_its_row(
    db: Conn, db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Then its own code never runs, and cannot close the connection that it was given."""
    await save_project(db, request().project)
    run = await save_run(db, request())
    await db.commit()
    real, opened = AsyncConnection.connect, list[Conn]()  # which also keeps them from Python

    async def connect(*args: Any, **more: Any) -> Conn:
        opened.append(await real(*args, **more))
        return opened[-1]

    make = asyncio.create_task

    def create_task(work: Any, *, name: str | None = None, **more: Any) -> Any:
        task = make(work, name=name, **more)
        if name == f"run {run.id}":
            task.cancel()
        return task

    monkeypatch.setattr(AsyncConnection, "connect", connect)
    monkeypatch.setattr(asyncio, "create_task", create_task)
    with pytest.raises(HTTPException, match="503"):
        await workflow.start_run(run.id, db_url, A)
    monkeypatch.setattr(asyncio, "create_task", make)
    monkeypatch.setattr(AsyncConnection, "connect", real)
    assert len(opened) == 1 and opened[0].closed

    await age(db)  # waits for the row, so it hangs if that is still locked
    assert await workflow.resume_unfinished_runs(db_url) == []
    ended = await finished(db, run.id)
    assert ended.status == "failed" and ended.cost_usd == 0 and world.untouched()
    assert (await db.execute("select from runs where session_id is null")).rowcount == 1


async def hold_first_commits(db: Conn) -> None:
    """In Postgres itself. Saving the session of a run waits until `let_them_commit`."""
    await db.execute(
        "create function hold() returns trigger language plpgsql as "
        "$$ begin perform pg_advisory_xact_lock_shared(42); return null; end $$"
    )
    await db.execute(
        "create constraint trigger hold after update of session_id on runs "
        "deferrable initially deferred for each row execute function hold()"
    )
    await db.execute("select pg_advisory_lock(42)")
    await db.commit()


async def let_them_commit(db: Conn) -> None:
    await db.execute("select pg_advisory_unlock(42)")
    await db.commit()


async def connections(db: Conn) -> int:
    """That Postgres has open for the test's database, without this one."""
    others = await db.execute(
        "select from pg_stat_activity "
        "where datname = current_database() and pid <> pg_backend_pid()"
    )
    await db.commit()
    return others.rowcount


async def until_all_is_given_back(db: Conn) -> None:
    async with asyncio.timeout(5):
        while True:
            free = auth._turns._value  # pyright: ignore[reportPrivateUsage]
            if free == auth.CALLS_AT_ONCE and not await connections(db):
                return
            await asyncio.sleep(0.02)


def at_work() -> list[asyncio.Task[Any]]:
    return [task for task in asyncio.all_tasks() if task.get_name().startswith("run ")]


@pytest.fixture
def hurried(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real deadlines, only sooner."""
    monkeypatch.setattr(auth, "A_TURN_LASTS_S", 0.5)
    monkeypatch.setattr(runs, "A_TURN_LASTS_S", 0.5)
    monkeypatch.setattr(runs, "SHORT_S", 0.5)
    monkeypatch.setattr(steps, "SHORT_S", 0.5)


# In each of these the blocker holds until the end, and never lets go so that the others can go on.


@pytest.mark.usefixtures("hurried")
async def test_calls_that_are_stuck_make_place_for_others(
    db: Conn, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    await db.execute("select pg_advisory_lock(42)")
    await db.commit()
    real, stuck = auth.owner, 0

    async def owner(conn: Conn, who: Principal) -> Any:
        nonlocal stuck
        if stuck < auth.CALLS_AT_ONCE:
            stuck += 1
            await conn.execute("select pg_advisory_lock_shared(42)")
        return await real(conn, who)

    monkeypatch.setattr(auth, "owner", owner)
    async with acting_as(A) as client:
        urls = ["/api/products", "/api/categories"] * (auth.CALLS_AT_ONCE // 2)
        asked = [asyncio.create_task(client.get(url)) for url in urls]
        await until(lambda: stuck == auth.CALLS_AT_ONCE)
        began = time.monotonic()
        assert [(await client.get(url)).status_code for url in urls[:2]] == [200, 200]
        assert time.monotonic() - began < 2
        assert {a.status_code for a in await asyncio.gather(*asked)} == {503}
        await until_all_is_given_back(db)


@pytest.mark.usefixtures("hurried")
async def test_starts_that_are_stuck_in_their_commit_make_place_for_others(
    db: Conn, world: World
) -> None:
    await save_project(db, request().project)
    await hold_first_commits(db)
    async with acting_as(A) as client, acting_as(None) as cloud:
        sent = body(request())
        starts = [
            asyncio.create_task(client.post("/api/runs", json=sent))
            for _ in range(auth.CALLS_AT_ONCE)
        ]
        await until(lambda: len(at_work()) == auth.CALLS_AT_ONCE)
        began = time.monotonic()
        assert (await client.get("/api/categories")).status_code == 200
        assert time.monotonic() - began < 2
        assert {answer.status_code for answer in await asyncio.gather(*starts)} == {503}
        ids = await (await db.execute("select id from runs")).fetchall()
        await db.commit()
        assert len(ids) == auth.CALLS_AT_ONCE
        for (id,) in ids:
            assert (await finished(db, id)).status == "failed"
        await until_all_is_given_back(db)
        await age(db)
        assert (await cloud.get("/api/unfinished-runs")).json() == []
    assert world.untouched()


@pytest.mark.usefixtures("hurried")
@pytest.mark.parametrize("where", ["its row", "connecting"])
async def test_a_start_that_is_stuck_before_its_commit_is_refused(
    where: str, db: Conn, db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    await save_project(db, request().project)
    run = await save_run(db, request())
    await db.commit()
    calls = list[asyncio.StreamWriter]()
    silent = await asyncio.start_server(lambda _, writer: calls.append(writer), "127.0.0.1", 0)
    port = silent.sockets[0].getsockname()[1]
    url = db_url if where == "its row" else f"postgresql://nobody@127.0.0.1:{port}/none"
    if where == "its row":
        await db.execute("select from runs for update")
    began = time.monotonic()
    with pytest.raises(HTTPException, match="503"):
        await workflow.start_run(run.id, url, A)
    async with acting_as(A) as client:
        if where == "connecting":
            monkeypatch.setenv("DATABASE_URL", url)
            assert (await client.get("/api/categories")).status_code == 503
            monkeypatch.setenv("DATABASE_URL", db_url)
        assert (await client.get("/api/categories")).status_code == 200
    assert time.monotonic() - began < 3
    if where == "its row":
        assert (await db.execute("select from runs where session_id is null")).rowcount == 1
        await db.commit()
    else:
        assert calls
    for writer in calls:
        writer.close()
    silent.close()
    await until_all_is_given_back(db)
    assert not at_work() and world.untouched()


@pytest.mark.usefixtures("hurried")
@pytest.mark.parametrize("then", ["too late", "cut off"])
async def test_a_start_that_was_saved_without_anyone_knowing_never_works(
    then: str, db: Conn, db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Postgres has its session, but the answer got lost, and that it failed cannot be saved."""
    await save_project(db, request().project)
    real, committed = AsyncConnection.commit, asyncio.Event()

    async def commit(conn: Any) -> None:
        await real(conn)
        if (task := asyncio.current_task()) and task.get_name().startswith("run "):
            committed.set()
            await asyncio.Event().wait()

    monkeypatch.setattr(AsyncConnection, "commit", commit)
    async with acting_as(A) as client:
        starting = asyncio.create_task(client.post("/api/runs", json=body(request())))
        await committed.wait()
        [(id,)] = await (await db.execute("select id from runs for update")).fetchall()
        if then == "cut off":
            await workflow.stop_background_runs()
        assert (await starting).status_code == 503
    await until(lambda: not at_work())
    uncertain = "select from runs where status = 'running' and session_id = 'sess_a'"
    assert (await db.execute(uncertain)).rowcount == 1
    await db.commit()
    await until_all_is_given_back(db)
    monkeypatch.setattr(AsyncConnection, "commit", real)

    with pytest.raises(HTTPException, match="503"):  # not yet clear
        await workflow.resume_unfinished_runs(db_url)
    assert not at_work()
    await age(db)
    assert await workflow.resume_unfinished_runs(db_url) == [] and not at_work()
    assert (await finished(db, id)).status == "failed" and world.untouched()


@pytest.mark.parametrize("then", ["saved by the next look", "never saved"])
async def test_a_start_whose_acceptance_is_not_saved_goes_on_here_and_nowhere_else(
    then: str, db: Conn, db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    await save_project(db, request().project)
    world.slow_pages = {"alpha": asyncio.Event()}
    real = AsyncConnection.execute

    async def execute(conn: Any, query: Any, *args: Any, **more: Any) -> Any:
        if "accepted_at = now()" in str(query):
            raise psycopg.OperationalError("canary")
        return await real(conn, query, *args, **more)

    monkeypatch.setattr(AsyncConnection, "execute", execute)
    async with acting_as(A) as client, acting_as(None) as cloud:
        answers = [await client.post("/api/runs", json=body(request())) for _ in range(2)]
        assert [a.status_code for a in answers] == [200, 200]  # only 202 may wake the API
        assert all(Run.model_validate(a.json()).status == "running" for a in answers)
        first, second = [a.json()["id"] for a in answers]
        await until(lambda: world.pages_read == 2)
        await age(db)
        assert (await cloud.get("/api/unfinished-runs")).status_code == 500
        assert len(at_work()) == 2  # and they go on
        monkeypatch.setattr(AsyncConnection, "execute", real)
        if then == "never saved":
            await workflow.stop_background_runs()
            assert (await cloud.get("/api/unfinished-runs")).json() == []
            assert (await finished(db, second)).status == "failed" and not world.asked
            return
        assert (await cloud.get("/api/unfinished-runs")).json() == [first, second]
        assert (await db.execute("select from runs where accepted_at is null")).rowcount == 0
        await db.commit()
        await workflow.stop_background_runs()
        assert (await cloud.get("/api/unfinished-runs")).json() == [first, second]
        world.slow_pages["alpha"].set()
        for id in (first, second):
            assert (await finished(db, id)).status == "done"
    assert world.explained == 2


@pytest.mark.parametrize("during", ["its session", "its acceptance", "a failed acceptance"])
@pytest.mark.parametrize(
    ("how", "status"),
    [
        ("nothing", 202),
        ("token", 401),
        ("removed", 403),
        ("revoked", 401),
        ("outage", 503),
        ("revoked, asked by another tab", 401),
    ],
)
async def test_who_loses_access_while_a_start_is_being_saved_gets_nothing(
    how: str,
    status: int,
    during: str,
    db: Conn,
    world: World,
    clerk: Clerk,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Also not a run that goes on after they were told to start again."""
    await save_project(db, request().project)
    real, here, go_on, saves = AsyncConnection.commit, asyncio.Event(), asyncio.Event(), 0

    async def commit(conn: Any) -> None:
        nonlocal saves
        await real(conn)
        task = asyncio.current_task()
        if task and task.get_name().startswith("run ") and not here.is_set():
            saves += 1
            if saves == (1 if during == "its session" else 2):
                here.set()
                await go_on.wait()
                if during == "a failed acceptance":
                    raise psycopg.OperationalError("canary")

    monkeypatch.setattr(AsyncConnection, "commit", commit)
    async with acting_as(A) as client, acting_as(None) as cloud:
        starting = asyncio.create_task(client.post("/api/runs", json=body(request())))
        await asyncio.wait_for(here.wait(), 20)
        assert (await cloud.get("/api/unfinished-runs")).status_code == 503
        if how == "token":
            clock.now += 120
        elif how != "nothing":
            await sign_in_ends(how, clerk, clock, db)
        go_on.set()
        answer = await starting
        [(id,)] = await (await db.execute("select id from runs")).fetchall()
        await db.commit()
        if how == "nothing":
            assert answer.status_code == (200 if during == "a failed acceptance" else 202)
            assert (await finished(db, id)).status == "done" and world.explained == 1
            return
        assert answer.status_code == status and id not in answer.text
        # It was over before they heard that. Then all is well again.
        assert (await db.execute("select from runs where status = 'failed'")).rowcount == 1
        clerk.broken, clerk.status["sess_a"] = None, "active"
        await db.execute("update members set disabled_at = null")
        await db.commit()
        await until(lambda: not at_work())
        assert (await cloud.get("/api/unfinished-runs")).json() == []
    assert world.untouched() and (await db.execute("select from ai_calls")).rowcount == 0


@pytest.mark.usefixtures("hurried")
async def test_a_refused_start_that_cannot_be_ended_never_works_here(
    db: Conn, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runs, "ASK_AGAIN_S", 0.05)
    await save_project(db, request().project)
    await hold_refusals(db)
    real = runs._accept  # pyright: ignore[reportPrivateUsage]

    async def accept(run_id: str, conn: Conn) -> bool:
        saved = await real(run_id, conn)
        await remove_a(db)
        return saved

    monkeypatch.setattr(runs, "_accept", accept)
    async with acting_as(A) as client, acting_as(None) as cloud:
        assert (await client.post("/api/runs", json=body(request()))).status_code == 403
        await db.execute("update members set disabled_at = null")
        await db.commit()
        for _ in range(3):  # it is saved as accepted, and still no reason to wake the API
            assert (await cloud.get("/api/unfinished-runs")).status_code == 503
            await asyncio.sleep(0.2)
        accepted = "select id from runs where accepted_at is not null and status = 'running'"
        [(id,)] = await (await db.execute(accepted)).fetchall()
        assert (await client.get("/api/categories")).status_code == 200
        await let_them_commit(db)
        assert (await finished(db, id)).status == "failed"
        await until(lambda: not at_work())
        assert (await cloud.get("/api/unfinished-runs")).json() == []
    assert world.untouched()


async def hold_refusals(db: Conn) -> None:
    """In Postgres itself. Saving that a run failed waits until `let_them_commit`."""
    await db.execute(
        "create function hold() returns trigger language plpgsql as "
        "$$ begin perform pg_advisory_xact_lock_shared(42); return null; end $$"
    )
    for name, when in (
        ("runs", "new.status = 'failed'"),
        ("run_events", "new.event ->> 'message' like '%sign-in%'"),
    ):
        await db.execute(
            f"create constraint trigger hold after insert or update on {name} "
            f"deferrable initially deferred for each row when ({when}) "
            "execute function hold()".encode()
        )
    await db.execute("select pg_advisory_lock(42)")
    await db.commit()


@pytest.mark.usefixtures("hurried")
@pytest.mark.parametrize("when", ["after its turn", "in a step"])
async def test_a_no_that_cannot_be_saved_leaves_the_turns_to_others_and_is_not_forgotten(
    when: str,
    db: Conn,
    db_url: str,
    world: World,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(runs, "ASK_AGAIN_S", 0.05)
    turns = runs._turns  # pyright: ignore[reportPrivateUsage]
    world.slow_pages = {"alpha": asyncio.Event()}
    if when == "after its turn":
        for _ in range(runs.RUNS_AT_ONCE):
            await turns.acquire()
    ids = [
        (await start(db, request(product_ids=["alpha"]), db_url=db_url)).id
        for _ in range(runs.RUNS_AT_ONCE)
    ]
    theirs = request(product_ids=["beta"])
    theirs.project.id = "p2"
    await save_project(db, theirs.project, B_ID)
    other = await save_run(db, theirs, B_ID)
    await db.commit()
    if when == "in a step":
        await until(lambda: world.pages_read == runs.RUNS_AT_ONCE)
        assert turns.locked()
    # Of some it was not saved that they were accepted, and the next look would do so.
    await db.execute("update runs set accepted_at = null where id = any(%s)", [ids[:3]])
    runs._to_accept.update(ids[:3])  # pyright: ignore[reportPrivateUsage]
    await hold_refusals(db)
    await remove_a(db)
    clock.now += 10
    began = time.monotonic()
    if when == "after its turn":
        for _ in range(runs.RUNS_AT_ONCE):
            turns.release()
    else:
        world.slow_pages["alpha"].set()
    assert await workflow.start_run(other.id, db_url, B)
    async with asyncio.timeout(20):
        query = "select from runs where id = %s and status = 'done'"
        while True:
            done = (await db.execute(query, [other.id])).rowcount
            await db.commit()
            if done:
                break
            await asyncio.sleep(0.02)
    assert time.monotonic() - began < 4  # not after an hour
    await until(lambda: turns._value >= runs.RUNS_AT_ONCE - 1)
    # They are let in again while none of it is saved.
    await db.execute("update members set disabled_at = null")
    await db.commit()
    world.slow_pages["alpha"].set()
    clock.now += 10
    for _ in range(3):
        with pytest.raises(HTTPException, match="503"):  # they are no reason to wake the API
            await workflow.resume_unfinished_runs(db_url)
        assert len(at_work()) == len(ids)  # the same tasks, which only try to save it
        assert turns._value >= runs.RUNS_AT_ONCE - 1
        await asyncio.sleep(0.2)
    # Or they could go on after a restart.
    assert (await db.execute("select from runs where accepted_at is null")).rowcount == 3
    await let_them_commit(db)
    for id in ids:
        run = await finished(db, id)
        assert run.status == "failed" and run.error and "sign-in" in run.error
    await until(lambda: not at_work())
    assert await workflow.resume_unfinished_runs(db_url) == []
    assert not world.asked["alpha"] or when == "in a step"
    assert (await db.execute("select from ai_calls where scope = any(%s)", [ids])).rowcount == 0


async def test_postgres_that_never_answers_a_new_connection_is_503(
    db: Conn, db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Here psycopg gives up first, as it does with the real deadlines."""
    monkeypatch.setattr(db_module, "SHORT_S", 2)  # the least that psycopg takes
    assert auth.A_TURN_LASTS_S > runs.SHORT_S > 2
    await save_project(db, request().project)
    run = await save_run(db, request())
    await db.commit()
    calls = list[asyncio.StreamWriter]()
    silent = await asyncio.start_server(lambda _, writer: calls.append(writer), "127.0.0.1", 0)
    url = f"postgresql://nobody@127.0.0.1:{silent.sockets[0].getsockname()[1]}/none"
    monkeypatch.setenv("DATABASE_URL", url)
    began = time.monotonic()
    async with acting_as(A) as client, acting_as(None) as cloud:
        start_, *answers = await asyncio.gather(
            workflow.start_run(run.id, url, A),
            client.get("/api/categories"),
            client.get("/api/products"),
            client.post("/api/runs", json=body(request())),
            cloud.get("/api/unfinished-runs"),
            return_exceptions=True,
        )
    assert 1.9 < time.monotonic() - began < 4 and len(calls) == 5
    assert isinstance(start_, HTTPException) and start_.status_code == 503
    assert [a.status_code for a in answers if isinstance(a, httpx.Response)] == [503] * 4
    for writer in calls:
        writer.close()
    silent.close()
    monkeypatch.setenv("DATABASE_URL", db_url)
    await until_all_is_given_back(db)
    assert not at_work() and world.untouched()


async def test_a_run_that_python_cannot_begin_holds_nothing(
    db: Conn, db_url: str, world: World, monkeypatch: pytest.MonkeyPatch, recwarn: Any
) -> None:
    await save_project(db, request().project)
    real = asyncio.create_task

    def create_task(work: Any, *, name: str | None = None, **more: Any) -> Any:
        if name and name.startswith("run "):
            raise RuntimeError("canary")
        return real(work, name=name, **more)

    monkeypatch.setattr(asyncio, "create_task", create_task)
    async with acting_as(A) as client, acting_as(None) as cloud:
        assert (await client.post("/api/runs", json=body(request()))).status_code == 500
        await until_all_is_given_back(db)
        await db.execute("select from runs for update nowait")  # and nothing holds the row
        await db.execute("update runs set session_id = 'sess_a', accepted_at = now()")
        await db.commit()
        assert (await cloud.get("/api/unfinished-runs")).status_code == 500
        await until_all_is_given_back(db)
        gc.collect()
        assert not [w for w in recwarn if "never awaited" in str(w.message)]
        assert not at_work() and world.untouched()
        monkeypatch.setattr(asyncio, "create_task", real)
        [id] = (await cloud.get("/api/unfinished-runs")).json()
        assert (await finished(db, id)).status == "done"


@pytest.mark.parametrize("when", ["waiting", "just let in", "connecting", "checking", "saving"])
async def test_a_start_that_is_cut_off_gives_up_its_connection_and_its_turn(
    when: str,
    db: Conn,
    db_url: str,
    world: World,
    clerk: Clerk,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await save_project(db, request().project)
    run = await save_run(db, request())
    await db.commit()
    turns, most = auth._turns, auth.CALLS_AT_ONCE  # pyright: ignore[reportPrivateUsage]
    real, opened, here = AsyncConnection.connect, list[Conn](), asyncio.Event()

    async def connect(*args: Any, **more: Any) -> Conn:
        here.set()
        if when == "connecting":
            await asyncio.Event().wait()
        opened.append(await real(*args, **more))
        return opened[-1]

    monkeypatch.setattr(AsyncConnection, "connect", connect)
    if when == "saving":
        await hold_first_commits(db)
        starting = asyncio.create_task(workflow.start_run(run.id, db_url, A))
        await until_blocked(db)
        await workflow.stop_background_runs()
        with pytest.raises(HTTPException, match="503"):
            await starting
        await let_them_commit(db)
    else:
        others = most if when in ("waiting", "just let in") else 0
        for _ in range(others):
            await turns.acquire()
        clerk.answering.clear()
        starting = asyncio.create_task(workflow.start_run(run.id, db_url, A))
        if others:
            await until(lambda: turns._waiters)
            if when == "just let in":
                turns.release()
                others -= 1
        elif when == "connecting":
            await here.wait()
        else:
            await until(lambda: clerk.asked)
            assert turns._value == most - 1
        starting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await starting
        for _ in range(others):
            turns.release()
        clerk.answering.set()
    assert turns._value == most
    assert len(opened) == (when in ("checking", "saving")) and all(c.closed for c in opened)

    monkeypatch.setattr(AsyncConnection, "connect", real)
    await age(db)  # waits for the row, so it hangs if that is still locked
    assert await workflow.resume_unfinished_runs(db_url) == []
    assert (await finished(db, run.id)).status == "failed" and world.untouched()


async def test_the_most_connections_there_can_be(
    db: Conn, world: World, local: Reader, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After a restart, with every run at its busiest, and all starts stuck in their COMMIT."""
    world.products = [product(f"p{n}", 10 + n) for n in range(1 + runs.TOOLS_AT_ONCE)]
    await save_project(db, request().project)
    left = [await save_run(db, request()) for _ in range(9)]
    await db.execute("update runs set session_id = 'sess_a', accepted_at = now()")
    await db.commit()
    await hold_first_commits(db)
    look, looks, go_on = runs._check_starter, Counter[str](), asyncio.Event()  # pyright: ignore[reportPrivateUsage]

    async def slow(conn: Conn, run_id: str, who: Principal) -> None:
        await look(conn, run_id, who)
        looks[run_id] += 1
        if looks[run_id] > 4:  # from here on it works on the other tools
            await go_on.wait()

    monkeypatch.setattr(runs, "_check_starter", slow)
    monkeypatch.setattr(auth, "A_TURN_MAY_TAKE_S", 1)
    monkeypatch.setattr(runs, "SHORT_S", 60)
    seen = set[int]()
    # The real page reader, five pages for each tool and most of them failing. No paid backup.
    monkeypatch.setattr(reader, "read_pages", pages.read_pages)
    assert "FIRECRAWL_API_KEY" not in os.environ
    for p in world.products:
        p.sources = [Source(url=f"{p.url}/{n}", kind="page", covers="docs") for n in range(5)]
    local.replies = {
        source.url: scraped("a quote") if source.url.endswith("0") else (500, {"success": False})
        for p in world.products
        for source in p.sources
    }

    async def look_again() -> int:
        seen.add(now := await connections(db))
        return now

    async def until_there_are(wanted: int) -> None:
        async with asyncio.timeout(20):
            while True:
                if await look_again() == wanted:
                    return
                await asyncio.sleep(0.01)

    for_runs = runs.RUNS_AT_ONCE * (1 + 2 * runs.TOOLS_AT_ONCE)
    async with acting_as(A) as client, acting_as(None) as cloud:
        # Our Worker asks one question at a time, but more at once start nothing twice.
        lists = await asyncio.gather(*(cloud.get("/api/unfinished-runs") for _ in range(4)))
        assert [r.json() for r in lists] == [[run.id for run in left]] * 4
        await until_there_are(for_runs)
        assert len(looks) == runs.RUNS_AT_ONCE
        starts = [
            asyncio.create_task(client.post("/api/runs", json=body(request()))) for _ in range(40)
        ]
        await until_there_are(for_runs + auth.CALLS_AT_ONCE)
        while sum(start.done() for start in starts) < 24:
            await look_again()
            assert (await cloud.get("/api/unfinished-runs")).status_code == 200
            assert (await cloud.get("/api/health")).status_code == 200
        assert max(seen) <= for_runs + auth.CALLS_AT_ONCE + 1  # one that Postgres is still ending
        go_on.set()
        await let_them_commit(db)
        answers = await asyncio.gather(*starts)
        assert Counter(a.status_code for a in answers) == {202: auth.CALLS_AT_ONCE, 503: 24}
        accepted = [a.json()["id"] for a in answers if a.status_code == 202]
        for id in [*(run.id for run in left), *accepted]:
            assert (await finished(db, id)).status == "done"
    assert world.explained == len(left) + len(accepted)  # each once


async def test_only_one_of_two_can_have_the_row(
    db: Conn, db_url: str, world: World, clerk: Clerk
) -> None:
    """The same race inside Postgres, where the second waits for the first."""
    await save_project(db, request().project)
    run = await save_run(db, request())
    await db.commit()
    await db.execute("update runs set status = 'failed' where id = %s", [run.id])
    starting = asyncio.create_task(workflow.start_run(run.id, db_url, A))
    async with await psycopg.AsyncConnection.connect(db_url) as other:
        await until_blocked(other)
    await db.commit()
    with pytest.raises(HTTPException, match="503"):
        await starting
    # Nor may one be started twice, or for another session.
    run = await save_run(db, request())
    await db.commit()
    await workflow.start_run(run.id, db_url, A)
    assert (await finished(db, run.id)).status == "done"
    asked = world.asked.copy()
    with pytest.raises(HTTPException, match="503"):
        await workflow.start_run(run.id, db_url, Principal(A.issuer, A.subject, "sess_other"))
    assert world.asked == asked


async def started_by(client: httpx.AsyncClient, held: Held) -> asyncio.Task[httpx.Response]:
    """A start that waits at `held`, with a token that lasts longer than that."""
    client.headers["x-stack-user-token"] = token(A, exp=int(time.time()) + 600)
    starting = asyncio.create_task(client.post("/api/runs", json=body(request())))
    async with asyncio.timeout(20):
        await held.here.wait()
    return starting


async def ask_five_times(cloud: httpx.AsyncClient) -> list[list[str]]:
    """At once, and without waiting for a row that is locked."""
    async with asyncio.timeout(10):
        asking = [cloud.get("/api/unfinished-runs") for _ in range(5)]
        return [answer.json() for answer in await asyncio.gather(*asking)]


async def still_running(db: Conn) -> str:
    """The id of the only run, which has no session that others can see."""
    query = "select id from runs where status = 'running' and session_id is null"
    [(id,)] = await (await db.execute(query)).fetchall()
    await db.commit()
    return id


async def age(db: Conn) -> None:
    await db.execute("set lock_timeout = '10s'")
    await db.execute("update runs set created_at = created_at - interval '2 min'")
    await db.commit()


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
    run = await save_run(db, request())
    await db.execute("update runs set session_id = %s", [A.session])
    await db.commit()
    still_allowed = runs._still_allowed  # pyright: ignore[reportPrivateUsage]
    await still_allowed(A, run.id, db_url)
    auth._yes.clear()  # pyright: ignore[reportPrivateUsage]
    clerk.asked.clear()
    clerk.answering.clear()
    asking = asyncio.create_task(still_allowed(A, run.id, db_url))
    await until(lambda: clerk.asked)
    await remove_a(db)
    clerk.answering.set()
    with pytest.raises(NotAllowed):
        await asking


async def test_it_must_still_be_the_same_person(
    db: Conn, db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Being a member with an active session is not enough. It is about this one."""
    await save_project(db, request().project)
    run = await save_run(db, request())
    await db.execute("update runs set session_id = %s", [A.session])
    await db.commit()
    still_allowed = runs._still_allowed  # pyright: ignore[reportPrivateUsage]
    await still_allowed(A, run.id, db_url)
    await db.execute("update runs set session_id = 'sess_other'")
    await db.commit()
    with pytest.raises(NotAllowed):
        await still_allowed(A, run.id, db_url)

    monkeypatch.setattr(auth, "owner", AsyncMock(side_effect=[A_ID, B_ID]))
    async with acting_as(A) as client:
        assert (await client.get("/api/products")).status_code == 403


# --- While the membership is looked up for the last time -----------------------


@pytest.mark.parametrize("how", HOW)
@pytest.mark.parametrize(
    ("what", "last"),
    [
        ("read", 1),
        ("read", 2),
        ("decide", 1),
        ("decide", 2),
        ("import", 1),
        ("import", 2),
        ("import", 3),
        ("start", 1),
        ("start", 2),
        ("start", 3),
        ("start", 4),
        ("sample", 1),
    ],
)
async def test_a_sign_in_that_ends_during_a_look_at_the_members(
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
    """`last` is which look. The first lets them in, and the last is just before the answer."""
    report_id = await a_report(db, db_url) if what in ("read", "decide") else "none"
    await save_project(db, request().project)
    before, did, looks = await written(db), await saved(db), 0
    loaded = 0

    def slow(real: Callable[..., Awaitable[Any]]) -> Any:
        async def look(*args: Any) -> Any:
            nonlocal looks
            found = await real(*args)
            looks += 1
            if looks == last:
                await sign_in_ends(how, clerk, clock, db)
            return found

        return look

    def counted(real: Callable[..., Awaitable[Any]]) -> Any:
        async def load(*args: Any) -> Any:
            nonlocal loaded
            loaded += 1
            return await real(*args)

        return load

    async def read_project(_: ProjectSource) -> Project:
        nonlocal looks
        looks = 0  # the ones after this are for saving it
        return request().project.model_copy(update={"id": "new"})

    monkeypatch.setattr(auth, "owner", slow(auth.owner))
    monkeypatch.setattr(runs, "_check_starter", slow(runs._check_starter))  # pyright: ignore[reportPrivateUsage]
    monkeypatch.setattr(workflow, "get_report", counted(workflow.get_report))
    monkeypatch.setattr("stack_finder.app._project", counted(app_module._project))  # pyright: ignore[reportPrivateUsage]
    monkeypatch.setattr(projects, "read_project", read_project)
    if what == "import":
        monkeypatch.setattr("stack_finder.app.as_member", only_the_second(app_module.as_member))
    how_sent, url, sent = {
        "read": ("GET", f"/api/reports/{report_id}", None),
        "sample": ("GET", "/api/reports/sample", None),
        "decide": ("POST", "/api/decide", {"report_id": report_id, "size": SIZE}),
        "import": ("POST", "/api/projects", DESCRIPTION),
        "start": ("POST", "/api/runs", body(request())),
    }[what]
    async with acting_as(A) as client:
        answer = await client.request(how_sent, url, json=sent)
    assert answer.status_code == HOW[how] and looks >= last
    assert "beta" not in answer.text and "id" not in answer.json()
    assert loaded == (what in ("read", "decide", "start") and last > 1)
    # What was already saved is only refused, and a run like that has no session.
    late = last > 2 and what in ("import", "start")
    assert await written(db) == before + late
    assert await saved(db) == [n + (late and what == "start") for n in did]
    without = await db.execute("select from runs where session_id is null")
    assert without.rowcount == (late and what == "start")
    assert not [t for t in asyncio.all_tasks() if t.get_name().startswith("run ")]


async def a_report(db: Conn, db_url: str) -> str:
    return (await finished(db, (await start(db, request(), db_url=db_url)).id)).id


def only_the_second(real: Any) -> Any:
    """Leaves out the first part of an import, which counts that they tried."""
    first = True

    @asynccontextmanager
    async def as_member(*args: Any, **more: Any) -> AsyncIterator[Any]:
        nonlocal first
        if first:
            first = False
            conn = AsyncMock()
            conn.execute.return_value.fetchone.return_value = (1,)
            yield conn, A_ID
            return
        async with real(*args, **more) as found:
            yield found

    return as_member


@pytest.mark.parametrize("how", ["nothing", *HOW])
@pytest.mark.parametrize("what", ["decide", "start", "import", "sizes", "run", "report"])
async def test_a_refusal_about_what_is_theirs_is_also_only_for_members(
    what: str,
    how: str,
    db: Conn,
    db_url: str,
    world: World,
    clerk: Clerk,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Access ends while the thing is read that the refusal is about."""
    report_id = await a_report(db, db_url) if what == "decide" else "none"
    await save_project(db, request().project)
    did = await saved(db)

    def slow(real: Callable[..., Awaitable[Any]]) -> Any:
        async def read(*args: Any) -> Any:
            try:
                return await real(*args)
            finally:
                if how != "nothing":
                    await sign_in_ends(how, clerk, clock, db)

        return read

    monkeypatch.setattr(workflow, "get_run", slow(workflow.get_run))
    monkeypatch.setattr(workflow, "get_report", slow(workflow.get_report))
    monkeypatch.setattr("stack_finder.app._project", slow(app_module._project))  # pyright: ignore[reportPrivateUsage]
    unreadable = AsyncMock(side_effect=projects.ProjectNotReadable("canary"))
    monkeypatch.setattr(projects, "read_project", slow(unreadable))
    other = [{"id": "canary", "level": "must", "max_usd_per_month": None}]
    how_sent, url, sent, status = {
        "decide": ("POST", "decide", {"report_id": report_id, "size": SIZE, "needs": other}, 422),
        "start": ("POST", "runs", body(request()) | {"needs": other}, 422),
        "import": ("POST", "projects", DESCRIPTION, 422),
        "sizes": ("GET", "sizes?project_id=canary&category=database", None, 404),
        "run": ("GET", "runs/canary", None, 404),
        "report": ("GET", "reports/canary", None, 404),
    }[what]
    async with acting_as(A) as client:
        answer = await client.request(how_sent, f"/api/{url}", json=sent)
    assert answer.status_code == (status if how == "nothing" else HOW[how]), answer.text
    assert await saved(db) == did


async def test_a_slow_last_look_is_made_again_but_not_for_ever(
    clerk: Clerk, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    real, looks, slow_ones = auth.owner, 0, 1

    async def slow(*args: Any) -> Any:
        nonlocal looks
        looks += 1
        if 1 < looks <= 1 + slow_ones:
            clock.now += 10
            await asyncio.sleep(0.02)
        return await real(*args)

    monkeypatch.setattr(auth, "owner", slow)
    async with acting_as(A) as client:
        assert (await client.get("/api/products")).status_code == 200
        assert clerk.asked == {"sess_a": 2} and looks == 3  # one of each was repeated
        looks, slow_ones = 0, 1000
        monkeypatch.setattr(auth, "CHECKS_MAY_TAKE_S", 0.2)
        client.headers["x-stack-user-token"] = token(A, exp=int(clock.now) + 300)
        assert (await client.get("/api/products")).status_code == 503
        assert 2 < looks < 12


async def test_a_yes_that_others_keep_replacing_is_looked_at_until_it_stays(
    clerk: Clerk, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    real, newer = auth.owner, 20  # questions from other tabs, each during another look

    async def replaced(*args: Any) -> Any:
        nonlocal newer
        if newer:
            newer -= 1
            await auth.check_session(A, fresh=True)
        return await real(*args)

    monkeypatch.setattr(auth, "owner", replaced)
    async with acting_as(A) as client:
        assert (await client.get("/api/categories")).status_code == 200
        newer = 20
        clerk.status["sess_a"] = "revoked"  # and a no among them is still a no
        assert (await client.get("/api/categories")).status_code == 401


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
    run = await save_run(db, request())
    await db.execute("update runs set session_id = %s", [A.session])
    await db.commit()
    real_look, real_connect = runs._check_starter, runs.connect  # pyright: ignore[reportPrivateUsage]
    looks = left = 0
    leaving = how.endswith("leaving")

    async def slow(*args: Any) -> Any:
        nonlocal looks
        found = await real_look(*args)
        looks += 1
        if looks == 2 and not leaving:  # one for each check, and the second check is the last
            await sign_in_ends(how, clerk, clock, db)
        return found

    @asynccontextmanager
    async def connect(url: str) -> AsyncIterator[Conn]:
        nonlocal left
        async with real_connect(url) as conn:
            yield conn
        left += 1
        if left == 2 and leaving:
            await sign_in_ends(how, clerk, clock, db)

    monkeypatch.setattr(runs, "_check_starter", slow)
    monkeypatch.setattr(runs, "connect", connect)
    ai.replies = [message({})]

    async def pay() -> object:
        only_while(lambda: runs._still_allowed(A, run.id, db_url))  # pyright: ignore[reportPrivateUsage]
        return await claude.ask(
            db, run.id, purpose="x", model=claude.CHEAP, system="S", content=[], schema={}
        )

    paying = asyncio.create_task(pay())
    if how.startswith(("revoked", "removed")):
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


@pytest.mark.parametrize(
    ("wait", "how"),
    [
        *((wait, how) for wait in ("adding up the costs", "the last write") for how in HOW),
        ("adding up the costs", "removed"),
        ("the last write", "removed"),
        # Only removed after the last look is the same as removed after it was saved.
        *(("the last look", how) for how in HOW),
    ],
)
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
    real_look, real_ask = runs._check_starter, auth._ask_clerk  # pyright: ignore[reportPrivateUsage]
    ended = ending = writing = False

    async def end() -> None:
        nonlocal ended, ending
        if ended or not world.stories_read:  # the costs are also added up for each event
            return
        ended = ending = True
        if how == "removed":
            await remove_a(db)
        else:
            await sign_in_ends(how, clerk, clock, db)
        ending = False

    async def spent(*args: Any) -> Decimal:
        found = await real_spent(*args)
        task = asyncio.current_task()
        # `finished` below adds them up too, and could end it when the report is already saved.
        if wait == "adding up the costs" and task and task.get_name().startswith("run "):
            await end()
        return found

    async def finish(conn: Conn, run_id: str, status: str, error: str | None = None) -> None:
        nonlocal writing
        await real_finish(conn, run_id, status, error)
        writing = status == "done"
        if wait == "the last write" and writing:
            await end()

    async def look(*args: Any) -> None:
        await real_look(*args)
        if wait == "the last look" and writing:
            await end()

    async def ask(*args: Any) -> None:
        if world.stories_read and not ending:  # the run asks, which must not hold any row then
            async with await psycopg.AsyncConnection.connect(db_url) as other:
                await other.execute("set lock_timeout = '3s'")  # this test looks at it too
                await other.execute("select from runs for update")
        await real_ask(*args)

    monkeypatch.setattr(auth, "_ask_clerk", ask)
    monkeypatch.setattr(ai_folder, "spent", spent)
    monkeypatch.setattr(runs, "_check_starter", look)
    monkeypatch.setattr(runs, "_finish", finish)
    started = await start(db, request(), db_url=db_url)
    paid = "select count(*), sum(actual_usd) from ai_calls"
    reports = "select from reports where run_id = %s"
    costs = None
    if how.startswith("outage"):
        await until(lambda: ended and not ending)
        asked = clerk.asked["sess_a"]
        await until(lambda: clerk.asked["sess_a"] > asked + 3)
        # It waits with nothing saved, and nothing locked.
        await db.execute("set lock_timeout = '3s'")
        locked = "select status from runs where id = %s for update"
        assert await (await db.execute(locked, [started.id])).fetchone() == ("running",)
        assert (await db.execute(reports, [started.id])).rowcount == 0
        costs = await (await db.execute(paid)).fetchone()
        await db.commit()
        clerk.broken = None
    run = await finished(db, started.id)
    if how.startswith("outage"):
        assert run.status == "done" and run.report
        assert (await db.execute(reports, [started.id])).rowcount == 1
        assert await (await db.execute(paid)).fetchone() == costs  # nothing was paid for again
        assert world.explained == world.stories_read == 1
    else:
        assert run.status == "failed" and run.error and "sign-in" in run.error
        assert run.report is None and (await db.execute(reports, [started.id])).rowcount == 0
        assert await ai_folder.spent(db, started.id) == run.cost_usd == 4 * COST  # as before
    assert ended


@pytest.mark.parametrize("how", ["removed for a moment", "a newer yes"])
async def test_a_no_at_the_last_look_is_final_and_a_newer_yes_is_not_a_no(
    how: str, db: Conn, db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The member is back before anything can look again, so only that one look can tell."""
    monkeypatch.setattr(runs, "ASK_AGAIN_S", 0)
    real_look, real_finish = runs._check_starter, runs._finish  # pyright: ignore[reportPrivateUsage]
    saves, renewed, refused = 0, False, list[int]()

    async def finish(conn: Conn, run_id: str, status: str, error: str | None = None) -> None:
        nonlocal saves
        await real_finish(conn, run_id, status, error)
        saves += status == "done"
        if status == "done" and how == "removed for a moment" and not refused:
            await remove_a(db)

    async def look(*args: Any) -> None:
        nonlocal renewed
        try:
            await real_look(*args)
        except HTTPException as no:
            refused.append(no.status_code)
            await db.execute("update members set disabled_at = null where id = %s", [A_ID])
            await db.commit()
            raise
        if saves and how == "a newer yes" and not renewed:
            renewed = True
            await auth.check_session(A, fresh=True)

    monkeypatch.setattr(runs, "_check_starter", look)
    monkeypatch.setattr(runs, "_finish", finish)
    run = await finished(db, (await start(db, request(), db_url=db_url)).id)
    found = await db.execute("select from reports where run_id = %s", [run.id])
    if how == "a newer yes":
        assert run.status == "done" and run.report and found.rowcount == 1
        assert saves == 2 and not refused
    else:
        assert run.status == "failed" and run.error and "sign-in" in run.error
        assert run.report is None and found.rowcount == 0
        assert saves == 1 and refused == [403]
        await db.commit()
        assert await workflow.resume_unfinished_runs(db_url) == []
    # Nothing was asked or paid for again.
    assert world.asked == {"alpha": 1, "beta": 1, "gamma": 1}
    assert world.explained == world.stories_read == 1
    assert run.cost_usd == await ai_folder.spent(db, run.id) == 4 * COST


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
