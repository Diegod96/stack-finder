"""Keeps AI calls under a limit: set money aside first, then record what the call cost."""

import asyncio
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from decimal import Decimal
from weakref import WeakKeyDictionary

from ..db import Conn
from ..shapes import SpendLimitReached

_SPENT = (
    "select coalesce(sum(coalesce(actual_usd, estimate_usd)), 0) from ai_calls where scope = %s"
)
# Tasks that share a connection also share its transaction, so they take turns.
_turns: WeakKeyDictionary[Conn, asyncio.Lock] = WeakKeyDictionary()


# Who the work is for may lose access while it goes on. Set for a run, and for all it starts.
_still_allowed: ContextVar[Callable[[], Awaitable[None]] | None] = ContextVar(
    "still_allowed", default=None
)


class NotAllowed(SpendLimitReached):
    """Raised before a call for someone whose sign-in is over. The call is not made."""


def only_while(still_allowed: Callable[[], Awaitable[None]]) -> None:
    """From now on in this task, ask this before each paid call. It raises NotAllowed for a no."""
    _still_allowed.set(still_allowed)


async def check_allowed() -> None:
    if still_allowed := _still_allowed.get():
        await still_allowed()


async def set_limit(conn: Conn, scope: str, limit_usd: Decimal) -> None:
    """Set the most this scope may spend. Call before any AI call in it."""
    async with _turns.setdefault(conn, asyncio.Lock()):
        await conn.execute(
            "insert into spend_limits (scope, limit_usd) values (%s, %s) "
            "on conflict (scope) do update set limit_usd = excluded.limit_usd",
            [scope, limit_usd],
        )
        await conn.commit()


async def spent(conn: Conn, scope: str) -> Decimal:
    """Actual cost where known, plus the full estimate for every other call."""
    row = await (await conn.execute(_SPENT, [scope])).fetchone()
    assert row
    return row[0]


async def set_aside(conn: Conn, scope: str, purpose: str, model: str, estimate_usd: Decimal) -> int:
    """Reserve a high estimate and return the call's id, or raise SpendLimitReached."""
    await check_allowed()
    async with _turns.setdefault(conn, asyncio.Lock()):
        await conn.commit()
        try:
            async with conn.transaction():
                # Everyone else spending in this scope waits here until we commit. It is an update,
                # not a lock, so a stricter isolation level fails instead of reading an old total.
                found = await conn.execute(
                    "update spend_limits set limit_usd = limit_usd where scope = %s "
                    "returning limit_usd",
                    [scope],
                )
                limit = await found.fetchone()
                if limit is None:
                    raise ValueError(f"set_limit was not called for {scope!r}")
                used = await spent(conn, scope)
                if used + estimate_usd > limit[0]:
                    raise SpendLimitReached(
                        f"{scope}: ${used:.4f} of ${limit[0]:.2f} is used, "
                        f"and the next call could cost ${estimate_usd:.4f}"
                    )
                added = await conn.execute(
                    "insert into ai_calls (scope, purpose, model, estimate_usd) "
                    "values (%s, %s, %s, %s) returning id",
                    [scope, purpose, model, estimate_usd],
                )
                call = await added.fetchone()
                assert call
        finally:
            await conn.commit()  # if another task opened the transaction, ours was only part of it
        return call[0]


async def record_cost(conn: Conn, call_id: int, actual_usd: Decimal) -> None:
    async with _turns.setdefault(conn, asyncio.Lock()):
        await conn.execute(
            "update ai_calls set actual_usd = %s where id = %s", [actual_usd, call_id]
        )
        await conn.commit()
