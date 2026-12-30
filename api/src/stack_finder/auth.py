"""Who is asking, and what is theirs. `gate.py` calls `verify` before any route sees a request.

A member is asked about at Clerk and in our own table for every request. Only Clerk's yes is kept,
and for `YES_LASTS_S` at most.
"""

import asyncio
import logging
import os
import time
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from functools import lru_cache
from http.cookiejar import CookieJar, DefaultCookiePolicy
from math import inf
from re import fullmatch
from typing import Annotated, NamedTuple
from urllib.parse import urlsplit
from uuid import UUID

import httpx
import jwt
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key
from fastapi import Depends, HTTPException, Request

from .db import Conn, connect, database_url
from .suppression import IS_MEMBER, when_open

YES_LASTS_S = 10
CLERK_MAY_TAKE_S = 3
CHECKS_MAY_TAKE_S = 30  # all in a row, when each answer is too old or replaced by the time we look
REQUESTS_PER_MINUTE = 120
IMPORTS_PER_DAY = 10
# Postgres takes about 100 connections. People get these, runs get theirs (workflow/runs.py), and
# what is left is for our own Worker, which never waits here.
CALLS_AT_ONCE = 16
A_TURN_MAY_TAKE_S = 5  # to come
A_TURN_LASTS_S = 15  # and then the call must be done with its connection
AUDIENCE = "stack-finder"
LONGEST_TOKEN = 4096  # what a browser keeps in a cookie
SESSION_TOKEN = "cl_B7d4PD111AAA"  # what Clerk puts in the header of each, and of nothing else

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Principal:
    """A person whose sign-in was verified. Being one does not make them a member."""

    issuer: str
    subject: str
    session: str
    expires_at: float = inf  # of the token, in seconds. A run has no token, only the session


class Settings(NamedTuple):
    internal_token: str
    clerk_secret: str
    key: RSAPublicKey
    issuer: str
    origin: str


def settings() -> Settings | None:
    """None when anything is missing or malformed. Then every request is refused."""
    return _read(
        *(
            os.environ.get(name, "").strip()
            for name in (
                "API_INTERNAL_TOKEN",
                "CLERK_SECRET_KEY",
                "CLERK_JWT_KEY",
                "CLERK_ISSUER",
                "CLERK_AUDIENCE",
                "APP_ORIGIN",
            )
        )
    )


@lru_cache(maxsize=1)
def _read(
    token: str, secret: str, pem: str, issuer: str, audience: str, origin: str
) -> Settings | None:
    if not all((token, secret, pem, issuer, origin)) or audience != AUDIENCE:
        return None
    try:
        key = load_pem_public_key(pem.replace("\\n", "\n").encode())
        scheme, host, *_ = urlsplit(origin)
    except (ValueError, UnsupportedAlgorithm):
        return None
    if not isinstance(key, RSAPublicKey) or key.key_size < 2048:
        return None
    if scheme not in ("http", "https") or not host or origin != f"{scheme}://{host}":
        return None
    return Settings(token, secret, key, issuer, origin)


def verify(token: str) -> Principal | None:
    """The person a Clerk session token was made for, or None for anything else."""
    ours = settings()
    if ours is None or len(token) > LONGEST_TOKEN:
        return None
    try:
        found = jwt.decode_complete(
            token,
            ours.key,
            algorithms=["RS256"],
            issuer=ours.issuer,
            audience=AUDIENCE,
            options={
                "require": ["exp", "iat", "nbf", "iss", "aud", "sub", "sid", "azp", "v"],
                "strict_aud": True,
            },
        )
    except (jwt.PyJWTError, ValueError, RecursionError):
        return None
    header, claims = found["header"], found["payload"]
    # Clerk signs other tokens with the same key, so what kind it is matters too.
    other_type = any(
        name in claims and claims[name] not in ("session", "session_token")
        for name in ("typ", "type", "token_type", "token_use")
    )
    # The library also takes "1" and true for a date, and knows one thing that `crit` can ask for.
    odd = "crit" in header or any(
        type(claims[name]) not in (int, float) for name in ("exp", "nbf", "iat")
    )
    if (
        header.get("typ") != "JWT"
        or header.get("cat") != SESSION_TOKEN
        or other_type
        or odd
        or claims["v"] != 2
        or "act" in claims  # someone else signed in as them
        or claims.get("sts", "active") != "active"
        or claims["azp"] != ours.origin
        or not _is_id("user", claims["sub"])
        or not _is_id("sess", claims["sid"])
    ):
        return None
    who = Principal(ours.issuer, claims["sub"], claims["sid"], int(claims["exp"]))
    return who if time.time() < who.expires_at else None


def _is_id(kind: str, value: object) -> bool:
    return isinstance(value, str) and bool(fullmatch(rf"{kind}_[A-Za-z0-9_]+", value))


# --- Is the sign-in still good? -----------------------------------------------

type _Session = tuple[str, str, str]  # issuer, subject, session


class Yes(NamedTuple):
    """One answer of Clerk. Compare with `is`, as another can have the same times."""

    asked: float  # when we did
    ends: float  # the token that we asked for


transport: httpx.AsyncBaseTransport | None = None  # tests put a stand-in for Clerk here
_http: httpx.AsyncClient | None = None
_yes: dict[_Session, Yes] = {}
_asking: dict[_Session, asyncio.Task[None]] = {}


def _clerk() -> httpx.AsyncClient:
    """One for all questions, as setting up a safe connection takes longer than asking. Only for
    Clerk. It keeps no cookies and follows no redirects, so no answer changes the next question."""
    global _http
    if _http is None:
        _http = httpx.AsyncClient(
            transport=transport,
            trust_env=False,
            cookies=CookieJar(DefaultCookiePolicy(allowed_domains=[])),
            # A page asks every ten seconds or so, and httpx would hang up after five.
            limits=httpx.Limits(
                max_connections=100, max_keepalive_connections=20, keepalive_expiry=60
            ),
        )
    return _http


async def close_clerk() -> None:
    global _http
    http, _http = _http, None
    if http:
        await http.aclose()


async def check_session(who: Principal, *, fresh: bool = False) -> None:
    """401 when the session or the token is over, 503 when Clerk cannot say. Requests that arrive
    together share one question. `fresh` never takes an earlier answer."""
    if last_yes(who) and not fresh:
        return
    key = who.issuer, who.subject, who.session
    task = _asking.get(key)
    if task is None:
        task = _asking[key] = asyncio.create_task(_ask_clerk(key, who.expires_at))
        task.add_done_callback(lambda done: _answered(key, done))
    await asyncio.shield(task)  # one that gives up does not take the answer from the others
    _check_token(who)  # again, as it can end while we wait


def _answered(key: _Session, done: asyncio.Task[None]) -> None:
    del _asking[key]
    if not done.cancelled():
        done.exception()  # or Python logs it when everyone who asked has given up


def last_yes(who: Principal) -> Yes | None:
    """Clerk's last yes if it still counts, at once and without asking. 401 when the token is
    over. Someone else's newer question takes the yes away until it is answered."""
    _check_token(who)
    yes = _yes.get((who.issuer, who.subject, who.session))
    if yes and time.monotonic() - yes.asked < YES_LASTS_S and time.time() < yes.ends:
        return yes
    return None


async def check_access[T](
    who: Principal, member: Callable[[], Awaitable[T]], *, fresh: bool = False
) -> T:
    """Both the session and the membership are good now, not each at its own moment. `member` looks
    it up, and raises when it is over. 503 when that cannot be said in time.

    The yes from before the look must still be there after it. A newer one says nothing about a
    membership that was read earlier. Save, send or pay right after this, with nothing in between
    that can wait.
    """
    # Not a number of tries: many calls at once can each replace the yes that another one looks at.
    try:
        async with asyncio.timeout(CHECKS_MAY_TAKE_S):
            while True:
                await check_session(who, fresh=fresh)
                fresh = False  # what comes after this is newer
                yes = last_yes(who)
                found = await member()  # after Clerk, which can take long. But so can this
                if yes and last_yes(who) is yes:
                    return found
    except TimeoutError:
        raise HTTPException(503, "Your sign-in could not be checked. Try again.") from None


def _check_token(who: Principal) -> None:
    if time.time() >= who.expires_at:
        raise HTTPException(401, "Sign in again")


async def _ask_clerk(key: _Session, ends: float) -> None:
    started = time.monotonic()
    _yes.pop(key, None)
    _, subject, session = key
    ours = settings()
    unknown = HTTPException(503, "Your sign-in could not be checked. Try again.")
    if ours is None:
        raise unknown
    try:
        async with asyncio.timeout(CLERK_MAY_TAKE_S):
            reply = await _clerk().get(
                f"https://api.clerk.com/v1/sessions/{session}",
                headers={"authorization": f"Bearer {ours.clerk_secret}"},
            )
        told = None  # there is no such session
        if reply.status_code != 404:
            if reply.status_code != 200:
                raise ValueError
            found = reply.json()
            told = found["id"], found["user_id"], found["status"]
    except (httpx.HTTPError, TimeoutError, ValueError, KeyError, TypeError):
        log.warning("Clerk could not say whether a session is active")
        raise unknown from None
    if told != (session, subject, "active"):
        raise HTTPException(401, "Sign in again")
    _yes[key] = Yes(started, ends)


# --- Members ------------------------------------------------------------------


def signed_in(request: Request) -> Principal:
    who = request.scope.get("stack_finder.who")
    if not isinstance(who, Principal):
        raise HTTPException(401, "Sign in first")
    return who


def internal(request: Request) -> None:
    """For routes that only our own service may call, never for a person."""
    if request.scope.get("stack_finder.internal") is not True:
        raise HTTPException(401, "Not allowed")


SignedIn = Annotated[Principal, Depends(signed_in)]

_turns = asyncio.Semaphore(CALLS_AT_ONCE)


async def take_turn() -> Callable[[], None]:
    """Before each connection for a person's request, and never while they have another. Call what
    this gives once, after that connection is closed. First come, first served, and 503 after a
    while. Check them after this, as access can end during the wait."""
    try:
        async with asyncio.timeout(A_TURN_MAY_TAKE_S):
            await _turns.acquire()
    except TimeoutError:
        raise HTTPException(503, "Too many people are asking. Try again.") from None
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


async def check_member(who: Principal, *, fresh: bool = False) -> None:
    """For an answer that is ready at once. 403 for a stranger or a former member."""

    async def look() -> None:
        async with turn(), connect(database_url()) as conn:
            await conn.set_autocommit(True)
            await owner(conn, who)

    await check_access(who, look, fresh=fresh)


@asynccontextmanager
async def as_member(
    who: Principal, *, fresh: bool = False, writes: bool = False
) -> AsyncIterator[tuple[Conn, UUID]]:
    """A connection and the owner id. 403 for a stranger or a former member.

    Both checks are made again before anything is sent back, also a refusal that may tell something
    about what is theirs, because what is in between may have taken long. With `writes` it is all
    one transaction, and they are made before it is saved too. As saving can also take long, what
    was saved can still be refused, and must do no harm by then.
    """
    await check_session(who, fresh=fresh)  # before there is a connection
    async with turn(), connect(database_url()) as conn:
        await conn.set_autocommit(True)  # so that leaving the connection waits for nothing
        owner_id = await check_access(who, lambda: owner(conn, who))

        async def check_again() -> None:
            if await check_access(who, lambda: owner(conn, who)) != owner_id:
                raise HTTPException(403, "You are not a member")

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


async def owner(conn: Conn, who: Principal) -> UUID:
    """The one way in for a person. 503 when this database may not be used."""
    found = await when_open(
        conn,
        "select m.id from members m "
        f"where m.issuer = %(issuer)s and m.subject = %(subject)s and {IS_MEMBER}",
        issuer=who.issuer,
        subject=who.subject,
    )
    if not found:
        raise HTTPException(403, "You are not a member")
    return found[0][0]


# --- Limits -------------------------------------------------------------------

# ponytail: in memory, so it holds for one process, which is all there is. A restart forgets it.
_recent: dict[tuple[str, str], deque[float]] = {}


def count_request(who: Principal) -> None:
    """Every request of a person counts, in all their tabs, before any work is done for it."""
    now = time.monotonic()
    person = who.issuer, who.subject
    times = _recent.setdefault(person, deque())
    while times and now - times[0] >= 60:
        times.popleft()
    if len(times) >= REQUESTS_PER_MINUTE:
        raise HTTPException(429, "Too many requests. Wait a minute and try again.")
    times.append(now)


def forget_old() -> None:
    """Of those who stopped asking nothing stays here, also when they are no longer a member."""
    now = time.monotonic()
    for key in [key for key, yes in _yes.items() if now - yes.asked >= YES_LASTS_S]:
        del _yes[key]
    for person in [person for person, times in _recent.items() if now - times[-1] >= 60]:
        del _recent[person]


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
