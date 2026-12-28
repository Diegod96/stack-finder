import asyncio
import os
import socket
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import contextmanager
from importlib.resources import files
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb

from stack_finder import workflow
from stack_finder.app import app
from stack_finder.auth import Principal, identity
from stack_finder.db import Conn, database_url, migrate
from stack_finder.shapes import Project, Run, RunRequest

# Made-up people. A and B are members, C no longer is, and nobody has heard of the stranger.
ISSUER = "https://clerk.test.invalid"
A, B, C, STRANGER = (Principal(ISSUER, f"user_{name}") for name in ("a", "b", "c", "stranger"))
A_ID, B_ID, C_ID = (UUID(int=n) for n in (0xA, 0xB, 0xC))
ActAs = Callable[[Principal | None], None]


@pytest.fixture
def act_as(monkeypatch: pytest.MonkeyPatch) -> ActAs:
    """Who the next requests are from. The only way to be someone, and only in this process."""
    return lambda who: monkeypatch.setitem(app.dependency_overrides, identity, lambda: who)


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
        with psycopg.connect(_url(name)) as conn:
            for id, who in ((A_ID, A), (B_ID, B), (C_ID, C)):
                conn.execute(
                    "insert into members (id, issuer, subject, disabled_at) "
                    "values (%s, %s, %s, case when %s then now() end)",
                    [id, who.issuer, who.subject, who == C],
                )
        yield name


@pytest.fixture
def old_url() -> Iterator[str]:
    """A database from before anything had an owner, for tests that then migrate it."""
    with _database() as name:
        with psycopg.connect(_url(name)) as conn:
            conn.execute("create table migrations (name text primary key, applied_at timestamptz)")
            for file in sorted((files("stack_finder") / "migrations").iterdir(), key=str):
                if file.name < "0005":
                    conn.execute(file.read_bytes())
                    conn.execute("insert into migrations values (%s, now())", [file.name])
        yield _url(name)


@pytest.fixture
def db_url(migrated: str) -> Iterator[str]:
    """A database with empty tables, for this test only."""
    with _database(copy_of=migrated) as name:
        yield _url(name)


@pytest.fixture
async def db(db_url: str) -> AsyncIterator[Conn]:
    async with await psycopg.AsyncConnection.connect(db_url) as conn:
        yield conn


async def save_project(conn: Conn, project: Project, owner_id: UUID = A_ID) -> None:
    await conn.execute(
        "insert into projects (id, project, owner_id) values (%s, %s, %s) on conflict do nothing",
        [project.id, Jsonb(project.model_dump(mode="json")), owner_id],
    )
    await conn.commit()


async def start(conn: Conn, request: RunRequest, *, db_url: str) -> Run:
    """A's project, and a run for it."""
    await save_project(conn, request.project)
    return await workflow.start_run(conn, request, owner_id=A_ID, db_url=db_url)
