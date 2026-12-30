import asyncio
import os
import socket
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from importlib.resources import files
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb

from stack_finder import auth, hints, workflow
from stack_finder.db import Conn, database_url, migrate
from stack_finder.shapes import Project, Run, RunRequest
from stack_finder.suppression import IDENTITY, Ledger
from stack_finder.workflow import runs

from .people import A_ID, B_ID, C_ID, A, B, C, Clerk, settings


@pytest.fixture(autouse=True)
def clerk(monkeypatch: pytest.MonkeyPatch) -> Iterator[Clerk]:
    """Signing in works, offline. Nothing is remembered from another test, and every turn that was
    taken is given back once."""
    for name, value in settings().items():
        monkeypatch.setenv(name, value)
    clerk = Clerk()
    monkeypatch.setattr(auth, "transport", clerk.transport)
    monkeypatch.setattr(auth, "_http", None)
    for name in ("_yes", "_asking", "_recent"):
        monkeypatch.setattr(auth, name, {})
    for name in ("_tabs", "_batches"):
        monkeypatch.setattr(hints, name, {})
    # Each test has its own event loop, and these stay with the first one that waits.
    calls, works = asyncio.Semaphore(auth.CALLS_AT_ONCE), asyncio.Semaphore(runs.RUNS_AT_ONCE)
    monkeypatch.setattr(auth, "_turns", calls)
    monkeypatch.setattr(runs, "_turns", works)
    monkeypatch.setattr(runs, "_again", asyncio.Lock())
    yield clerk
    assert (calls._value, works._value) == (auth.CALLS_AT_ONCE, runs.RUNS_AT_ONCE)


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    go_offline(monkeypatch)


def go_offline(monkeypatch: pytest.MonkeyPatch) -> None:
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
def own_database(*, copy_of: str | None = None) -> Iterator[str]:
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


def url_of(name: str) -> str:
    return make_conninfo(database_url(), dbname=name)


@pytest.fixture(scope="session")
def migrated() -> Iterator[str]:
    """Runs every migration on an empty database, once for each test process. Tests copy it."""
    with own_database() as name:
        asyncio.run(migrate(url_of(name)))
        add_people(url_of(name))
        yield name


def add_people(url: str) -> None:
    with psycopg.connect(url) as conn:
        for id, who in ((A_ID, A), (B_ID, B), (C_ID, C)):
            conn.execute(
                "insert into members (id, issuer, subject, disabled_at) "
                "values (%s, %s, %s, case when %s then now() end)",
                [id, who.issuer, who.subject, who == C],
            )


def make_ledger(url: str, path: Path) -> None:
    """An empty one that knows this database, which `deletion new` only makes before any member."""
    with psycopg.connect(url) as conn:
        row = conn.execute(f"select {IDENTITY}".encode()).fetchone()
    assert row
    path.touch(0o600)
    path.write_text(Ledger(databases=[row[0]]).model_dump_json())


@pytest.fixture
def ledger(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "ledger.json"
    monkeypatch.setenv("DELETION_LEDGER", str(path))
    return path


@pytest.fixture
def old_url(ledger: Path) -> Iterator[str]:
    """A database from before anything had an owner, for tests that then migrate it."""
    with own_database() as name:
        with psycopg.connect(url_of(name)) as conn:
            conn.execute("create table migrations (name text primary key, applied_at timestamptz)")
            for file in sorted((files("stack_finder") / "migrations").iterdir(), key=str):
                if file.name < "0005":
                    conn.execute(file.read_bytes())
                    conn.execute("insert into migrations values (%s, now())", [file.name])
        make_ledger(url_of(name), ledger)
        yield url_of(name)


@pytest.fixture
def db_url(migrated: str, ledger: Path) -> Iterator[str]:
    """A database with empty tables, for this test only."""
    with own_database(copy_of=migrated) as name:
        make_ledger(url_of(name), ledger)
        yield url_of(name)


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


async def save_run(conn: Conn, request: RunRequest, owner_id: UUID = A_ID) -> Run:
    """With a start key that nothing else has."""
    run = await workflow.save_run(
        conn, request, owner_id=owner_id, key=str(uuid4()), digest="0" * 64
    )
    assert run
    return run


async def start(conn: Conn, request: RunRequest, *, db_url: str) -> Run:
    """A's project, and a run for it."""
    await save_project(conn, request.project)
    run = await save_run(conn, request)
    await conn.commit()
    await workflow.start_run(run.id, db_url, A)
    return run
