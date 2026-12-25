import asyncio
import os
import socket
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from stack_finder.db import Conn, database_url, migrate


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests may only reach this machine, and never see a real key."""
    for name in list(os.environ):
        if name.endswith("_API_KEY"):
            monkeypatch.delenv(name)
    real = socket.getaddrinfo

    def local_only(host: object, *args: object, **kwargs: object) -> object:
        if host not in ("localhost", "127.0.0.1", "::1", None):
            raise OSError(f"tests are offline: {host}")
        return real(host, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(socket, "getaddrinfo", local_only)


@contextmanager
def _database(*, copy_of: str | None = None) -> Iterator[str]:
    base = database_url()
    name = f"test_{uuid4().hex}"
    create = sql.SQL("create database {}").format(sql.Identifier(name))
    if copy_of:
        create += sql.SQL(" template {}").format(sql.Identifier(copy_of))
    with psycopg.connect(base, autocommit=True) as admin:
        admin.execute(create)
        try:
            yield name
        finally:
            admin.execute(sql.SQL("drop database {} with (force)").format(sql.Identifier(name)))


def _url(name: str) -> str:
    return make_conninfo(database_url(), dbname=name)


@pytest.fixture(scope="session")
def migrated() -> Iterator[str]:
    """Runs every migration on an empty database, once for each test process. Tests copy it."""
    with _database() as name:
        asyncio.run(migrate(_url(name)))
        yield name


@pytest.fixture
def db_url(migrated: str) -> Iterator[str]:
    """A database with empty tables, for this test only."""
    with _database(copy_of=migrated) as name:
        yield _url(name)


@pytest.fixture
async def db(db_url: str) -> AsyncIterator[Conn]:
    async with await psycopg.AsyncConnection.connect(db_url) as conn:
        yield conn
