"""Keeps AI calls under a limit: set money aside first, then record what the call cost.

A call's row is also its attempt, so that after a crash the same work is not paid for twice. It
goes `reserved`, `dispatching` just before it is sent, then `answered`, `closed` or `unsure`
(migrations/0011). Rows are locked in this order: `runs`, `month_limits`, `spend_limits`,
`ai_calls`.
"""

import asyncio
from contextvars import ContextVar
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, NamedTuple
from weakref import WeakKeyDictionary

from psycopg.types.json import Json

from ..db import Conn
from ..permission import check_allowed
from ..shapes import SpendLimitReached

_SPENT = (
    "select coalesce(sum(coalesce(actual_usd, estimate_usd)), 0) from ai_calls where scope = %s"
)
# Tasks that share a connection also share its transaction, so they take turns.
_turns: WeakKeyDictionary[Conn, asyncio.Lock] = WeakKeyDictionary()

# One statement, so that a deletion that moves calls to `purged_charges` hides and doubles nothing.
_MONTH_SPENT = """
select coalesce((select sum(coalesce(actual_usd, estimate_usd)) from ai_calls
        where (scope like 'prices:%%') = %(prices)s
            and created_at >= date_trunc('month', now(), 'UTC')), 0)
    + coalesce((select sum(settled_usd + unresolved_usd) from purged_charges
        where not %(prices)s
            and day >= date_trunc('month', now() at time zone 'UTC')::date), 0)
"""


# Whoever puts a set here gets the id of each answer that is used, new or saved before.
answers_used: ContextVar[set[int] | None] = ContextVar("answers_used", default=None)


def _note_used(call_id: int) -> None:
    if (used := answers_used.get()) is not None:
        used.add(call_id)


class MayBePaid(Exception):
    """An AI call may have been charged, so it is not sent again. Not an AIError, as nothing that
    goes on without an answer may catch it."""


class TakenOver(Exception):
    """Someone else has this call, or the run is over. Nothing is changed or sent."""


class _NoRoomNow(SpendLimitReached, TakenOver):
    """`claim` found that a reserved call does not fit any more. Nothing was sent. It is also a
    TakenOver so that `ask` lets it through as it is, and settles nothing."""


class Saved(NamedTuple):
    """The answer of an attempt that was made before."""

    reply: dict[str, Any] | None
    failed: str | None


async def set_limit(conn: Conn, scope: str, limit_usd: Decimal) -> None:
    """Set the most this scope may spend. Call before any AI call in it. The caller commits."""
    await conn.execute(
        "insert into spend_limits (scope, limit_usd) values (%s, %s) "
        "on conflict (scope) do update set limit_usd = excluded.limit_usd",
        [scope, limit_usd],
    )


async def spent(conn: Conn, scope: str) -> Decimal:
    """Actual cost where known, plus the full estimate for every other call."""
    row = await (await conn.execute(_SPENT, [scope])).fetchone()
    assert row
    return row[0]


async def set_aside(conn: Conn, scope: str, purpose: str, model: str, estimate_usd: Decimal) -> int:
    """Reserve a high estimate and return the call's id, or raise SpendLimitReached.

    Make the call right after this, with `ask_before_sending` on its client.
    """
    call = await reserve(conn, scope, purpose, model, estimate_usd)
    assert isinstance(call, int)
    return call


async def reserve(
    conn: Conn,
    scope: str,
    purpose: str,
    model: str,
    estimate_usd: Decimal,
    attempt: str | None = None,
    digest: str | None = None,
) -> int | Saved:
    """`set_aside` for work that has a key. What was answered before is returned. Raises MayBePaid
    or TakenOver when it must not be sent. `claim` the id right before sending."""
    await check_allowed()  # so that nothing is reserved while this waits
    async with _turns.setdefault(conn, asyncio.Lock()):
        await conn.commit()
        try:
            async with conn.transaction():
                call = await _reserve(conn, scope, purpose, model, estimate_usd, attempt, digest)
        finally:
            await conn.commit()  # if another task opened the transaction, ours was only part of it
    if isinstance(call, Saved):
        return call
    try:
        await check_allowed()  # again, as our turn can take long to come
    except BaseException:
        await give_back(conn, call)
        raise
    return call


async def _reserve(
    conn: Conn,
    scope: str,
    purpose: str,
    model: str,
    estimate_usd: Decimal,
    attempt: str | None,
    digest: str | None,
) -> int | Saved:
    found = await conn.execute("select status from runs where id = %s for share", [scope])
    run = await found.fetchone()
    if run and run[0] != "running":
        raise TakenOver("The run is over")
    bucket = _bucket(scope)
    month = await _lock_month(conn, bucket)
    found = await conn.execute(
        "update spend_limits set limit_usd = limit_usd where scope = %s returning limit_usd",
        [scope],
    )
    limit = await found.fetchone()
    if limit is None:
        raise ValueError(f"set_limit was not called for {scope!r}")
    if run and await _any(conn, "scope = %s and state = 'unsure'", scope):
        raise MayBePaid("An earlier call of this run may have been charged")
    sent_as = "reserved" if attempt else "closed"
    if not run and bucket != "prices":
        attempt = None  # not a run's scope, so there is nothing to come back to
    if attempt:
        found = await conn.execute(
            "select id, state, digest, reply, failed from ai_calls "
            "where attempt = %s and state <> 'closed' for update",
            [attempt],
        )
        if old := await found.fetchone():
            id, state, sent, reply, failed = old
            if state in ("dispatching", "unsure"):
                raise MayBePaid("This call may have been charged")
            if state == "answered":
                if sent != digest:
                    raise RuntimeError("This call was made before with another request")
                _note_used(id)
                return Saved(reply, failed)
            # Nothing was sent for it, so this takes its place.
            await conn.execute("delete from ai_calls where id = %s", [id])
    # Only a new call gets this far. Once a run has said that it stops, it makes none, whichever of
    # its tools asks: the stronger model and the next questions too.
    if run and await _says_stopped(conn, scope):
        raise SpendLimitReached(f"{scope}: the run has stopped")
    used = await spent(conn, scope)
    if used + estimate_usd > limit[0]:
        raise SpendLimitReached(
            f"{scope}: ${used:.4f} of ${limit[0]:.2f} is used, "
            f"and the next call could cost ${estimate_usd:.4f}"
        )
    total = await _month_spent(conn, bucket)
    if total + estimate_usd > month:
        raise SpendLimitReached(
            f"{bucket}: ${total:.4f} of ${month:.2f} for this month is used, "
            f"and the next call could cost ${estimate_usd:.4f}"
        )
    added = await conn.execute(
        "insert into ai_calls (scope, purpose, model, estimate_usd, attempt, digest, state) "
        "values (%s, %s, %s, %s, %s, %s, %s) returning id",
        [scope, purpose, model, estimate_usd, attempt, digest, sent_as],
    )
    call = await added.fetchone()
    assert call
    return call[0]


async def _says_stopped(conn: Conn, run_id: str) -> bool:
    """What the run says when it stops begins with "Stopped: " (workflow/steps.py)."""
    found = await conn.execute(
        "select 1 from run_events where run_id = %s "
        "and event->>'message' like 'Stopped: %%' limit 1",
        [run_id],
    )
    return await found.fetchone() is not None


def _bucket(scope: str) -> str:
    return "prices" if scope.startswith("prices:") else "research"


async def _lock_month(conn: Conn, bucket: str) -> Decimal:
    """The month's limit as it is now. Everyone else who spends waits here until we commit. It is an
    update, not a lock, so a stricter isolation level fails instead of reading an old total."""
    found = await conn.execute(
        "update month_limits set limit_usd = limit_usd where bucket = %s returning limit_usd",
        [bucket],
    )
    month = await found.fetchone()
    if month is None:
        raise ValueError(f"month_limits has no row for {bucket!r}")
    return month[0]


async def _month_spent(conn: Conn, bucket: str) -> Decimal:
    found = await conn.execute(_MONTH_SPENT, {"prices": bucket == "prices"})
    total = await found.fetchone()
    assert total
    return total[0]


def _now() -> datetime:
    return datetime.now(UTC)


async def claim(conn: Conn, call_id: int) -> None:
    """Saved right before the first byte is sent. Only one can, and from then on it counts as paid.

    Since the money was set aside the month can have turned, its limit gone down, or the run said
    that it stops. Then nothing may be sent: the reservation is given back and SpendLimitReached is
    raised."""
    async with _turns.setdefault(conn, asyncio.Lock()):
        await conn.commit()
        try:
            async with conn.transaction():
                made_at, no_room = await _claim(conn, call_id)
        finally:
            await conn.commit()
    # All of that can wait too, so the clock comes last, with nothing between it and the first byte.
    now = _now()
    if not no_room and (now.year, now.month) != (made_at.year, made_at.month):
        await give_back(conn, call_id)
        no_room = "A new month began before the call was sent"
    if no_room:
        raise _NoRoomNow(no_room)


async def _claim(conn: Conn, call_id: int) -> tuple[datetime, str | None]:
    """When the money was set aside, and why the call does not fit now, if so."""
    found = await conn.execute("select scope from ai_calls where id = %s", [call_id])
    row = await found.fetchone()
    if row is None:
        raise TakenOver("Someone else has this call")
    scope: str = row[0]
    bucket = _bucket(scope)
    month = await _lock_month(conn, bucket)
    # The clock is read after the wait for the lock, which can be what took us past midnight.
    found = await conn.execute(
        "update ai_calls set state = 'dispatching' where id = %s and state = 'reserved' "
        "returning created_at, date_trunc('month', created_at, 'UTC') "
        "= date_trunc('month', clock_timestamp(), 'UTC')",
        [call_id],
    )
    claimed = await found.fetchone()
    if claimed is None:
        raise TakenOver("Someone else has this call")
    made_at, this_month = claimed
    why = None
    if not this_month or await _month_spent(conn, bucket) > month:
        why = f"{bucket}: the call does not fit this month's limit any more, and was not sent"
    elif await _says_stopped(conn, scope):
        why = f"{scope}: the run has stopped, and the call was not sent"
    if why:
        await conn.execute("delete from ai_calls where id = %s", [call_id])
    return made_at.astimezone(UTC), why


async def settle(
    conn: Conn,
    call_id: int,
    state: str,
    *,
    reply: dict[str, Any] | None = None,
    actual_usd: Decimal | None = None,
    failed: str | None = None,
) -> None:
    """How a call ended. TakenOver when it has ended otherwise by now, such as with its run: a late
    reply revives nothing. One that failed may have done so before it was claimed. One with an
    answer was claimed."""
    before = ["dispatching"]
    if failed is not None or state == "unsure":
        before.append("reserved")
    async with _turns.setdefault(conn, asyncio.Lock()):
        done = await conn.execute(
            "update ai_calls set state = %s, reply = %s, actual_usd = %s, failed = %s "
            "where id = %s and state = any(%s)",
            [state, None if reply is None else Json(reply), actual_usd, failed, call_id, before],
        )
        await conn.commit()
    if not done.rowcount:
        raise TakenOver("The call is over")
    if state == "answered":
        _note_used(call_id)


async def may_be_paid(conn: Conn, run_id: str) -> bool:
    """Only while nothing works on the run: a call that is being sent looks the same."""
    return await _any(conn, "scope = %s and state in ('dispatching', 'unsure')", run_id)


async def unsure_usd(conn: Conn, run_id: str) -> Decimal | None:
    """The estimates of the calls that may have been charged. None when there are none."""
    found = await conn.execute(
        "select sum(estimate_usd) from ai_calls where scope = %s and state = 'unsure'", [run_id]
    )
    row = await found.fetchone()
    assert row
    return row[0]


async def end_run_calls(conn: Conn, run_id: str) -> bool:
    """With the end of the run, in its transaction. True when a call may have been charged."""
    for query in (
        "update ai_calls set state = 'unsure' where scope = %s and state = 'dispatching'",
        "delete from ai_calls where scope = %s and state = 'reserved'",  # nobody can claim it now
        "update ai_calls set reply = null, "
        "state = case state when 'unsure' then state else 'closed' end where scope = %s",
    ):
        await conn.execute(query.encode(), [run_id])
    return await _any(conn, "scope = %s and state = 'unsure'", run_id)


async def close_price_calls(conn: Conn, calls: set[int]) -> None:
    """With the save of what a price check found, in its transaction. Only for the calls whose
    answers are in it."""
    await conn.execute(
        "update ai_calls set state = 'closed', reply = null "
        "where id = any(%s) and state = 'answered' and scope like 'prices:%%'",
        [list(calls)],
    )


async def _any(conn: Conn, which: str, value: str) -> bool:
    found = await conn.execute(f"select 1 from ai_calls where {which} limit 1".encode(), [value])
    return await found.fetchone() is not None


async def give_back(conn: Conn, call_id: int) -> None:
    """Only for a call of which nothing was sent, so it costs nothing."""
    async with _turns.setdefault(conn, asyncio.Lock()):
        await conn.execute("delete from ai_calls where id = %s", [call_id])
        await conn.commit()


async def record_cost(conn: Conn, call_id: int, actual_usd: Decimal) -> None:
    async with _turns.setdefault(conn, asyncio.Lock()):
        await conn.execute(
            "update ai_calls set actual_usd = %s where id = %s", [actual_usd, call_id]
        )
        await conn.commit()
