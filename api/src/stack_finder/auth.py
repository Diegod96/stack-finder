"""Who is asking, and what is theirs. Nobody is signed in yet, so only `FIXED` in app.py is open."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException

from .db import Conn, connect, database_url


@dataclass(frozen=True)
class Principal:
    """A person whose sign-in was verified. Being one does not make them a member."""

    issuer: str
    subject: str


def identity() -> Principal | None:
    """None until sign-in is built. Tests replace this function in their own process. It must never
    believe a header, a setting or a request that says who someone is without proof."""
    return None


def signed_in(who: Annotated[Principal | None, Depends(identity)]) -> Principal:
    if who is None:
        raise HTTPException(401, "Sign in first")
    return who


def internal() -> None:
    """For routes that only our own service may call. Refuses everyone until it can prove itself."""
    raise HTTPException(401, "Not allowed")


Anyone = Annotated[Principal | None, Depends(identity)]
SignedIn = Annotated[Principal, Depends(signed_in)]


@asynccontextmanager
async def as_member(who: Principal) -> AsyncIterator[tuple[Conn, UUID]]:
    """A connection and the owner id, looked up each time. 403 for a stranger or a former member."""
    async with connect(database_url()) as conn:
        found = await conn.execute(
            "select id from members where issuer = %s and subject = %s and disabled_at is null",
            [who.issuer, who.subject],
        )
        row = await found.fetchone()
        if row is None:
            raise HTTPException(403, "You are not a member")
        yield conn, row[0]
