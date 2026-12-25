"""Postgres. `make` sets DATABASE_URL for this worktree."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.resources import files

import psycopg

Conn = psycopg.AsyncConnection


def database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not set. Run this through `make`.")
    return url


@asynccontextmanager
async def connect(url: str) -> AsyncIterator[Conn]:
    async with await psycopg.AsyncConnection.connect(url) as conn:
        yield conn


async def migrate(url: str) -> list[str]:
    """Apply new files from migrations/ in name order. Never edit one that is on main."""
    applied: list[str] = []
    async with connect(url) as conn:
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
    return applied
