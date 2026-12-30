"""Whose data it is, and how much may be asked. gate.py lets only our own Worker in, and who may see
the site at all is decided before that. All of it belongs to one owner: the only active member.
"""

import asyncio
import os
import time
from collections import deque
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import NamedTuple
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import HTTPException, Request

from .db import Conn, connect, database_url
from .suppression import IS_MEMBER, when_open

REQUESTS_PER_MINUTE = 120
IMPORTS_PER_DAY = 10
# Postgres takes about 100 connections. The page gets these, runs get theirs (workflow/runs.py), and
# what is left is for our own Worker, which never waits here.
CALLS_AT_ONCE = 16
A_TURN_MAY_TAKE_S = 5  # to come
A_TURN_LASTS_S = 15  # and then the call must be done with its connection


class NoOwner(HTTPException):
    """There is none, or more than one. Then nothing is shown, saved or paid for."""

    def __init__(self) -> None:
        super().__init__(503, "Stack Finder is closed for now. Try again later.")


class Settings(NamedTuple):
    internal_token: str
    origin: str


def settings() -> Settings | None:
    """None when anything is missing or malformed. Then every request is refused."""
    token, origin = (os.environ.get(n, "").strip() for n in ("API_INTERNAL_TOKEN", "APP_ORIGIN"))
    try:
        scheme, host, *_ = urlsplit(origin)
    except ValueError:
        return None
    if not token or scheme not in ("http", "https") or not host or origin != f"{scheme}://{host}":
        return None
    return Settings(token, origin)


def internal(request: Request) -> None:
    """For routes that only our own service may call, never for the page."""
    if request.scope.get("stack_finder.internal") is not True:
        raise HTTPException(401, "Not allowed")


# --- The owner ----------------------------------------------------------------

_turns = asyncio.Semaphore(CALLS_AT_ONCE)


async def take_turn() -> Callable[[], None]:
    """Before each connection for a request, and never while it has another. Call what this gives
    once, after that connection is closed. First come, first served, and 503 after a while. Look for
    the owner after this, as that can change during the wait."""
    try:
        async with asyncio.timeout(A_TURN_MAY_TAKE_S):
            await _turns.acquire()
    except TimeoutError:
        raise HTTPException(503, "Too much is asked at once. Try again.") from None
    return _turns.release


@asynccontextmanager
async def turn() -> AsyncIterator[None]:
    """503 also when it lasts too long, whatever Postgres is waiting for, so others get theirs."""
    release = await take_turn()
    try:
        async with asyncio.timeout(A_TURN_LASTS_S):
            yield
    except TimeoutError:
        raise HTTPException(503, "That took too long. Try again.") from None
    finally:
        release()


async def check_owner(owner_id: UUID | None = None) -> UUID:
    """For an answer that is ready at once. With `owner_id`, it must still be that one."""
    async with turn(), connect(database_url()) as conn:
        await conn.set_autocommit(True)
        found = await owner(conn)
        if owner_id is not None and found != owner_id:
            raise NoOwner
        return found


@asynccontextmanager
async def as_owner(*, writes: bool = False) -> AsyncIterator[tuple[Conn, UUID]]:
    """A connection and the owner id.

    The check is made again before anything is sent back, also a refusal that may tell something
    about what is theirs, because what is in between may have taken long. With `writes` it is all
    one transaction, and it is made before that is saved too. As saving can also take long, what
    was saved can still be refused, and must do no harm by then.
    """
    async with turn(), connect(database_url()) as conn:
        await conn.set_autocommit(True)  # so that leaving the connection waits for nothing
        owner_id = await owner(conn)

        async def check_again() -> None:
            if await owner(conn) != owner_id:
                raise NoOwner

        await conn.set_autocommit(not writes)
        try:
            yield conn, owner_id
        except HTTPException:
            await conn.rollback()
            await conn.set_autocommit(True)
            await check_again()
            raise
        if writes:
            await check_again()
            await conn.commit()
            await conn.set_autocommit(True)
        await check_again()


async def owner(conn: Conn) -> UUID:
    """The one way to anything that is saved. 503 also when this database may not be used."""
    found = await when_open(conn, f"select m.id from members m where {IS_MEMBER}")
    if len(found) != 1:
        raise NoOwner
    return found[0][0]


# --- Limits -------------------------------------------------------------------

# ponytail: in memory, so it holds for one process, which is all there is. A restart forgets it.
_recent = deque[float]()


def count_request() -> None:
    """Every request of the page counts, in all its tabs, before any work is done for it."""
    now = time.monotonic()
    while _recent and now - _recent[0] >= 60:
        _recent.popleft()
    if len(_recent) >= REQUESTS_PER_MINUTE:
        raise HTTPException(429, "Too many requests. Wait a minute and try again.")
    _recent.append(now)


async def count_import(conn: Conn, owner_id: UUID) -> None:
    """Reading a project counts whether or not it works, and is counted before it starts."""
    added = await conn.execute(
        "insert into imports (owner_id, day, used) "
        "values (%s, (now() at time zone 'utc')::date, 1) "
        "on conflict (owner_id, day) do update set used = imports.used + 1 "
        "where imports.used < %s returning used",
        [owner_id, IMPORTS_PER_DAY],
    )
    if await added.fetchone() is None:
        why = f"You can read {IMPORTS_PER_DAY} projects a day. Try again tomorrow."
        raise HTTPException(429, why)
