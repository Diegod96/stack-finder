"""Postgres. `make` sets DATABASE_URL for this worktree."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.resources import files

import psycopg
from psycopg.errors import ConnectionTimeout, LockNotAvailable

Conn = psycopg.AsyncConnection
# For connecting, or for one short thing that nobody else should have to wait for. Cancelling what
# Postgres does not answer can take psycopg another ten.
SHORT_S = 5
LOCK_MAY_TAKE_S = 10  # for each lock that a migration waits for


def database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not set. Run this through `make`.")
    return url


async def open_conn(url: str) -> Conn:
    """A TimeoutError when it takes too long, like everything else that has a deadline."""
    try:
        return await psycopg.AsyncConnection.connect(url, connect_timeout=SHORT_S)
    except ConnectionTimeout:
        raise TimeoutError("Postgres did not answer") from None


@asynccontextmanager
async def connect(url: str) -> AsyncIterator[Conn]:
    """Saved when all went well. Otherwise closing it undoes the rest, without waiting for that."""
    conn = await open_conn(url)
    try:
        yield conn
        if not conn.closed:
            await conn.commit()
    finally:
        await conn.close()


async def migrate(url: str) -> list[str]:
    """Apply new files from migrations/ in name order. Never edit one that is on main."""
    applied: list[str] = []
    try:
        async with connect(url) as conn:
            # Else it could hold some tables while it waits for another, and block every reader.
            await conn.execute(f"set local lock_timeout = '{LOCK_MAY_TAKE_S}s'".encode())
            await conn.execute("select pg_advisory_xact_lock(7203)")
            await conn.execute(
                "create table if not exists migrations "
                "(name text primary key, applied_at timestamptz not null default now())"
            )
            rows = await (await conn.execute("select name from migrations")).fetchall()
            done = {row[0] for row in rows}
            folder = files("stack_finder") / "migrations"
            for file in sorted(folder.iterdir(), key=lambda f: f.name):
                if file.name.endswith(".sql") and file.name not in done:
                    await conn.execute(file.read_bytes())
                    await conn.execute("insert into migrations (name) values (%s)", [file.name])
                    applied.append(file.name)
    except LockNotAvailable:
        raise TimeoutError(
            "Something else uses the database, so nothing was changed. Stop it and run this again"
        ) from None
    return applied
