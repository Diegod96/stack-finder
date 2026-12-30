"""Starts, resumes, stops and reads runs. Each one works in the background of this process."""

import asyncio
import logging
import os
from collections.abc import AsyncIterator
from contextlib import ExitStack, asynccontextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi import HTTPException
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langsmith import tracing_context
from psycopg import AsyncConnection, Error
from psycopg.types.json import Jsonb

from .. import ai, stories
from ..auth import A_TURN_LASTS_S, NoOwner, take_turn
from ..db import SHORT_S, Conn, connect, open_conn
from ..logs import broke
from ..permission import NotAllowed, check_allowed, only_while
from ..shapes import RecentReport, Report, Run, RunEvent, RunRequest
from ..sizes import sizes_for
from ..suppression import IS_MEMBER, check_open, share_sending_lock, when_open
from .steps import ENDED, STOPPED, SWITCHED_OFF, CannotRun, State, Steps, products_of

DEFAULT_RUN_LIMIT_USD = Decimal("0.50")
TOOLS_AT_ONCE = 4
# Each has up to 9 connections: its own, and two for each tool. The paid backup of the page reader
# (FIRECRAWL_API_KEY) must stay off for that. With it, each page of a tool can take one more.
RUNS_AT_ONCE = 6
LONGEST_RUN = timedelta(hours=1)  # so a stuck run cannot keep a rented container awake
ASK_AGAIN_S = 5  # when nobody can tell whether the run may go on
A_CHECK_MAY_TAKE_S = 30
# In `session_id`, where it says that a run may work. An older run has the id of a sign-in there.
MAY_WORK = "started"

# Runs with no owner, or whose owner is no longer a member, are left alone: no work, no spending.
_OWNED = f"runs r join members m on m.id = r.owner_id and {IS_MEMBER}"

_SWITCHED_OFF_WHY = (
    "This month's AI budget is not available. It is switched off on purpose, so no new research "
    "can be done for now. Nothing is broken."
)
_ENDED_WHY = f"{ENDED}. Start a new run."
# The page knows this run by these words.
_MAY_HAVE_PAID = "Research stopped. A charge may have occurred. No retry was sent."

# Only for a run whose `session_id` is known to be saved.
_ACCEPT = """
update runs set accepted_at = now()
where id = any(%s) and status = 'running' and accepted_at is null
"""

log = logging.getLogger(__name__)
type Held = ExitStack[bool | None]
type Start = tuple[Conn, asyncio.Future[bool]]  # with its `session_id`, and the answer

_tasks: dict[str, asyncio.Task[None]] = {}
_to_accept = set[str]()  # they work here and may, but `accepted_at` is not saved yet
# Not a reason to start the API again, whatever is saved: nobody was told yet that they may work, or
# they were refused. ponytail: the refused ones stay until this process ends, a few dozen ids a day.
_not_listed = set[str]()
_turns = asyncio.Semaphore(RUNS_AT_ONCE)  # the others wait, and are checked when they begin
_again = asyncio.Lock()  # one at a time, so what cannot be saved never has more than one turn


async def save_run(
    conn: Conn, request: RunRequest, *, owner_id: UUID, key: str, digest: str
) -> Run | None:
    """Add a run and its spending limit. The caller commits, and only then calls `start_run`. None
    when they have a run with this start key, also when that is only being saved right now: Postgres
    waits for it. `find_start` then says which.

    It has no `session_id` yet, and without one a run does no work and ends as failed. So one that
    is saved and then refused, or cut off before `start_run` is done, can never spend, whatever
    happens next.

    Its spending limit is `STACK_FINDER_RUN_LIMIT_USD` or `DEFAULT_RUN_LIMIT_USD`.
    """
    limit_usd = Decimal(os.environ.get("STACK_FINDER_RUN_LIMIT_USD") or DEFAULT_RUN_LIMIT_USD)
    run_id = uuid4().hex
    asks = Jsonb(request.model_dump(mode="json"))
    saved = await conn.execute(
        "insert into runs (id, request, status, owner_id, project_id, start_key, start_digest) "
        "values (%s, %s, 'running', %s, %s, %s, %s) "
        "on conflict on constraint one_run_for_each_start do nothing",
        [run_id, asks, owner_id, request.project.id, key, digest],
    )
    if not saved.rowcount:
        return None
    await ai.set_limit(conn, run_id, limit_usd)
    return Run(
        id=run_id,
        status="running",
        events=[],
        cost_usd=Decimal(0),
        limit_usd=limit_usd,
        report=None,
    )


async def find_start(conn: Conn, owner_id: UUID, key: str, digest: str) -> str | None:
    """The run that this start of theirs began, whatever became of it. 409 when the key was used to
    ask for something else."""
    found = await conn.execute(
        "select id, start_digest from runs where owner_id = %s and start_key = %s", [owner_id, key]
    )
    row = await found.fetchone()
    if row and row[1] != digest:
        raise HTTPException(409, "This start was already used for something else. Start again.")
    return row[0] if row else None


async def get_run(conn: Conn, run_id: str, owner_id: UUID) -> Run | None:
    """The current Run (events, spend, and report when done). None if unknown or not theirs. One
    that never will be accepted ends here too, as nothing else may ever look at it."""
    found = await conn.execute(
        "select r.status, r.error, l.limit_usd, r.accepted_at is null from runs r "
        "join spend_limits l on l.scope = r.id where r.id = %s and r.owner_id = %s",
        [run_id, owner_id],
    )
    row = await found.fetchone()
    if row is None:
        return None
    status, error, limit_usd, is_unsure = row
    if status == "running" and is_unsure and await _end_lost(conn, run_id):
        status, error = "failed", _ENDED_WHY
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
        reconciliation_estimate_usd=(
            await ai.unsure_usd(conn, run_id) if status == "failed" else None
        ),
    )


async def recent_reports(conn: Conn, owner_id: UUID) -> list[RecentReport]:
    found = await conn.execute(
        "select p.id, p.report #>> '{project,name}', "
        "p.report #>> '{decision,inputs,category}', p.created_at "
        "from reports p join runs r on r.id = p.run_id "
        "where r.owner_id = %s and r.status = 'done' and p.id = r.id and p.report ->> 'id' = r.id "
        "and p.report #>> '{project,id}' = r.project_id "
        "order by p.created_at desc, p.id desc limit 10",
        [owner_id],
    )
    return [
        RecentReport(id=id, name=name, category=category, created_at=at)
        for id, name, category, at in await found.fetchall()
    ]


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


async def start_run(run_id: str, db_url: str) -> bool:
    """Let a saved run spend, and work on it in the background. Raises an HTTPException when its
    owner may no longer start it, when it was ended for taking too long, or when it is not known to
    be saved. Then it can never spend.

    Its `session_id` is written first, but only saved by the run itself, after this last check.
    Until then its row is locked, so `resume_unfinished_runs` leaves it alone. If this is refused or
    cut off before that, Postgres undoes it. After that the run goes on, also when nobody waits
    here. As saving can take long, the run looks for its owner once more before it works and this
    returns.

    True when `accepted_at` is saved too, so that it can also go on after a restart.

    The turn of the call goes with that connection to the run, which soon gives up both.
    """
    too_long = HTTPException(503, "Starting the run took too long. Try again.")
    with ExitStack() as held:
        held.callback(await take_turn())
        try:
            async with asyncio.timeout(A_TURN_LASTS_S):
                conn = await open_conn(db_url)
                held.callback(conn.pgconn.finish)
                given = await conn.execute(
                    "update runs set session_id = %s "
                    "where id = %s and status = 'running' and session_id is null",
                    [MAY_WORK, run_id],
                )
                if given.rowcount != 1:
                    raise too_long
                await _check_starter(conn, run_id)
        except TimeoutError:
            raise too_long from None
        accepted = asyncio.get_running_loop().create_future()
        _work_on(run_id, db_url, held.pop_all(), (conn, accepted))
    return await accepted


async def resume_unfinished_runs(db_url: str) -> list[str]:
    """Every owned run that is still `running` and has its `accepted_at` saved, oldest first. Goes
    on with those that this process is not working on. 503 when there is none, but one may still get
    there, or something is still at work here for whoever is no longer a member: that is no reason
    to start the API again, nor to forget about it.

    One that is not known to be accepted may be about to be, which locks its row, or this process
    works on it. Otherwise it ends here once it is a minute old, also with a `session_id`: then the
    process that saved that never knew, or was cut off. Postgres lets only one of the two
    happen. It is not in the answer, because our Worker may start the API again for any run that is.
    """
    try:
        async with asyncio.timeout(SHORT_S), connect(db_url) as conn:
            await conn.set_autocommit(True)
            await check_open(conn)
            if late := [*(_to_accept - _not_listed)]:
                await conn.execute(_ACCEPT, [late])
                _to_accept.difference_update(late)
            found = await _unfinished(conn)
    except TimeoutError:
        raise HTTPException(503, "Looking for runs took too long. Ask again.") from None
    accepted = [id for id, sure in found if sure and id not in _not_listed]
    for id in accepted:
        if id not in _tasks:
            _work_on(id, db_url, ExitStack())
    if not accepted and any(id in _tasks or not sure for id, sure in found):
        raise HTTPException(503, "A run may be about to start. Ask again.")
    return accepted


async def _unfinished(conn: Conn) -> list[tuple[str, bool]]:
    """Each with whether it was accepted and may go on. Ends those that never will be."""
    await _end_lost(conn)
    rows = await conn.execute(
        f"""
        select r.id, r.accepted_at is not null and m.id is not null
        from runs r left join members m on m.id = r.owner_id and {IS_MEMBER}
        where r.status = 'running' and (m.id is not null or r.id = any(%s))
        order by r.created_at
        """,
        [[*_tasks]],
    )
    return await rows.fetchall()


async def _end_lost(conn: Conn, run_id: str | None = None) -> bool:
    """Ends those that are not accepted after a minute and that nothing works on, or only this one.
    One whose row is locked may be about to be accepted, so it is left alone."""
    ended = await conn.execute(
        f"""
        with late as (
            select r.id from {_OWNED}
            where r.status = 'running' and r.accepted_at is null and r.id <> all(%s)
                and r.created_at <= now() - interval '1 min' and r.id = coalesce(%s, r.id)
            for update of r skip locked
        )
        update runs set status = 'failed', error = %s, finished_at = now()
        where id in (select id from late)
        """,
        [[*_tasks], run_id, _ENDED_WHY],
    )
    return bool(ended.rowcount)


async def stop_background_runs() -> None:
    """Cancel and await any background run tasks started in this process."""
    tasks = [*_tasks.values()]
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


def _work_on(run_id: str, db_url: str, held: Held, start: Start | None = None) -> None:
    work = _run(run_id, db_url, held, start)
    try:
        task = asyncio.create_task(work, name=f"run {run_id}")
    except BaseException:
        work.close()
        held.close()
        raise
    if start:
        _not_listed.add(run_id)
    _tasks[run_id] = task
    task.add_done_callback(lambda done: _forget(run_id, done, held, start))


def _forget(run_id: str, done: asyncio.Task[None], held: Held, start: Start | None) -> None:
    _tasks.pop(run_id, None)
    _to_accept.discard(run_id)
    held.close()  # here, as a task that is cancelled before it begins runs none of its code
    if start and not start[1].done():
        start[1].set_exception(HTTPException(503, "The run could not be started. Try again."))
    # Otherwise Python logs all that it says.
    if not done.cancelled() and (error := done.exception()):
        log.error("run %s could not be ended: %s", run_id, broke(error))


async def _run(run_id: str, db_url: str, held: Held, start: Start | None) -> None:
    """Work until the run is over. When cancelled it stays `running`, and is resumed later if it was
    accepted. `start` has its `session_id`, not saved yet. `held` is what others wait for: that
    connection and the turn of the call, and then a turn to work. Closing it twice does nothing.
    """
    try:
        if start:
            conn, answer = start
            async with asyncio.timeout(SHORT_S):
                await conn.commit()  # if this fails it may still be saved, so it fails for good
            sure = await _accept(run_id, conn)
            conn.pgconn.finish()  # so that the next one is in its place, in the same turn
            try:
                async with asyncio.timeout(A_TURN_LASTS_S):
                    await _look(run_id, db_url)
            except (HTTPException, TimeoutError) as no:
                try:
                    return await _refuse(run_id, db_url)  # first, so what they hear stays true
                finally:
                    if not answer.done():
                        answer.set_exception(
                            no
                            if isinstance(no, HTTPException)
                            else HTTPException(503, "Try again.")
                        )
            _not_listed.discard(run_id)
            if not sure:
                _to_accept.add(run_id)
            if not answer.done():  # as when nobody waits for it
                answer.set_result(sure)
            held.close()
        await _turns.acquire()
        held.callback(_turns.release)
        async with asyncio.timeout(LONGEST_RUN.total_seconds()):  # also for what waits in there
            await _work(run_id, db_url)
    except NotAllowed:
        held.close()
        await _keep_refusing(run_id, db_url)
    except ai.TakenOver as error:  # it is over, or someone else is at it
        log.warning("run %s is left alone: %s", run_id, broke(error))
    except Exception as error:
        log.error("run %s failed: %s", run_id, broke(error))
        why = f"Something went wrong ({type(error).__name__}). Start a new run to try again."
        if isinstance(error, CannotRun):
            why = str(error)
        if start:
            start[0].pgconn.finish()  # so that the next one is in its place, in the same turn
        async with asyncio.timeout(SHORT_S), connect(db_url) as conn:
            await _finish(conn, run_id, "failed", why)


async def _accept(run_id: str, conn: Conn) -> bool:
    """Only now may the run go on after a restart. This process knows, so it goes on anyway, and
    `resume_unfinished_runs` tries again."""
    try:
        async with asyncio.timeout(SHORT_S):
            await conn.execute(_ACCEPT, [[run_id]])
            await conn.commit()
    except (Error, TimeoutError) as error:
        log.warning("run %s cannot go on after a restart yet: %s", run_id, broke(error))
        return False
    return True


async def _refuse(run_id: str, db_url: str) -> None:
    """A no is final, so NotAllowed when that could not be saved."""
    _not_listed.add(run_id)
    try:
        async with asyncio.timeout(SHORT_S), connect(db_url) as conn:
            await _finish(conn, run_id, "failed", _ENDED_WHY)
    except Exception:
        raise NotAllowed from None


async def _keep_refusing(run_id: str, db_url: str) -> None:
    """Others have the turn meanwhile. The run stays in `_tasks`, so nothing here goes on with it.
    After its hour nothing can. Only a process that stops forgets that it was refused."""
    log.warning("run %s is refused, but that is not saved yet", run_id)
    async with asyncio.timeout(LONGEST_RUN.total_seconds()):
        while True:
            await asyncio.sleep(ASK_AGAIN_S)
            async with _again, _turns:
                try:
                    return await _refuse(run_id, db_url)
                except NotAllowed:
                    pass


async def _work(run_id: str, db_url: str) -> None:
    async with AsyncPostgresSaver.from_conn_string(db_url) as saver:
        assert isinstance(saver.conn, AsyncConnection)
        await _lock(saver.conn, "checkpoint tables")
        await saver.setup()
        await saver.conn.execute("select pg_advisory_unlock_all()")
        # Another process may still be working on this run, such as one that is being replaced.
        await _lock(saver.conn, run_id)

        try:
            async with asyncio.timeout(SHORT_S), connect(db_url) as conn:
                rows = await conn.execute(
                    "select r.request, r.status, r.created_at, r.session_id, "
                    f"{IS_MEMBER} from runs r join members m on m.id = r.owner_id "
                    "where r.id = %s for update of r",
                    [run_id],
                )
                row = await rows.fetchone()
                if row is None or row[1] != "running":
                    return
                if not row[4]:  # which is final, also when they are let in again right after
                    _not_listed.add(run_id)
                    return await _finish(conn, run_id, "failed", _ENDED_WHY)
                if await _finish_stopped(conn, run_id):
                    return  # a tool that was cut off must not be paid for after all
                if row[3] is None:
                    return await _finish(conn, run_id, "failed", _ENDED_WHY)
        except (Error, TimeoutError):
            if run_id in _not_listed:
                raise NotAllowed from None
            raise
        request = RunRequest.model_validate(row[0])
        left = row[2] + LONGEST_RUN - datetime.now(UTC)
        limit = asyncio.timeout(left.total_seconds())
        only_while(
            lambda: _still_allowed(run_id, db_url),
            lambda: _while_sending(run_id, db_url),
        )
        try:
            async with limit:
                await check_allowed()
                await _follow_steps(run_id, request, saver, db_url)
        except NotAllowed:
            await _refuse(run_id, db_url)
        except TimeoutError:
            if not limit.expired():
                raise
            async with asyncio.timeout(SHORT_S), connect(db_url) as conn:
                why = "The run took too long and was stopped. Start a new run to try again."
                await _finish(conn, run_id, "failed", why)


async def _still_allowed(run_id: str, db_url: str) -> None:
    """Whether the owner of the run may still use this. While nobody can tell, the run waits,
    spending nothing, until its hour is over."""
    while True:
        try:
            async with asyncio.timeout(A_CHECK_MAY_TAKE_S):
                return await _look(run_id, db_url)
        except NoOwner:
            raise NotAllowed from None
        except (HTTPException, TimeoutError):
            pass
        await asyncio.sleep(ASK_AGAIN_S)


@asynccontextmanager
async def _while_sending(run_id: str, db_url: str) -> AsyncIterator[None]:
    """The same check, with the owner's row in `members` locked first and until this ends. Whoever
    deletes or disables them needs that row. So either that is saved and this says no, or it waits.
    Whoever deletes them also needs the file, which stays locked when the connection to Postgres is
    lost."""
    while True:
        with ExitStack() as held:
            try:
                async with asyncio.timeout(A_CHECK_MAY_TAKE_S):
                    conn = await open_conn(db_url)
                    held.callback(conn.pgconn.finish)
                    found = await conn.execute(
                        "select person_of(m.issuer, m.subject) from members m "
                        "join runs r on r.owner_id = m.id where r.id = %s for share of m",
                        [run_id],
                    )
                    row = await found.fetchone()
                    if row is None:
                        raise NoOwner
                    held.enter_context(share_sending_lock(row[0]))
                    await _check_starter(conn, run_id)  # only now, so it sees what came before
            except NoOwner:
                raise NotAllowed from None
            except (HTTPException, TimeoutError):
                pass
            else:
                yield
                return
        await asyncio.sleep(ASK_AGAIN_S)


async def _look(run_id: str, db_url: str) -> None:
    async with connect(db_url) as conn:
        await conn.set_autocommit(True)
        await _check_starter(conn, run_id)


async def _check_starter(conn: Conn, run_id: str) -> None:
    """NoOwner when the owner of the run is out, which is final for the run. Any other 503 may pass:
    this database may not be used now, or someone else is active too."""
    found = await when_open(
        conn,
        f"select r.id, (select count(*) from members m where {IS_MEMBER}) from {_OWNED} "
        "where r.id = %(run_id)s and r.session_id is not null",
        run_id=run_id,
    )
    if not found:
        raise NoOwner
    if found[0][1] != 1:
        raise HTTPException(503, "There is more than one owner. Try again later.")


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
        async with asyncio.timeout(SHORT_S), connect(db_url) as conn:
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
        await check_allowed()  # waits here while nobody can tell, with no row locked
        async with connect(db_url) as conn:
            await conn.set_autocommit(True)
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
            ).model_dump_json()
            await conn.set_autocommit(False)
            await conn.execute(
                "insert into reports (id, run_id, report) values (%s, %s, %s)",
                [run_id, run_id, report],
            )
            await _finish(conn, run_id, "done")  # in the same transaction as the report
            try:
                await _check_starter(conn, run_id)
            except NoOwner:  # final, also when they are let in again right after
                raise NotAllowed from None
            except HTTPException:
                await conn.rollback()
            else:
                return  # which saves it
        await asyncio.sleep(ASK_AGAIN_S)


async def _finish_stopped(conn: Conn, run_id: str) -> bool:
    """False when nothing has stopped it. Only with the run's lock, so none of its calls is live."""
    if await ai.may_be_paid(conn, run_id):
        await _finish(conn, run_id, "failed")  # which says so
        return True
    rows = await conn.execute(
        "select event->>'message' from run_events "
        "where run_id = %s and event->>'message' in (%s, %s, %s)",
        [run_id, STOPPED, ENDED, SWITCHED_OFF],
    )
    why = {message for (message,) in await rows.fetchall()}
    if ENDED in why:
        await _finish(conn, run_id, "failed", _ENDED_WHY)
    elif SWITCHED_OFF in why:  # not `stopped_at_limit`, which tells them to compare fewer tools
        await _finish(conn, run_id, "failed", _SWITCHED_OFF_WHY)
    elif why:
        await _finish(conn, run_id, "stopped_at_limit")
    return bool(why)


async def _finish(conn: Conn, run_id: str, status: str, error: str | None = None) -> None:
    """The only end of a run that was worked on, all in the caller's transaction. After a call that
    may have been charged it is `failed`, whatever is asked for. Asked for `done`, it raises, so
    that the report is not saved."""
    ended = await conn.execute(
        "update runs set status = %s, error = %s, finished_at = now() "
        "where id = %s and status = 'running'",
        [status, error, run_id],
    )
    if not ended.rowcount:
        return
    unsure = await ai.end_run_calls(conn, run_id)
    await conn.execute("delete from run_inputs where run_id = %s", [run_id])
    if unsure:
        if status == "done":
            raise RuntimeError("A call of this run may have been charged, so it has no report")
        await conn.execute(
            "update runs set status = 'failed', error = %s where id = %s", [_MAY_HAVE_PAID, run_id]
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
