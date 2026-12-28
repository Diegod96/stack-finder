"""Starts, resumes, stops and reads runs. Each one works in the background of this process."""

import asyncio
import logging
import os
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi import HTTPException
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langsmith import tracing_context
from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from .. import ai, stories
from ..auth import Principal, check_access, is_active
from ..db import Conn, connect
from ..logs import broke
from ..permission import NotAllowed, check_allowed, only_while
from ..shapes import Report, Run, RunEvent, RunRequest
from ..sizes import sizes_for
from .steps import ENDED, STOPPED, CannotRun, State, Steps, products_of

DEFAULT_RUN_LIMIT_USD = Decimal("0.50")
TOOLS_AT_ONCE = 4
LONGEST_RUN = timedelta(hours=1)  # so a stuck run cannot keep a rented container awake
ASK_AGAIN_S = 5  # when Clerk cannot say whether the sign-in is still good

# Runs with no owner, or whose owner is no longer a member, are left alone: no work, no spending.
_OWNED = "runs r join members m on m.id = r.owner_id and m.disabled_at is null"

_ENDED_WHY = f"{ENDED}. Sign in and start a new run."

log = logging.getLogger(__name__)
_tasks: dict[str, asyncio.Task[None]] = {}


class CannotSay(Exception):
    """Whether access is over is not known now. Ask again later."""


async def save_run(conn: Conn, request: RunRequest, *, owner_id: UUID) -> Run:
    """Add a run and its spending limit. The caller commits, and only then calls `start_run`.

    It has no session yet, and without one a run does no work and ends as failed. So one that is
    saved and then refused, or cut off before `start_run`, can never spend, whatever happens next.

    Its spending limit is `STACK_FINDER_RUN_LIMIT_USD` or `DEFAULT_RUN_LIMIT_USD`.
    """
    limit_usd = Decimal(os.environ.get("STACK_FINDER_RUN_LIMIT_USD") or DEFAULT_RUN_LIMIT_USD)
    run_id = uuid4().hex
    await conn.execute(
        "insert into runs (id, request, status, owner_id, project_id) "
        "values (%s, %s, 'running', %s, %s)",
        [run_id, Jsonb(request.model_dump(mode="json")), owner_id, request.project.id],
    )
    await ai.set_limit(conn, run_id, limit_usd)
    return Run(
        id=run_id,
        status="running",
        events=[],
        cost_usd=Decimal(0),
        limit_usd=limit_usd,
        report=None,
    )


async def get_run(conn: Conn, run_id: str, owner_id: UUID) -> Run | None:
    """The current Run (events, spend, and report when done). None if unknown or not theirs."""
    found = await conn.execute(
        "select r.status, r.error, l.limit_usd from runs r "
        "join spend_limits l on l.scope = r.id where r.id = %s and r.owner_id = %s",
        [run_id, owner_id],
    )
    row = await found.fetchone()
    if row is None:
        return None
    status, error, limit_usd = row
    events = await conn.execute(
        "select event from run_events where run_id = %s order by seq", [run_id]
    )
    return Run(
        id=run_id,
        status=status,
        events=[RunEvent.model_validate(event) for (event,) in await events.fetchall()],
        cost_usd=await ai.spent(conn, run_id),
        limit_usd=limit_usd,
        report=await get_report(conn, run_id, owner_id) if status == "done" else None,
        error=error,
    )


async def get_report(conn: Conn, report_id: str, owner_id: UUID) -> Report | None:
    """None if unknown, if its run is not theirs, or if an old report is not about that run."""
    found = await conn.execute(
        "select p.report from reports p join runs r on r.id = p.run_id "
        "where p.id = %s and r.owner_id = %s and p.id = r.id and p.report ->> 'id' = r.id "
        "and p.report #>> '{project,id}' = r.project_id",
        [report_id, owner_id],
    )
    row = await found.fetchone()
    return Report.model_validate(row[0]) if row else None


async def unfinished_runs(conn: Conn) -> list[str]:
    rows = await conn.execute(
        f"select r.id from {_OWNED} where r.status = 'running' order by r.created_at"
    )
    return [id for (id,) in await rows.fetchall()]


async def resume_unfinished_runs(db_url: str) -> list[str]:
    """Resume every owned run still marked `running`. Returns resumed run ids."""
    async with connect(db_url) as conn:
        ids = await unfinished_runs(conn)
        # One without a session may be about to get it. If not, it is ended here a minute later.
        rows = await conn.execute(
            "select id from runs where session_id is null and created_at > now() - interval '1 min'"
        )
        starting = {id for (id,) in await rows.fetchall()}
    ids = [id for id in ids if id not in _tasks.keys() | starting]
    for id in ids:
        start_run(id, db_url)
    return ids


async def stop_background_runs() -> None:
    """Cancel and await any background run tasks started in this process."""
    tasks = [*_tasks.values()]
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


def start_run(run_id: str, db_url: str, session_id: str | None = None) -> None:
    """Work on a saved run in the background, unless this process already does. A new one needs the
    session that may pay for it."""
    if run_id in _tasks:
        return
    task = asyncio.create_task(_run(run_id, db_url, session_id), name=f"run {run_id}")
    _tasks[run_id] = task
    task.add_done_callback(lambda done: _forget(run_id, done))


def _forget(run_id: str, done: asyncio.Task[None]) -> None:
    _tasks.pop(run_id, None)
    # Otherwise Python logs all that it says.
    if not done.cancelled() and (error := done.exception()):
        log.error("run %s could not be ended: %s", run_id, broke(error))


async def _run(run_id: str, db_url: str, session_id: str | None) -> None:
    """Work until the run is over. When cancelled it stays `running`, and is resumed later."""
    try:
        if session_id:
            async with connect(db_url) as conn:
                await conn.execute(
                    "update runs set session_id = %s where id = %s", [session_id, run_id]
                )
        await _work(run_id, db_url)
    except Exception as error:
        log.error("run %s failed: %s", run_id, broke(error))
        why = f"Something went wrong ({type(error).__name__}). Start a new run to try again."
        if isinstance(error, CannotRun):
            why = str(error)
        async with connect(db_url) as conn:
            await _finish(conn, run_id, "failed", why)


async def _work(run_id: str, db_url: str) -> None:
    async with AsyncPostgresSaver.from_conn_string(db_url) as saver:
        assert isinstance(saver.conn, AsyncConnection)
        await _lock(saver.conn, "checkpoint tables")
        await saver.setup()
        await saver.conn.execute("select pg_advisory_unlock_all()")
        # Another process may still be working on this run, such as one that is being replaced.
        await _lock(saver.conn, run_id)

        async with connect(db_url) as conn:
            rows = await conn.execute(
                f"select r.request, r.status, r.created_at from {_OWNED} where r.id = %s", [run_id]
            )
            row = await rows.fetchone()
            if row is None or row[1] != "running":
                return
            if await _finish_stopped(conn, run_id):
                return  # a tool that was cut off must not be paid for after all
        request = RunRequest.model_validate(row[0])
        left = row[2] + LONGEST_RUN - datetime.now(UTC)
        limit = asyncio.timeout(left.total_seconds())
        only_while(lambda: _still_allowed(run_id, db_url))
        try:
            async with limit:
                await check_allowed()
                await _follow_steps(run_id, request, saver, db_url)
        except NotAllowed:
            async with connect(db_url) as conn:
                await _finish(conn, run_id, "failed", _ENDED_WHY)
        except TimeoutError:
            if not limit.expired():
                raise
            async with connect(db_url) as conn:
                why = "The run took too long and was stopped. Start a new run to try again."
                await _finish(conn, run_id, "failed", why)


async def _still_allowed(run_id: str, db_url: str) -> None:
    """Whether the member and the sign-in that started the run are still active. While Clerk cannot
    say, the run waits, spending nothing, until its hour is over."""
    while True:
        with suppress(CannotSay):
            async with connect(db_url) as conn:
                await conn.set_autocommit(True)  # so that leaving it waits for nothing
                who = await _check_starter(conn, run_id)
            if is_active(who):
                return
        await asyncio.sleep(ASK_AGAIN_S)


async def _check_starter(conn: Conn, run_id: str) -> Principal:
    """One try, which ends soon. NotAllowed for a no, and CannotSay when Clerk is out."""
    who = await _starter(conn, run_id)
    try:
        await check_access(who, lambda: _starter(conn, run_id))
    except HTTPException as refused:
        raise (CannotSay if refused.status_code == 503 else NotAllowed) from None
    return who


async def _starter(conn: Conn, run_id: str) -> Principal:
    """Who started the run, if they are still a member."""
    rows = await conn.execute(
        f"select m.issuer, m.subject, r.session_id from {_OWNED} where r.id = %s", [run_id]
    )
    row = await rows.fetchone()
    if row is None or row[2] is None:
        raise NotAllowed
    return Principal(*row)


async def _follow_steps(
    run_id: str, request: RunRequest, saver: AsyncPostgresSaver, db_url: str
) -> None:
    graph = Steps(run_id, request, db_url).graph(saver)
    config: RunnableConfig = {
        "configurable": {"thread_id": run_id},
        "max_concurrency": TOOLS_AT_ONCE,
    }
    saved = await graph.aget_state(config)
    # `next` leaves out tasks that are done but not yet part of a checkpoint.
    if not saved.values or saved.next or saved.tasks:
        # Nothing about a project goes to LangSmith, whatever this machine's settings are.
        with tracing_context(enabled=False):
            await graph.ainvoke(
                None if saved.values else {"found": {}, "stopped": False},
                config,
                durability="sync",
            )
        saved = await graph.aget_state(config)
    await _save(run_id, request, State(**saved.values), db_url)


async def _save(run_id: str, request: RunRequest, state: State, db_url: str) -> None:
    if state.get("stopped"):
        async with connect(db_url) as conn:
            await _finish_stopped(conn, run_id)
        return
    products = products_of(state)
    await check_allowed()
    try:
        # Its own connection: the report must be saved also when this one is lost.
        async with connect(db_url) as conn:
            found = await stories.fetch_stories(conn, products)
    except Exception as error:
        log.warning("run %s: skipping stories: %s", run_id, broke(error))
        found = stories.FoundStories([], [p.id for p in products])
    while True:
        await check_allowed()  # waits here while Clerk cannot say, with no row locked
        with suppress(CannotSay):
            async with connect(db_url) as conn:
                report = Report.model_validate(
                    {
                        "id": run_id,
                        "recorded": False,
                        "created_at": state.get("decided_at"),
                        "project": request.project,
                        "products": products,
                        "sizes": sizes_for(request.category, request.project),
                        "decision": state.get("decision"),
                        "explanation": state.get("explanation"),
                        "stories": found.stories,
                        "stories_failed": found.failed,
                        "research_cost_usd": await ai.spent(conn, run_id),
                    }
                )
                await conn.execute(
                    "insert into reports (id, run_id, report) values (%s, %s, %s)",
                    [run_id, run_id, Jsonb(report.model_dump(mode="json"))],
                )
                await _finish(conn, run_id, "done")  # in the same transaction as the report
                await _check_starter(conn, run_id)  # last before the commit
            return
        await asyncio.sleep(ASK_AGAIN_S)


async def _finish_stopped(conn: Conn, run_id: str) -> bool:
    """False when nothing has stopped it."""
    rows = await conn.execute(
        "select event->>'message' from run_events "
        "where run_id = %s and event->>'message' in (%s, %s)",
        [run_id, STOPPED, ENDED],
    )
    why = {message for (message,) in await rows.fetchall()}
    if ENDED in why:
        await _finish(conn, run_id, "failed", _ENDED_WHY)
    elif why:
        await _finish(conn, run_id, "stopped_at_limit")
    return bool(why)


async def _finish(conn: Conn, run_id: str, status: str, error: str | None = None) -> None:
    await conn.execute(
        "update runs set status = %s, error = %s, finished_at = now() "
        "where id = %s and status = 'running'",
        [status, error, run_id],
    )


async def _lock(conn: AsyncConnection[dict[str, object]], name: str) -> None:
    """Held until the connection closes. Asking again and again, because a statement that waits
    in Postgres would block the index build in `setup`."""
    while True:
        rows = await conn.execute(
            "select pg_try_advisory_lock(hashtextextended(%s, 0)) as mine", [name]
        )
        row = await rows.fetchone()
        if row and row["mine"]:
            return
        await asyncio.sleep(0.1)
