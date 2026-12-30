"""One member and all that is theirs is deleted while the API runs, and stays deleted in a backup.

The command runs as it does for an operator, in a process of its own, unless a test cuts it off.
"""

# ruff: noqa: ASYNC240  a small file on this disk, and nothing else has to go on meanwhile
# ruff: noqa: ASYNC109  the network in place of which `Wire` stands takes these

import asyncio
import json
import os
import signal
import sys
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpcore2
import httpx
import psycopg
import pytest
from fastapi import HTTPException
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from stack_finder import app as app_module
from stack_finder import auth, deletion, hints, projects, suppression, workflow
from stack_finder.ai import claude, spending
from stack_finder.db import Conn, connect, migrate
from stack_finder.deletion import OF_A_MEMBER, OF_A_RUN, Disputed, Member, NotFinished, Refused
from stack_finder.shapes import ProjectSource, SpendLimitReached
from stack_finder.suppression import Deletion, Ledger, read_ledger
from stack_finder.workflow import runs
from stack_finder.workflow.steps import STOPPED

from .ai.conftest import message
from .conftest import make_ledger, own_database, save_project, save_run, url_of
from .people import A_ID, B_ID, A, B, C, Person, only, our_worker, the_page
from .test_access import DESCRIPTION, SIZE, Clock, calls, clock, statuses, until
from .workflow.conftest import COST, OLD_REPORTS, World, body, product, request, world, yes

__all__ = ["clock", "world"]  # fixtures

THEIRS = "MARKER-OF-A"
OTHERS = "MARKER-OF-B"
WHO_A = {"owner_id": str(A_ID), "issuer": A.issuer, "subject": A.subject}
# About vendors or this app, never about a person or their project.
SHARED = {
    *("page_cache", "plan_versions", "source_checks", "stories_cache", "not_stated"),
    *("migrations", "checkpoint_migrations", "month_limits"),
}
KEPT = {"deletions", "purged_charges"}


@pytest.fixture(autouse=True)
def database(db_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", db_url)


IMPATIENT = """
from stack_finder import __main__, deletion
deletion.A_LOCK_MAY_TAKE_S = deletion.RUNS_MAY_TAKE_S = 0.5
__main__.main()
"""


async def command(
    url: str, name: str, said: object = None, *, impatient: bool = False, stop: Any = None
) -> tuple[int, dict[str, Any]]:
    """The real one. It is given nothing that it does not need, and says nothing about anyone.
    Someone presses Ctrl-C when `stop` is over."""
    env = {n: os.environ[n] for n in ("PATH", "HOME", "DELETION_LEDGER") if n in os.environ}
    if not url:
        env["DATABASE_URL"] = os.environ["DATABASE_URL"]
    process = await asyncio.create_subprocess_exec(
        *(sys.executable, *(("-c", IMPATIENT) if impatient else ("-m", "stack_finder"))),
        *("deletion", name),
        env=env | {"DELETION_DATABASE_URL": url},
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    told = said if isinstance(said, str) else json.dumps(said)
    async with asyncio.timeout(60):
        talking = asyncio.create_task(process.communicate(told.encode()))
        if stop:
            await stop
            process.send_signal(signal.SIGINT)
        out, err = await talking
    assert not err, err.decode()
    assert process.returncode is not None
    text = out.decode()
    for private in (THEIRS, OTHERS, "user_", "sess_", str(A_ID), url, os.environ["HOME"]):
        assert not private or private not in text
    return process.returncode, json.loads(text)


async def delete_a(url: str) -> dict[str, Any]:
    code, said = await command(url, "delete", WHO_A)
    assert code == 2 and said["did"] == "nothing yet"
    code, said = await command(url, "delete", WHO_A | {"code": said["code"]})
    assert code == 0 and said["did"] == "deleted", said
    return said


async def delete_here(url: str) -> dict[str, Any]:
    """In this process, so that a test can cut it off. Goes on with one that was."""
    said = await deletion.delete(url, Member.model_validate(WHO_A))
    if "code" in said:
        said = await deletion.delete(url, Member.model_validate(WHO_A | {"code": said["code"]}))
    return said


def rows(url: str) -> dict[str, list[str]]:
    """Every row of every table, as text."""
    with psycopg.connect(url) as conn:
        names = conn.execute("select relname from pg_stat_user_tables order by 1").fetchall()
        return {
            name: [
                row
                for (row,) in conn.execute(
                    sql.SQL("select t::text from {} t order by 1").format(sql.Identifier(name))
                )
            ]
            for (name,) in names
        }


def spent_in_all(url: str) -> Decimal:
    with psycopg.connect(url) as conn:
        row = conn.execute(
            "select (select coalesce(sum(coalesce(actual_usd, estimate_usd)), 0) from ai_calls)"
            " + (select coalesce(sum(settled_usd + unresolved_usd), 0) from purged_charges)"
        ).fetchone()
    assert row
    return row[0]


def alter(url: str, query: str, *values: object) -> None:
    with psycopg.connect(url) as conn:
        conn.execute(query.encode(), values)


async def start_for(url: str, owner_id: UUID, project_id: str, says: str) -> str:
    asks = request()
    asks.project.id, asks.project.name = project_id, says
    async with connect(url) as conn:
        await save_project(conn, asks.project, owner_id)
        run = await save_run(conn, asks, owner_id)
    assert await workflow.start_run(run.id, url)
    return run.id


async def until_there(url: str, query: str, *values: object) -> None:
    """On one connection, as a new one for each look would use up this machine's ports."""
    async with connect(url) as conn, asyncio.timeout(20):
        await conn.set_autocommit(True)
        while not (await conn.execute(query.encode(), values)).rowcount:  # noqa: ASYNC110
            await asyncio.sleep(0.01)


async def until_fenced(url: str) -> None:
    await until_there(url, "select from deletions")


async def until_ended(url: str, *ids: str) -> None:
    going = "select from runs where id = any(%s) and status = 'running'"
    await until_there(url, f"select where not exists ({going})", [*ids])
    await until(lambda: not any(id in runs._tasks for id in ids))  # pyright: ignore[reportPrivateUsage]


async def fill(url: str) -> tuple[str, str]:
    """A and B, who was the owner before, each have a finished run. A also has one that was cut off
    with a cost that nobody knows, and claims. Beside them is what has no owner, and what everyone
    shares."""
    a = await start_for(url, A_ID, "p-a", THEIRS)
    await until_ended(url, a)
    only(url, B)
    b = await start_for(url, B_ID, "p-b", OTHERS)
    await until_ended(url, b)
    only(url, A)
    with psycopg.connect(url) as conn:
        conn.execute(
            "insert into runs (id, request, status, owner_id, project_id, session_id, accepted_at) "
            "select 'cut-off', request, 'running', owner_id, project_id, session_id, now() "
            "from runs where id = %s",
            [a],
        )
        conn.execute("""
            insert into spend_limits values ('cut-off', 0.5), ('prices:2026-01-01', 1);
            insert into ai_calls (scope, purpose, model, estimate_usd, actual_usd, created_at)
            values ('cut-off', 'facts:alpha', 'fake', 0.07, null, '2026-01-02 23:59+00'),
                ('cut-off', 'facts:beta', 'fake', 0.03, 0.01, '2026-01-02 12:00+00'),
                ('prices:2026-01-01', 'prices', 'fake', 0.03, 0.02, '2026-01-01');
            insert into run_events values ('cut-off', 1, '{"message": "MARKER-OF-A"}');
            insert into run_inputs values ('cut-off', 'alpha', '{"text": "MARKER-OF-A"}');
            insert into checkpoint_blobs values ('cut-off', '', 'c', '1', 'null', 'MARKER-OF-A');
            insert into page_cache (url, settings, page, fetched_at)
                values ('https://vendor.example', '{}', '{}', now());
            -- From before anything had an owner.
            alter table projects disable trigger user;
            alter table runs disable trigger user;
            alter table projects drop constraint has_an_owner;
            alter table runs drop constraint has_an_owner;
            alter table reports drop constraint belongs_to_its_run;
            insert into projects (id, project) values ('old', '{"id": "old"}');
            insert into runs (id, request, status) values ('old', '{}', 'done');
            insert into reports values ('old', 'old', '{}'), ('detached', null, '{}');
            insert into checkpoint_blobs values ('nobody', '', 'c', '1', 'null', 'x');
            alter table projects enable trigger user;
            alter table runs enable trigger user;
            alter table projects add constraint has_an_owner check (owner_id is not null) not valid;
            alter table runs add constraint has_an_owner check (owner_id is not null) not valid;
            alter table reports add constraint belongs_to_its_run
                check (run_id is not distinct from id) not valid;
        """)
        conn.execute(  # both runs of A have calls of each kind on one day
            "insert into ai_calls (scope, purpose, model, estimate_usd, actual_usd, created_at) "
            "values (%(a)s, 'facts:alpha', 'fake', 0.05, null, '2026-01-02 12:00+00'), "
            "(%(a)s, 'facts:beta', 'fake', 0.03, 0.02, '2026-01-02 12:00+00')",
            {"a": a},
        )
        for item, id, owner in (("projects", "old", A_ID), ("runs", "old", B_ID)):
            conn.execute(
                "insert into legacy_claims (item, id, owner_id, proof, approved_by) "
                "values (%s, %s, %s, %s, 'someone')",
                [item, id, owner, THEIRS if owner == A_ID else OTHERS],
            )
        for owner in (A_ID, B_ID):
            conn.execute("insert into imports values (%s, '2026-01-01', 3)", [owner])
    return a, b


def names_a(url: str, *run_ids: str) -> list[str]:
    """The tables in which anything of A is left."""
    private = (THEIRS, A.subject, str(A_ID), "p-a", "cut-off", *run_ids)
    # Bytes are shown as hex.
    private += tuple(p.encode().hex() for p in private)
    return [t for t, all in rows(url).items() if any(p in row for row in all for p in private)]


@contextmanager
def owned_by(who: Person) -> Iterator[None]:
    """For a moment they are the only owner, unless they were deleted. Then every row is as it was.
    Not while a run of someone else is at work, as that would end."""
    url = os.environ["DATABASE_URL"]
    with psycopg.connect(url) as conn:
        was = conn.execute("select id, disabled_at from members").fetchall()
    only(url, who)
    try:
        yield
    finally:
        with psycopg.connect(url) as conn:
            for id, at in was:
                conn.execute(
                    "update members m set disabled_at = %(at)s "
                    "where id = %(id)s and disabled_at is distinct from %(at)s "
                    "and not exists (select from deletions d where d.owner_id = m.id)",
                    {"id": id, "at": at},
                )


@asynccontextmanager
async def acting_as(who: Person) -> AsyncIterator[httpx.AsyncClient]:
    with owned_by(who):
        async with the_page() as client:
            yield client


async def in_as(who: Person, url: str = "/api/categories") -> int:
    async with acting_as(who) as client:
        return (await client.get(url)).status_code


def is_out(url: str) -> bool:
    """A, seen without asking the API, for while a run of B is at work."""
    with psycopg.connect(url) as conn:
        return not conn.execute(
            "select from members where id = %s and disabled_at is null", [A_ID]
        ).rowcount


async def unfinished() -> tuple[int, Any]:
    async with our_worker() as cloud:
        answer = await cloud.get("/api/unfinished-runs")
    return answer.status_code, answer.json()


# --- What there is to delete --------------------------------------------------


async def test_every_table_is_deleted_from_or_named_as_shared(db_url: str, world: World) -> None:
    """A new table fails here until someone decides. Grants (step 3), attempts, saved replies and
    pending publications (step 2) belong in OF_A_RUN or OF_A_MEMBER, with a test that they end."""
    await fill(db_url)
    theirs = {*OF_A_RUN, *OF_A_MEMBER}
    assert {*rows(db_url)} == theirs | SHARED | KEPT
    with psycopg.connect(db_url) as conn:
        points = conn.execute("""
            select conrelid::regclass::text from pg_constraint where contype = 'f'
            and confrelid = any('{members,projects,runs,reports,spend_limits}'::regclass[])
        """).fetchall()
        about = conn.execute("""
            select table_name from information_schema.columns where table_schema = 'public'
            and column_name in ('owner_id', 'run_id', 'thread_id', 'scope', 'project_id',
                'session_id', 'subject')
        """).fetchall()
    assert {t for (t,) in points} <= theirs and {t for (t,) in about} <= theirs | {"deletions"}


async def test_all_of_one_member_goes_and_nothing_else(
    db_url: str, world: World, ledger: Path
) -> None:
    a, b = await fill(db_url)
    before, spent = rows(db_url), spent_in_all(db_url)
    assert {*names_a(db_url, a)} == {*OF_A_RUN, *OF_A_MEMBER}
    untouched = ledger.read_text()

    code, said = await command(db_url, "delete", WHO_A)
    counted = said["would_delete"]
    assert said["disputed_reports"] == 0
    assert code == 2 and rows(db_url) == before and ledger.read_text() == untouched
    said = await delete_a(db_url)
    assert said["deleted"] == counted
    assert {name: n for name, n in counted.items() if "checkpoint" not in name} == {
        "reports": 1,
        "run_events": counted["run_events"],
        "run_inputs": 1,
        "ai_calls": 8,
        "spend_limits": 2,
        "runs": 2,
        "legacy_claims": 1,
        "imports": 1,
        "projects": 1,
        "members": 1,
    }
    assert min(counted.values()) >= 1
    assert said["kept_without_an_owner"] == {"projects": 1, "runs": 1, "reports": 2}

    after = rows(db_url)
    for table, all in before.items():
        # What is left was there, unchanged, and what is gone is as much as it said.
        if table not in KEPT:
            assert {*after[table]} <= {*all}
            assert len(all) - len(after[table]) == counted.get(table, 0), table
    assert names_a(db_url, a) == ["deletions"]  # only the owner id, which now names nobody
    assert len(after["deletions"]) == 1 and A.subject not in after["deletions"][0]
    assert spent_in_all(db_url) == spent
    with psycopg.connect(db_url) as conn:
        totals = conn.execute("select * from purged_charges order by day").fetchall()
    assert [t[1:] for t in totals] == [
        ("fake", 2, Decimal("0.03"), 2, Decimal("0.12")),
        ("fake", 4, 4 * COST, 0, Decimal(0)),
    ]
    assert str(totals[0][0]) == "2026-01-02"  # the day in UTC

    kept = ledger.read_text()
    assert not any(p in kept for p in (THEIRS, A.subject, A.issuer, "p-a", a))
    assert ledger.stat().st_mode & 0o777 == 0o600
    assert (await command(db_url, "delete", WHO_A)) == (
        0,
        {"did": "nothing, it was done before", "head": said["head"]},
    )
    assert rows(db_url) == after and ledger.read_text() == kept

    async with the_page() as client:
        assert {*await statuses(client, calls("p-a", a))} == {503}
        assert (await client.get("/api/reports/demo")).status_code == 503
    only(db_url, B)
    async with the_page() as client:
        assert (await client.get(f"/api/reports/{a}")).status_code == 404
        assert (await client.get(f"/api/reports/{b}")).json()["project"]["name"] == OTHERS
        edit = {"report_id": b, "size": SIZE}
        assert (await client.post("/api/decide", json=edit)).status_code == 200
        assert (await client.post("/api/projects", json=DESCRIPTION)).status_code == 200
    again = await start_for(db_url, B_ID, "p-b", OTHERS)
    await until_ended(db_url, again)
    assert await in_as(B, f"/api/reports/{again}") == 200


def add_report(url: str, row_id: str, run_id: str | None, inside: str, project_id: str) -> None:
    """As it could be from before anything had an owner."""
    report = {"id": inside, "project": {"id": project_id, "name": THEIRS}}
    with psycopg.connect(url) as conn:
        conn.execute("alter table reports drop constraint belongs_to_its_run")
        add = "insert into reports values (%s, %s, %s)"
        conn.execute(add, [row_id, run_id, json.dumps(report)])
        conn.execute(
            "alter table reports add constraint belongs_to_its_run "
            "check (run_id is not distinct from id) not valid"
        )


async def test_a_report_that_may_be_someone_elses_is_never_deleted(
    db_url: str, world: World
) -> None:
    """Every kind, one after the other. A is kept out, and all of theirs stays."""
    a, b = await fill(db_url)
    names = {"r": "cut-off", "p1": "p-a"}
    kinds: list[tuple[str, str | None, str, str]] = [
        *((row, "r", inside, project) for row, inside, project in OLD_REPORTS),
        *(("r", None, "r", "p2"), ("r", None, "r", "p1"), ("r", None, "", "")),
        ("other", None, "r", "p1"),
    ]
    for row_id, run_id, inside, project_id in kinds:
        row_id = names.get(row_id, row_id)
        inside, project_id = names.get(inside, inside), names.get(project_id, project_id)
        add_report(db_url, row_id, run_id and "cut-off", inside, project_id)
        before = rows(db_url)
        with pytest.raises(Disputed) as no:
            await delete_here(db_url)
        assert no.value.args == (1,)
        after = rows(db_url)
        assert {t for t in after if after[t] != before[t]} <= {"deletions", "members"}
        assert await in_as(A) == 503 and await in_as(B, f"/api/reports/{b}") == 200
        alter(db_url, "delete from reports where id = %s", row_id)
    await delete_here(db_url)
    assert names_a(db_url, a) == ["deletions"]


async def test_a_person_settles_whose_it_is(
    db_url: str, world: World, ledger: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Until then B notices nothing, and others can be deleted. The same again in a backup, though
    the ledger says by then that A is gone."""
    a, b = await fill(db_url)
    add_report(db_url, "cut-off", None, "cut-off", "p-of-someone")
    with restored(db_url) as url:
        spent = spent_in_all(db_url)
        _, said = await command(db_url, "delete", WHO_A)
        assert said["disputed_reports"] == 1 and said["would_delete"]["reports"] == 1
        code, said = await command(db_url, "delete", WHO_A | {"code": said["code"]})
        assert code == 4 and said["kept_out"] == "yes" and said["disputed_reports"] == 1
        async with acting_as(B) as client:
            edit = {"report_id": b, "size": SIZE}
            assert (await client.post("/api/decide", json=edit)).status_code == 200
            assert await unfinished() == (200, [])
        who_c = Member(owner_id=UUID(int=0xC), issuer=C.issuer, subject=C.subject)
        said = await deletion.delete(db_url, who_c)
        said = await deletion.delete(db_url, who_c.model_copy(update={"code": said["code"]}))
        assert said["did"] == "deleted"
        with pytest.raises(Refused, match="where it began"):
            await deletion.replay(url, str(said["head"]))

        settle = "delete from reports where id = 'cut-off'"  # by hand, with proof from elsewhere
        alter(db_url, settle)
        last = await delete_here(db_url)
        assert names_a(db_url, a) == ["deletions"] and spent_in_all(db_url) == spent

        before, text = rows(url), ledger.read_text()
        code, said = await command(url, "replay", last["head"])
        assert code == 4 and said["disputed_reports"] == 1 and "kept_out" not in said
        assert rows(url) == before and ledger.read_text() == text
        monkeypatch.setenv("DATABASE_URL", url)
        assert await in_as(A) == await in_as(B) == 503
        alter(url, settle)
        await deletion.replay(url, last["head"])
        assert await in_as(A) == 503 and await in_as(B, f"/api/reports/{b}") == 200


async def test_an_empty_member_in_a_database_that_never_ran_anything(db_url: str) -> None:
    said = await delete_a(db_url)
    assert {name for name, n in said["deleted"].items() if n} == {"members"}
    assert "checkpoints" not in said["deleted"]
    assert await in_as(A) == 503 and await in_as(B) == 200


@contextmanager
def ordinary_role(url: str) -> Iterator[tuple[psycopg.Connection, str, str]]:
    """Someone who may give it rights, its name, and the address to connect as it."""
    role, password = f"test_{uuid4().hex}", uuid4().hex
    with psycopg.connect(url, autocommit=True) as admin:
        name = sql.Identifier(role)
        admin.execute(sql.SQL("create role {} login password {}").format(name, password))
        try:
            yield admin, role, make_conninfo(url, user=role, password=password)
        finally:
            admin.execute(sql.SQL("drop owned by {}").format(name))
            admin.execute(sql.SQL("drop role {}").format(name))


async def grants(role: str) -> bytes:
    process = await asyncio.create_subprocess_exec(
        *(sys.executable, "-m", "stack_finder", "deletion", "grants", role),
        stdout=asyncio.subprocess.PIPE,
    )
    return (await process.communicate())[0]


async def test_the_operators_own_role_is_enough_and_can_do_no_more(
    db_url: str, world: World, ledger: Path
) -> None:
    """Also when it gets its rights before the first run, which makes tables of its own. Then they
    are given again, and until that is done nothing is changed."""
    with ordinary_role(db_url) as (admin, role, url):
        rights = await grants(role)
        assert not {"checkpoints"} & {*rows(db_url)}
        admin.execute(rights)
        who_b = {"owner_id": str(B_ID), "issuer": B.issuer, "subject": B.subject}
        code, said = await command(url, "delete", who_b)
        assert code == 2 and said["would_delete"]["members"] == 1

        a, _ = await fill(db_url)
        before = rows(db_url), ledger.read_text()
        code, said = await command(url, "delete", WHO_A)
        assert code == 1 and "checkpoints (delete)" in said["refused"]
        assert "runs" not in said["refused"] and (rows(db_url), ledger.read_text()) == before
        admin.execute(rights)
        await delete_a(url)
        for query in (
            "select from page_cache",
            "select from stories_cache",
            "insert into members (issuer, subject) values ('i', 's')",
            "update members set subject = 'x'",
            "update runs set status = 'done'",
            "delete from deletions",
            "create table t ()",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                alter(url, query)
    assert names_a(db_url, a) == ["deletions"]


async def test_the_apis_own_role_is_an_ordinary_one(
    db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The role of these tests may do everything, and a hosted one may not. Reading which database
    this is takes no right that Postgres does not give to all. Where it was taken away, all is shut
    and nothing breaks: a run at work waits."""
    monkeypatch.setattr(suppression, "LOOK_AGAIN_S", ())
    monkeypatch.setattr(runs, "ASK_AGAIN_S", 0.05)
    await fill(db_url)  # so that the tables of LangGraph are there
    role, password = f"test_{uuid4().hex}", uuid4().hex
    with psycopg.connect(db_url, autocommit=True) as admin:
        name = sql.Identifier(role)
        admin.execute(sql.SQL("create role {} login password {}").format(name, password))
        try:
            for on in ("all tables", "all sequences"):
                grant = sql.SQL("grant all on {} in schema public to {}")
                admin.execute(grant.format(sql.SQL(on), name))
            # LangGraph looks for its tables with this, and adds to them.
            admin.execute(sql.SQL("grant create on schema public to {}").format(name))
            url = make_conninfo(db_url, user=role, password=password)
            with psycopg.connect(url) as conn:
                may = conn.execute(
                    "select rolsuper, rolcreaterole, (select count(*) from pg_auth_members m "
                    "where m.member = r.oid) from pg_roles r where rolname = current_user"
                ).fetchall()
            assert may == [(False, False, 0)]
            monkeypatch.setenv("DATABASE_URL", url)
            world.slow_pages = {"beta": asyncio.Event()}
            read = world.pages_read
            only(db_url, B)
            b = await start_for(url, B_ID, "p-b", OTHERS)
            await until(lambda: world.pages_read == read + 3)
            for function in ("pg_control_system", "pg_control_checkpoint"):
                assert await in_as(B, f"/api/runs/{b}") == 200 and (await unfinished())[0] == 200
                admin.execute(f"revoke execute on function {function}() from public".encode())
                assert await in_as(B, f"/api/runs/{b}") == 503 and (await unfinished())[0] == 503
                before = rows(db_url)["ai_calls"]
                world.slow_pages["beta"].set()
                await asyncio.sleep(0.3)
                assert rows(db_url)["ai_calls"] == before and b in runs._tasks  # pyright: ignore[reportPrivateUsage]
                code, said = await command(url, "delete", WHO_A)
                assert code == 3 and "InsufficientPrivilege" in said["not_finished"]
                if function == "pg_control_system":
                    admin.execute("grant execute on function pg_control_system() to public")
                    world.slow_pages["beta"].clear()
            admin.execute("grant execute on function pg_control_checkpoint() to public")
            await until_ended(url, b)
            assert await in_as(B, f"/api/reports/{b}") == 200
        finally:
            await workflow.stop_background_runs()
            admin.execute(sql.SQL("drop owned by {}").format(name))
            admin.execute(sql.SQL("drop role {}").format(name))


# --- Denied by default --------------------------------------------------------


@pytest.mark.parametrize(
    "change",
    [
        {"owner_id": str(B_ID)},
        {"subject": B.subject},
        {"issuer": "https://other.test.invalid"},
        {"owner_id": str(B_ID), "code": "0" * 12},
        {"subject": ""},
        {"owner_id": "everyone"},
        {"and": "more"},
    ],
)
async def test_only_a_member_who_is_named_three_times_the_same(
    change: dict[str, str], db_url: str, ledger: Path
) -> None:
    before = rows(db_url), ledger.read_text()
    code, said = await command(db_url, "delete", WHO_A | change)
    assert code == 1 and [*said] == ["refused"]
    assert (rows(db_url), ledger.read_text()) == before


async def test_the_code_is_for_this_member_and_this_state(db_url: str, ledger: Path) -> None:
    _, first = await command(db_url, "delete", WHO_A)
    who_b = {"owner_id": str(B_ID), "issuer": B.issuer, "subject": B.subject}
    before = rows(db_url)
    code, said = await command(db_url, "delete", who_b | {"code": first["code"]})
    assert code == 2 and said["code"] != first["code"] and rows(db_url) == before
    await delete_a(db_url)
    code, later = await command(db_url, "delete", who_b | {"code": said["code"]})
    assert code == 2 and later["code"] != said["code"] and await in_as(B) == 200


async def test_without_its_settings_or_beside_another_one(
    db_url: str, ledger: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", db_url)
    code, said = await command("", "delete", WHO_A)  # it never takes the API's own
    assert code == 1 and "DELETION_DATABASE_URL" in said["refused"]
    with deletion._alone():  # pyright: ignore[reportPrivateUsage]
        code, said = await command(db_url, "delete", WHO_A)
        assert code == 1 and "Another command" in said["refused"]
    monkeypatch.delenv("DELETION_LEDGER")
    code, said = await command(db_url, "delete", WHO_A)
    assert code == 1 and "DELETION_LEDGER" in said["refused"]


async def test_a_new_ledger_is_only_for_a_database_without_members(
    db_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Otherwise a restored backup could be opened with it."""
    code, said = await command(db_url, "new")
    assert code == 1 and "already" in said["refused"]
    other = tmp_path / "other.json"
    monkeypatch.setenv("DELETION_LEDGER", str(other))
    before = rows(db_url)
    code, said = await command(db_url, "new")
    assert code == 1 and "has had members" in said["refused"] and not other.exists()
    alter(db_url, "delete from members")
    alter(db_url, "insert into deletions (owner_id, person) values (%s, %s)", A_ID, "0" * 64)
    assert rows(db_url)["members"] == [] != before["members"]
    code, said = await command(db_url, "new")  # it had one, who was deleted
    assert code == 1 and "has had members" in said["refused"] and not other.exists()
    assert rows(db_url)["members"] == []


async def test_a_new_database_is_shut_until_it_gets_its_ledger_and_its_owner(
    world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(suppression, "LOOK_AGAIN_S", ())
    path = tmp_path / "new.json"
    monkeypatch.setenv("DELETION_LEDGER", str(path))
    with own_database() as name:
        url = url_of(name)
        monkeypatch.setenv("DATABASE_URL", url)
        async with the_page() as client:
            await migrate(url)
            assert rows(url)["members"] == []
            assert {*await statuses(client, calls())} == {503}
            make_ledger(url, path)  # and also with one, as nobody owns it
            assert {*await statuses(client, calls())} == {503}
            assert (await unfinished()) == (200, [])
            path.unlink()

            code, said = await command(url, "new")
            assert code == 0 and said["head"] == Ledger().head()
            assert path.stat().st_mode & 0o777 == 0o600 and len(rows(url)["members"]) == 1
            with psycopg.connect(url) as conn:
                found = conn.execute("select id, issuer, subject, disabled_at from members")
                [(owner_id, *who, out)] = found.fetchall()
            assert (*who,) == deletion.OWNER and out is None
            assert (await client.post("/api/projects", json=DESCRIPTION)).status_code == 200
            run = await start_for(url, owner_id, "p", OTHERS)
            await until_ended(url, run)
            assert (await client.get(f"/api/reports/{run}")).status_code == 200

            before, ledger = rows(url), path.read_text()
            monkeypatch.setenv("DELETION_LEDGER", str(tmp_path / "second.json"))
            code, said = await command(url, "new")
            assert code == 1 and "has had members" in said["refused"] and rows(url) == before
            monkeypatch.setenv("DELETION_LEDGER", str(path))
            assert path.read_text() == ledger

            # And this owner can be deleted like any other.
            named = Member(owner_id=owner_id, issuer=who[0], subject=who[1])
            said = await deletion.delete(url, named)
            said = await deletion.delete(url, named.model_copy(update={"code": said["code"]}))
            assert said["did"] == "deleted" and rows(url)["members"] == []
            assert {*await statuses(client, calls("p", run))} == {503}


async def test_a_new_ledger_that_is_cut_off_can_be_made_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "new.json"
    monkeypatch.setenv("DELETION_LEDGER", str(path))
    with own_database() as name:
        await migrate(url_of(name))
        with monkeypatch.context() as patch:
            cut_at("before the ledger", patch)
            with pytest.raises(Cut):
                await deletion.new(url_of(name))
        assert not path.exists() and rows(url_of(name))["members"] == []
        assert (await command(url_of(name), "new"))[0] == 0
        assert path.exists() and len(rows(url_of(name))["members"]) == 1


async def test_a_role_that_may_not_add_the_owner_makes_no_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`deletion grants` does not give that right."""
    path = tmp_path / "new.json"
    monkeypatch.setenv("DELETION_LEDGER", str(path))
    with own_database() as name:
        await migrate(url_of(name))
        with ordinary_role(url_of(name)) as (admin, role, url):
            admin.execute(await grants(role))
            code, said = await command(url, "new")
            assert code == 1 and "members (insert)" in said["refused"] and not path.exists()
            admin.execute(f'grant insert on members to "{role}"'.encode())
            assert (await command(url, "new"))[0] == 0
            assert path.exists() and len(rows(url_of(name))["members"]) == 1


# --- Cut off anywhere, and repeated -------------------------------------------


class Cut(BaseException):
    """As when the process is gone: nothing catches it."""


def cut_at(when: str, patch: pytest.MonkeyPatch) -> None:
    write, purge_run, delete = deletion._write, deletion._purge_run, deletion._delete  # pyright: ignore[reportPrivateUsage]
    written = purged = 0

    def cut_write(ledger: Ledger) -> None:
        nonlocal written
        written += 1
        if written == {
            "before the ledger": 1,
            "before the fence is noted": 2,
            "before the ledger is told": 3,
        }.get(when):
            raise Cut
        write(ledger)
        if when == "before the fence is saved":
            raise Cut

    async def cut_run(*args: Any) -> Any:
        nonlocal purged
        purged += 1
        if when == "before the first run" or (when == "between two runs" and purged == 2):
            raise Cut
        return await purge_run(*args)

    async def cut_delete(conn: Conn, table: str, *args: Any) -> Any:
        if when == f"at {table}":
            raise Cut
        return await delete(conn, table, *args)

    patch.setattr(deletion, "_write", cut_write)
    patch.setattr(deletion, "_purge_run", cut_run)
    patch.setattr(deletion, "_delete", cut_delete)


CUTS = [
    "before the ledger",
    "before the fence is saved",
    "before the fence is noted",
    "before the first run",
    "between two runs",
    *(f"at {table}" for table in (*OF_A_RUN, *OF_A_MEMBER)),
    "before the ledger is told",
]


@pytest.mark.parametrize("when", CUTS)
async def test_a_deletion_that_is_cut_off_keeps_them_out_and_can_be_repeated(
    when: str, db_url: str, world: World
) -> None:
    a, b = await fill(db_url)
    before, spent = rows(db_url), spent_in_all(db_url)
    with pytest.MonkeyPatch.context() as patch:
        cut_at(when, patch)
        with pytest.raises(Cut):
            await delete_here(db_url)
    used = world.asked.copy(), world.explained
    assert spent_in_all(db_url) == spent
    if when == "before the ledger":  # so nothing was done
        assert rows(db_url) == before and await in_as(A) == 200
    else:
        # In between, nobody can tell it from a backup that came back.
        shut = when == "before the fence is saved"
        assert await in_as(A) == 503
        assert await in_as(B, f"/api/reports/{b}") == (503 if shut else 200)
        assert (await unfinished())[0] == (503 if shut else 200)
        assert "cut-off" not in runs._tasks  # pyright: ignore[reportPrivateUsage]
        if not shut and str(A_ID) in str(rows(db_url)["members"]):
            with psycopg.connect(db_url) as conn, pytest.raises(psycopg.errors.RaiseException):
                conn.execute("update members set disabled_at = null")
        who_b = {"owner_id": str(B_ID), "issuer": B.issuer, "subject": B.subject}
        with pytest.raises(Refused):
            await deletion.delete(db_url, Member.model_validate(who_b))
    await workflow.stop_background_runs()

    said = await delete_here(db_url)
    assert said["did"] == "deleted" and names_a(db_url, a) == ["deletions"]
    assert spent_in_all(db_url) == spent and (world.asked, world.explained) == used
    assert await in_as(A) == 503 and await in_as(B, f"/api/reports/{b}") == 200
    after = rows(db_url)
    assert (await delete_here(db_url))["did"].startswith("nothing") and rows(db_url) == after


async def test_a_fence_that_postgres_does_not_save(
    db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The ledger is ahead then, so everyone is out until it is repeated."""
    await fill(db_url)
    before = rows(db_url)
    alter(
        db_url,
        "create function no() returns trigger language plpgsql as "
        "$$ begin raise exception 'made up'; end $$; "
        "create constraint trigger no after insert on deletions "
        "deferrable initially deferred for each row execute function no()",
    )
    _, said = await command(db_url, "delete", WHO_A)
    code, said = await command(db_url, "delete", WHO_A | {"code": said["code"]})
    assert code == 3 and "made up" not in str(said) and rows(db_url) == before
    assert said["kept_out"] == "unknown"
    assert await in_as(A) == await in_as(B) == 503 and (await unfinished())[0] == 503
    alter(db_url, "drop trigger no on deletions")
    code, said = await command(db_url, "delete", WHO_A)  # it was confirmed, so without a code
    assert code == 0 and await in_as(A) == 503 and await in_as(B) == 200


# --- While something of theirs is at work -------------------------------------


async def hold_reply(world: World, patch: pytest.MonkeyPatch) -> tuple[asyncio.Event, list[str]]:
    """Every paid call for A's facts is sent, and answered when this is set."""
    reply, sent = asyncio.Event(), list[str]()
    find, record = world.find_facts, spending.record_cost

    async def slow(conn: Conn, call_id: int, actual_usd: Decimal) -> None:
        sent.append("sent")
        await reply.wait()
        await record(conn, call_id, actual_usd)

    async def facts(conn: Conn, scope: str, *args: Any) -> Any:
        rows = await conn.execute("select from runs where id = %s and owner_id = %s", [scope, A_ID])
        with pytest.MonkeyPatch.context() as only_here:
            if rows.rowcount:
                only_here.setattr(spending, "record_cost", slow)
            return await find(conn, scope, *args)

    from stack_finder import ai

    patch.setattr(ai, "find_facts", facts)
    return reply, sent


async def test_a_paid_reply_that_is_on_its_way(
    db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The command is another process. It keeps A out at once, waits for the reply to know its cost,
    and nothing more is asked for A. B is the owner after that, and their run goes on beside it."""
    reply, sent = await hold_reply(world, monkeypatch)
    a = await start_for(db_url, A_ID, "p-a", THEIRS)
    await until(lambda: sent)
    _, said = await command(db_url, "delete", WHO_A)
    deleting = asyncio.create_task(command(db_url, "delete", WHO_A | {"code": said["code"]}))
    await until_fenced(db_url)
    assert await in_as(A) == 503 and await in_as(A, f"/api/runs/{a}") == 503
    assert await in_as(B) == 200 and not deleting.done()
    assert rows(db_url)["ai_calls"]  # not touched while the run has its lock
    only(db_url, B)
    b = asyncio.create_task(start_for(db_url, B_ID, "p-b", OTHERS))
    reply.set()
    code, said = await deleting
    assert code == 0 and said["deleted"]["runs"] == 1 and said["deleted"]["ai_calls"] == 1
    assert sent == ["sent"]  # nothing was bought for A after that
    await until_ended(db_url, await b)
    assert await in_as(B, f"/api/reports/{await b}") == 200
    with psycopg.connect(db_url) as conn:
        [(settled, usd, unknown)] = conn.execute(
            "select settled_calls, settled_usd, unresolved_calls from purged_charges"
        ).fetchall()
    assert (settled, usd, unknown) == (1, COST, 0) and names_a(db_url, a) == ["deletions"]


class Wire(httpcore2.AsyncMockBackend, httpcore2.AsyncMockStream):
    """In place of the network, below all of Anthropic's own client. Each step waits until it is
    let go on. No address is looked up."""

    def __init__(self) -> None:
        self.hosts, self.sent, self.timeouts = list[str](), list[bytes](), set[float | None]()
        self.reached = {step: asyncio.Event() for step in ("connect", "write", "read")}
        self.go = {step: asyncio.Event() for step in self.reached}
        text = json.dumps(message({})).encode()
        self.reply = b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\n"
        self.reply += b"content-length: %d\r\n\r\n" % len(text) + text

    async def _at(self, step: str) -> None:
        self.reached[step].set()
        await self.go[step].wait()

    async def connect_tcp(self, host: str, *_: Any, **__: Any) -> httpcore2.AsyncNetworkStream:
        self.hosts.append(host)
        await self._at("connect")
        return self

    async def write(self, buffer: bytes, timeout: float | None = None) -> None:
        self.timeouts.add(timeout)
        await self._at("write")
        self.sent.append(buffer)

    async def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        await self._at("read")
        return self.reply

    async def aclose(self) -> None:
        pass

    def get_extra_info(self, info: str) -> Any:
        return None


@pytest.fixture
def wire(world: World, monkeypatch: pytest.MonkeyPatch) -> Wire:
    """The facts of each tool are one real call, which nothing replaces but the network."""
    from stack_finder import ai

    async def facts(conn: Conn, scope: str, product: Any, pages: Any, asks: Any) -> Any:
        what: dict[str, Any] = {"system": "S", "content": [], "schema": {}}
        await claude.ask(conn, scope, purpose=f"facts:{product.id}", model=claude.CHEAP, **what)
        return {ask.id: yes() for ask in asks}

    wire = Wire()
    monkeypatch.setattr("httpcore2._async.connection_pool.AutoBackend", lambda: wire)
    monkeypatch.setattr(ai, "find_facts", facts)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "made-up")
    return wire


async def begin_deleting_a(url: str) -> asyncio.Task[tuple[int, dict[str, Any]]]:
    _, said = await command(url, "delete", WHO_A)
    return asyncio.create_task(command(url, "delete", WHO_A | {"code": said["code"]}))


async def test_nothing_is_sent_when_the_fence_comes_while_it_connects(
    db_url: str, world: World, wire: Wire
) -> None:
    """All that asks before a paid call has said yes by then, and its money is set aside."""
    a = await start_for(db_url, A_ID, "p-a", THEIRS)
    await wire.reached["connect"].wait()
    assert len(rows(db_url)["ai_calls"]) == 1
    deleting = await begin_deleting_a(db_url)
    await until_fenced(db_url)
    for go in wire.go.values():
        go.set()
    code, said = await deleting
    assert code == 0 and said["deleted"]["runs"] == 1
    assert wire.hosts == ["api.anthropic.com"] and not wire.sent
    assert "ai_calls" not in said["deleted"] and not rows(db_url)["purged_charges"]
    assert names_a(db_url, a) == ["deletions"] and not world.explained
    assert await in_as(A) == 503 and await in_as(B) == 200


async def test_nothing_is_sent_while_there_is_a_second_owner_since_it_connected(
    db_url: str, world: World, wire: Wire, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The last look, right before the first byte, also counts the owners."""
    monkeypatch.setattr(runs, "ASK_AGAIN_S", 0.01)
    real, looks = runs._check_starter, 0  # pyright: ignore[reportPrivateUsage]

    async def look(*args: Any) -> Any:
        nonlocal looks
        looks += 1
        return await real(*args)

    a = await start_for(db_url, A_ID, "p-a", THEIRS)
    await wire.reached["connect"].wait()
    only(db_url, A, B)
    monkeypatch.setattr(runs, "_check_starter", look)
    for go in wire.go.values():
        go.set()
    await until(lambda: looks > 5 or bool(wire.sent))
    assert not wire.sent
    only(db_url, A)  # and then it is sent once
    await until_ended(db_url, a)
    paid = [row for row in rows(db_url)["ai_calls"] if ",facts:" in row]
    assert b"".join(wire.sent).count(b"POST ") == len(wire.hosts) == len(paid) == 3


@pytest.mark.parametrize(
    "meanwhile",
    [
        "update month_limits set limit_usd = 0",
        # Midnight at the end of a month, seen from the calls.
        "update ai_calls set created_at = date_trunc('month', now(), 'UTC') - interval '1 second'",
        # What another tool of the run says.
        "insert into run_events select id, 99, jsonb_build_object("
        f"'seq', 99, 'at', now(), 'step', 'other_tools', 'message', '{STOPPED}') from runs",
    ],
)
async def test_four_calls_that_wait_at_their_last_look_are_not_sent_when_the_money_is_gone(
    meanwhile: str, db_url: str, world: World, wire: Wire
) -> None:
    """Whoever changes the member makes them wait there, after they are connected."""
    world.products += [product("delta", 12), product("epsilon", 13)]
    a = await start_for(db_url, A_ID, "p-a", THEIRS)
    wire.go["connect"].set()
    await wire.reached["write"].wait()  # the first tool, which goes alone and is paid for
    wire.go["connect"].clear()
    wire.go["write"].set()
    wire.go["read"].set()
    await until(lambda: len(wire.hosts) == 5)
    sent = len(wire.sent)
    async with connect(db_url) as other:
        await other.execute("select from members where id = %s for update", [A_ID])
        wire.go["connect"].set()
        await until_blocked(db_url, 4)
        assert len(rows(db_url)["ai_calls"]) == 5
        alter(db_url, meanwhile)
    await until_ended(db_url, a)
    assert len(wire.sent) == sent and len(rows(db_url)["ai_calls"]) == 1
    await delete_a(db_url)  # so none of them still holds anything of A


@pytest.mark.parametrize("then", ["it is answered", "the run is stopped"])
async def test_the_fence_waits_while_a_paid_call_is_sent_but_not_for_its_reply(
    then: str, db_url: str, world: World, wire: Wire
) -> None:
    a = await start_for(db_url, A_ID, "p-a", THEIRS)
    wire.go["connect"].set()
    await wire.reached["write"].wait()
    deleting = await begin_deleting_a(db_url)
    await until_blocked(db_url)
    assert not rows(db_url)["deletions"] and not wire.sent
    assert await in_as(A) == 200
    if then == "the run is stopped":  # halfway, so what it cost is not known
        await workflow.stop_background_runs()
    else:
        wire.go["write"].set()
        await wire.reached["read"].wait()
        await until_fenced(db_url)  # though there is no reply yet
        assert await in_as(A) == 503 and not deleting.done()
        assert b"made-up" in b"".join(wire.sent)
        wire.go["read"].set()
    code, said = await deleting
    assert code == 0 and said["deleted"]["ai_calls"] == 1 and wire.timeouts == {8}
    assert b"".join(wire.sent).count(b"POST ") == (then == "it is answered")
    assert wire.hosts == ["api.anthropic.com"] and names_a(db_url, a) == ["deletions"]
    with psycopg.connect(db_url) as conn:
        totals = conn.execute("select settled_calls, unresolved_calls from purged_charges")
        assert totals.fetchall() == [(1, 0) if then == "it is answered" else (0, 1)]


LOSE_THE_ROW = """
select pg_terminate_backend(pid) from pg_locks l join pg_database d on d.oid = l.database
where d.datname = current_database() and relation = 'members'::regclass and mode = 'RowShareLock'
"""


async def test_the_fence_waits_for_a_paid_call_whose_row_is_no_longer_locked(
    db_url: str, world: World, wire: Wire, ledger: Path
) -> None:
    """Not one byte is sent yet when the connection to Postgres is lost. So it could still be sent
    after the fence."""
    a = await start_for(db_url, A_ID, "p-a", THEIRS)
    wire.go["connect"].set()
    await wire.reached["write"].wait()
    before = ledger.read_text()
    with psycopg.connect(db_url) as conn:
        assert conn.execute(LOSE_THE_ROW).fetchall() == [(True,)]
    _, said = await command(db_url, "delete", WHO_A)
    asks = WHO_A | {"code": said["code"]}
    code, said = await command(db_url, "delete", asks, impatient=True)
    assert not wire.sent and not rows(db_url)["deletions"] and ledger.read_text() == before
    assert code == 3 and said["kept_out"] == "no" and "still being sent" in said["not_finished"]
    assert await in_as(A) == 200
    only(db_url, B)
    b = await start_for(db_url, B_ID, "p-b", OTHERS)  # which waits for the same wire, not for A

    deleting = asyncio.create_task(command(db_url, "delete", asks))
    waiting = "select from pg_locks where relation = 'members'::regclass and granted "
    await until_there(db_url, waiting + "and mode = 'RowExclusiveLock'")
    await asyncio.sleep(0.3)
    assert not rows(db_url)["deletions"] and not wire.sent and await in_as(B) == 200
    wire.go["write"].set()
    await wire.reached["read"].wait()
    await until_fenced(db_url)
    sent = b"".join(wire.sent).count(b"POST ")
    assert is_out(db_url) and await in_as(B) == 200
    wire.go["read"].set()
    code, said = await deleting
    assert code == 0 and said["kept_out"] == "yes" and said["deleted"]["ai_calls"] == 1
    await until_ended(db_url, b)
    # A's one, which began before the fence, and B's three
    assert sent <= 2 and b"".join(wire.sent).count(b"POST ") == 4
    assert names_a(db_url, a) == ["deletions"] and await in_as(B, f"/api/reports/{b}") == 200
    left = [
        p.name
        for p in ledger.parent.iterdir()
        if suppression.person_of(A.issuer, A.subject) in p.name
    ]
    assert not left


@pytest.mark.parametrize("why", ["it takes too long", "someone stops it"])
@pytest.mark.parametrize("where", ["write", "read"])
async def test_the_command_says_whether_they_are_kept_out(
    where: str, why: str, db_url: str, world: World, wire: Wire, ledger: Path
) -> None:
    """Not while the request is on its way out. Yes while only its reply is waited for."""
    a = await start_for(db_url, A_ID, "p-a", THEIRS)
    wire.go["connect"].set()
    if where == "read":
        wire.go["write"].set()
    await wire.reached[where].wait()
    _, said = await command(db_url, "delete", WHO_A)
    asks, before = WHO_A | {"code": said["code"]}, ledger.read_text()
    stop = until_blocked(db_url) if where == "write" else until_noted(ledger)
    if why == "it takes too long":
        stop.close()
        code, said = await command(db_url, "delete", asks, impatient=True)
    else:
        code, said = await command(db_url, "delete", asks, stop=stop)
    assert code == 3 and said["next"] == "Repeat the same command"
    if where == "write":
        assert said["kept_out"] == "no" and "seconds_until_kept_out" not in said
        assert ledger.read_text() == before and not rows(db_url)["deletions"]
        assert await in_as(A) == 200
    else:
        assert said["kept_out"] == "yes" and said["seconds_until_kept_out"] < 30
        assert await in_as(A) == 503 and await in_as(B) == 200
        code, said = await command(db_url, "delete", WHO_A, impatient=True)
        assert code == 3 and said["kept_out"] == "yes" and "seconds_until_kept_out" not in said
    for go in wire.go.values():
        go.set()
    code, said = await command(db_url, "delete", asks)
    assert code == 0 and said["kept_out"] == "yes" and names_a(db_url, a) == ["deletions"]


async def until_noted(ledger: Path) -> None:
    await until(lambda: any(d.fenced for d in read_ledger().deletions))


async def test_a_run_that_stays_at_work_ends_the_command_but_not_the_fence(
    db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(deletion, "RUNS_MAY_TAKE_S", 0)
    world.hang_on = {"beta"}
    a = await start_for(db_url, A_ID, "p-a", THEIRS)
    await world.hanging.wait()
    with pytest.raises(NotFinished, match="1 runs are still at work"):
        await delete_here(db_url)
    used = world.asked.copy()
    assert await in_as(A) == 503 and await in_as(B) == 200
    await workflow.stop_background_runs()  # as in a restart
    assert await unfinished() == (200, [])
    with pytest.raises(psycopg.errors.RaiseException):
        alter(db_url, "update members set disabled_at = null where id = %s", A_ID)
    assert await unfinished() == (200, []) and world.asked == used
    assert (await delete_here(db_url))["did"] == "deleted" and names_a(db_url, a) == ["deletions"]


async def test_a_command_that_is_killed_while_it_waits(db_url: str, world: World) -> None:
    world.hang_on = {"beta"}
    a = await start_for(db_url, A_ID, "p-a", THEIRS)
    await world.hanging.wait()
    _, said = await command(db_url, "delete", WHO_A)
    process = await asyncio.create_subprocess_exec(
        *(sys.executable, "-m", "stack_finder", "deletion", "delete"),
        env=dict(os.environ) | {"DELETION_DATABASE_URL": db_url},
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
    )
    assert process.stdin
    process.stdin.write(json.dumps(WHO_A | {"code": said["code"]}).encode())
    process.stdin.close()
    await until_fenced(db_url)
    process.kill()
    await process.wait()
    assert await in_as(A) == 503 and await in_as(B) == 200
    await workflow.stop_background_runs()
    assert await unfinished() == (200, [])
    code, said = await command(db_url, "delete", WHO_A)  # nothing it held is still locked
    assert code == 0 and names_a(db_url, a) == ["deletions"]


async def test_a_worker_that_lost_its_lock_brings_nothing_back(
    db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its reply comes after all is gone. The cost stays in the totals as its estimate."""
    reply, sent = await hold_reply(world, monkeypatch)
    a = await start_for(db_url, A_ID, "p-a", THEIRS)
    await until(lambda: sent)
    spent = spent_in_all(db_url)
    alter(
        db_url,
        "select pg_terminate_backend(pid) from pg_locks where locktype = 'advisory' and database = "
        "(select oid from pg_database where datname = current_database())",
    )
    await delete_a(db_url)
    after = rows(db_url)
    reply.set()
    await until(lambda: a not in runs._tasks)  # pyright: ignore[reportPrivateUsage]
    assert rows(db_url) == after and spent_in_all(db_url) == spent and sent == ["sent"]
    assert not world.explained and not world.stories_read


async def test_recovery_that_begins_during_a_deletion(
    db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Our Worker asks for unfinished runs again and again, right after a restart."""
    known, record = list[int](), spending.record_cost

    async def count(conn: Conn, call_id: int, actual_usd: Decimal) -> None:
        known.append(call_id)
        await record(conn, call_id, actual_usd)

    monkeypatch.setattr(spending, "record_cost", count)
    world.hang_on = {"beta"}
    a = await start_for(db_url, A_ID, "p-a", THEIRS)
    await until(lambda: world.asked["beta"] == 1)
    await workflow.stop_background_runs()
    only(db_url, B)
    b = await start_for(db_url, B_ID, "p-b", OTHERS)
    await until(lambda: world.asked["beta"] == 2)
    await workflow.stop_background_runs()
    only(db_url, A)
    world.hang_on = set()
    deleting = asyncio.create_task(delete_here(db_url))
    seen = list[Any]()
    while not deleting.done():
        seen.append(await unfinished())
        await asyncio.sleep(0)
    assert (await deleting)["deleted"]["runs"] == 1
    assert seen[0] == (200, [a])  # and it is at work from then on
    assert all(said in ((200, [a]), (200, [])) or said[0] == 503 for said in seen)
    assert await unfinished() == (200, [])
    only(db_url, B)
    assert await unfinished() == (200, [b])
    await until_ended(db_url, a, b)
    assert names_a(db_url, a) == ["deletions"] and spent_in_all(db_url) == len(known) * COST
    assert await in_as(B, f"/api/reports/{b}") == 200


async def test_a_start_that_is_being_saved(
    db_url: str, db: Conn, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its row is locked by then, and its session is saved after the fence."""
    commit, saving, go = psycopg.AsyncConnection.commit, asyncio.Event(), asyncio.Event()

    async def hold(conn: Conn) -> None:
        task = asyncio.current_task()
        if task and task.get_name().startswith("run ") and not saving.is_set():
            saving.set()
            await go.wait()
        await commit(conn)

    await save_project(db, request().project)
    monkeypatch.setattr(runs, "SHORT_S", 60)  # two commands start while it is held
    monkeypatch.setattr(psycopg.AsyncConnection, "commit", hold)
    async with the_page() as client:
        starting = asyncio.create_task(client.post("/api/runs", json=body(request())))
        await saving.wait()
        _, said = await command(db_url, "delete", WHO_A)
        deleting = asyncio.create_task(command(db_url, "delete", WHO_A | {"code": said["code"]}))
        await until_blocked(db_url)
        assert await in_as(A) == 503 and await in_as(B) == 200
        go.set()
        assert (await starting).status_code == 503
    code, said = await deleting
    assert code == 0 and said["deleted"]["runs"] == 1 and world.untouched()
    assert names_a(db_url) == ["deletions"] and await unfinished() == (200, [])


async def test_a_run_waits_while_nobody_can_tell_what_was_deleted(
    db_url: str, world: World, ledger: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Before it pays, and with its report just written: B's run is not lost, and pays once."""
    monkeypatch.setattr(runs, "ASK_AGAIN_S", 0.05)
    monkeypatch.setattr(suppression, "LOOK_AGAIN_S", ())
    away, waited = ledger.with_suffix(".away"), list[str]()
    finish = runs._finish  # pyright: ignore[reportPrivateUsage]

    async def lose_it(conn: Conn, run_id: str, status: str, error: str | None = None) -> None:
        await finish(conn, run_id, status, error)
        if status == "done" and "report" not in waited:
            waited.append("report")
            ledger.rename(away)

    monkeypatch.setattr(runs, "_finish", lose_it)
    world.slow_pages = {"alpha": asyncio.Event()}
    only(db_url, B)
    b = await start_for(db_url, B_ID, "p-b", OTHERS)
    await until(lambda: world.pages_read == 1)
    ledger.rename(away)
    world.slow_pages["alpha"].set()
    await asyncio.sleep(0.3)
    assert not rows(db_url)["ai_calls"] and await in_as(B) == 503
    away.rename(ledger)
    await until(lambda: waited)
    await asyncio.sleep(0.3)
    assert not rows(db_url)["reports"] and b in runs._tasks  # pyright: ignore[reportPrivateUsage]
    away.rename(ledger)
    await until_ended(db_url, b)
    assert await in_as(B, f"/api/reports/{b}") == 200
    assert world.asked == {"alpha": 1, "beta": 1, "gamma": 1} and world.explained == 1


@pytest.mark.parametrize("then", ["before the deletion", "after the fence"])
async def test_a_no_that_was_never_saved_is_not_forgotten(
    then: str, db_url: str, world: World
) -> None:
    """The report was undone and the process stopped before it saved that the run failed. So the run
    still looks accepted, and letting the member in again would let it go on. Not once they are
    being deleted."""
    reached = asyncio.Event()

    async def cut_off(*_: Any) -> None:
        reached.set()
        await asyncio.Event().wait()

    look = runs._check_starter  # pyright: ignore[reportPrivateUsage]
    saving = False
    real_finish = runs._finish  # pyright: ignore[reportPrivateUsage]

    async def finish(conn: Conn, run_id: str, status: str, error: str | None = None) -> None:
        nonlocal saving
        await real_finish(conn, run_id, status, error)
        saving = status == "done"

    async def last_look(*args: Any) -> None:
        if saving:
            alter(db_url, "update members set disabled_at = now() where id = %s", A_ID)
        await look(*args)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(runs, "_check_starter", last_look)
        patch.setattr(runs, "_finish", finish)
        patch.setattr(runs, "_refuse", cut_off)
        a = await start_for(db_url, A_ID, "p-a", THEIRS)
        async with asyncio.timeout(20):
            await reached.wait()
    ledger_was = read_ledger()
    if then == "after the fence":
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(deletion, "RUNS_MAY_TAKE_S", 0)
            with pytest.raises(NotFinished):
                await delete_here(db_url)
    await workflow.stop_background_runs()
    with psycopg.connect(db_url) as conn:
        [(status, accepted)] = conn.execute(
            "select status, accepted_at is not null from runs"
        ).fetchall()
    assert status == "running" and accepted and not rows(db_url)["reports"]
    used = world.asked.copy(), world.explained
    if then == "before the deletion":
        assert ledger_was == read_ledger()
        with pytest.MonkeyPatch.context() as patch:
            cut_at("before the first run", patch)
            with pytest.raises(Cut):
                await delete_here(db_url)
    with pytest.raises(psycopg.errors.RaiseException):
        alter(db_url, "update members set disabled_at = null where id = %s", A_ID)
    assert await unfinished() == (200, []) and a not in runs._tasks  # pyright: ignore[reportPrivateUsage]
    await delete_here(db_url)
    assert names_a(db_url, a) == ["deletions"] and await unfinished() == (200, [])
    assert (world.asked, world.explained) == used


# --- Late writes --------------------------------------------------------------


async def test_a_project_that_was_being_read(db_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    reading, ready = asyncio.Event(), asyncio.Event()
    read = projects.read_project

    async def slow(source: ProjectSource) -> Any:
        project = await read(source)
        reading.set()
        await ready.wait()
        return project

    monkeypatch.setattr(app_module.projects, "read_project", slow)
    async with the_page() as client:
        asking = asyncio.create_task(client.post("/api/projects", json=DESCRIPTION))
        await reading.wait()
        said = await delete_a(db_url)
        assert said["deleted"]["imports"] == 1
        ready.set()
        answer = await asking
    assert answer.status_code == 503 and "Postgres" not in answer.text
    assert not rows(db_url)["projects"] and names_a(db_url) == ["deletions"]


async def test_a_write_that_began_before_is_waited_for_and_deleted(db_url: str, db: Conn) -> None:
    """It passed its last check, and is saved after the fence. The purge waits for it."""
    await save_nothing_yet(db)
    _, said = await command(db_url, "delete", WHO_A)
    deleting = asyncio.create_task(command(db_url, "delete", WHO_A | {"code": said["code"]}))
    await until_fenced(db_url)  # the fence waits for nothing
    assert await in_as(A) == 503 and await in_as(B) == 200
    await until_blocked(db_url)
    assert not deleting.done()
    await db.commit()
    code, said = await deleting
    assert code == 0 and said["deleted"]["projects"] == 1 and names_a(db_url) == ["deletions"]


async def test_a_write_that_is_halfway_is_waited_for_too(db_url: str, db: Conn) -> None:
    """Its look at `deletions` is over, and Postgres has not yet looked for the member itself."""
    async with await psycopg.AsyncConnection.connect(db_url, autocommit=True) as other:
        await other.execute("select pg_advisory_lock(7)")
        writing = asyncio.create_task(save_nothing_yet(db, "returning pg_advisory_xact_lock(7)"))
        await until_blocked(db_url)
        deleting = asyncio.create_task(delete_a(db_url))
        await until_fenced(db_url)
        await until_blocked(db_url, 2)
    await writing
    await db.commit()
    assert (await deleting)["deleted"]["projects"] == 1 and names_a(db_url) == ["deletions"]


async def save_nothing_yet(db: Conn, then: str = "") -> None:
    query = "insert into projects (id, project, owner_id) values ('p-a', '{\"id\": \"p-a\"}', %s) "
    await db.execute((query + then).encode(), [A_ID])


async def until_blocked(url: str, count: int = 1) -> None:
    query = "select from pg_stat_activity where cardinality(pg_blocking_pids(pid)) > 0 "
    query += f"and datname = current_database() having count(*) >= {count}"
    await until_there(url, query)


@pytest.mark.parametrize("state", ["fenced", "deleted"])
async def test_postgres_itself_takes_nothing_more_for_them(
    state: str, db_url: str, world: World
) -> None:
    """Whatever process asks, also one of an older build."""
    a, _ = await fill(db_url)
    if state == "deleted":
        await delete_a(db_url)
    else:
        with pytest.MonkeyPatch.context() as patch, pytest.raises(Cut):
            cut_at("before the first run", patch)
            await delete_here(db_url)
    before = rows(db_url)
    member = "insert into members (id, issuer, subject, disabled_at) values "
    for query in (
        f"insert into projects (id, project, owner_id) values ('n', '{{\"id\": \"n\"}}', '{A_ID}')",
        "insert into runs (id, request, status, owner_id, project_id) "
        f"values ('n', '{{}}', 'running', '{A_ID}', null)",
        f"insert into imports values ('{A_ID}', '2026-01-01', 1) "
        "on conflict (owner_id, day) do update set used = imports.used + 1",
        "insert into legacy_claims (item, id, owner_id, proof, approved_by) "
        f"values ('projects', 'x', '{A_ID}', 'p', 'o')",
        f"update projects set owner_id = '{A_ID}' where id = 'old'",
        f"{member} ('{uuid4()}', '{A.issuer}', '{A.subject}', null)",
        f"{member} ('{uuid4()}', '{A.issuer}', '{A.subject}', now())",
        f"{member} ('{A_ID}', '{A.issuer}', 'user_other', null)",
        f"update members set subject = '{A.subject}' where id = '{B_ID}'",
        "update members set disabled_at = null, subject = 'x' where disabled_at is not null",
        f"update members set disabled_at = null where id = '{A_ID}'",
        f"insert into reports values ('{a}', '{a}', '{{}}')",
        f"insert into run_events values ('{a}', 1, '{{}}')",
    ):
        if state == "deleted" and "disabled_at = null" in query:
            continue  # A's row is gone, and C may be let in again
        with pytest.raises(psycopg.Error):
            alter(db_url, query)
    assert rows(db_url) == before
    alter(db_url, "update members set disabled_at = null where id = %s", UUID(int=0xC))
    assert await in_as(C) == 200


async def test_letting_them_in_again_that_began_before(
    db_url: str, db: Conn, world: World, ledger: Path
) -> None:
    """They were out already, and someone lets them in again right as the deletion begins, which is
    then cut off. The fence waits for that, and shuts them out after it."""
    a, b = await fill(db_url)
    alter(db_url, "update members set disabled_at = '2026-01-01' where id = %s", A_ID)
    untouched = ledger.read_text()
    await db.execute("update members set disabled_at = null where id = %s", [A_ID])
    with pytest.MonkeyPatch.context() as patch:
        cut_at("before the first run", patch)
        deleting = asyncio.create_task(delete_here(db_url))
        await until_blocked(db_url)
        assert not rows(db_url)["deletions"] and ledger.read_text() == untouched
        await db.commit()
        with pytest.raises(Cut):
            await deleting
    out = "select from members where id = %s and disabled_at is not null"
    assert (await db.execute(out, [A_ID])).rowcount == 1
    await db.commit()

    # The marker is enough by itself, however they came to be let in.
    alter(db_url, "alter table members disable trigger user")
    alter(db_url, "update members set disabled_at = null where id = %s", A_ID)
    alter(db_url, "alter table members enable trigger user")
    used = world.asked.copy()
    async with the_page() as client:
        assert {*await statuses(client, calls("p-a", a))} == {503}
    assert await unfinished() == (200, []) and world.asked == used
    # Nor does A count as a second owner beside B.
    alter(db_url, "update members set disabled_at = null where id = %s", B_ID)
    async with the_page() as client:
        assert (await client.get(f"/api/reports/{b}")).status_code == 200
        assert (await client.get(f"/api/reports/{a}")).status_code == 404
    await delete_here(db_url)
    assert names_a(db_url, a) == ["deletions"]


async def test_a_row_that_becomes_another_person_right_then(
    db_url: str, db: Conn, world: World, ledger: Path
) -> None:
    await fill(db_url)
    untouched = ledger.read_text()
    await db.execute("update members set subject = 'user_other' where id = %s", [A_ID])
    deleting = asyncio.create_task(delete_here(db_url))
    await until_blocked(db_url)
    await db.commit()
    before = rows(db_url)
    with pytest.raises(Refused, match="has the id"):
        await deleting
    assert rows(db_url) == before and ledger.read_text() == untouched


async def test_a_member_who_was_removed_before(db_url: str, world: World) -> None:
    a, _ = await fill(db_url)
    alter(db_url, "update members set disabled_at = '2026-01-01' where id = %s", A_ID)
    await delete_a(db_url)
    assert names_a(db_url, a) == ["deletions"]


# --- What the API keeps in memory ---------------------------------------------


@pytest.mark.parametrize("again", [True, False])
async def test_what_two_tabs_left_in_memory_is_gone_within_a_minute(
    again: bool, db_url: str, world: World, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """At once when one asks `again`. And an answer that is still being worked out is not given."""
    monkeypatch.setattr(hints, "time", clock)
    a, b = await fill(db_url)
    tabs = hints._tabs  # pyright: ignore[reportPrivateUsage]
    async with the_page() as one, the_page() as two:
        sizes = (await one.get(f"/api/reports/{a}")).json()["sizes"]

        def edit(report: str, tab: str, turn: int, **more: Any) -> dict[str, Any]:
            return {"report_id": report, "size": sizes[1], "tab": f"tab-{tab}-0001", "turn": turn}

        wanted = {"hints": {"sizes": sizes, "page": 0}}
        for client, report, tab in ((one, a, "one"), (two, a, "two")):
            assert (await client.post("/api/decide", json=edit(report, tab, 1))).status_code == 200
        working, go = asyncio.Event(), asyncio.Event()

        async def hold() -> None:
            working.set()
            await go.wait()

        monkeypatch.setattr(hints, "let_others_first", hold)
        batch = asyncio.create_task(one.post("/api/decide", json=edit(a, "one", 2) | wanted))
        await working.wait()
        await delete_a(db_url)
        assert len(tabs) == 2
        if not again:
            clock.now += 50
            hints.forget_old()
            assert not tabs
        go.set()
        late = await batch
        assert late.status_code == (503 if again else 409) and "hints" not in late.text
        late = await two.post("/api/decide", json=edit(a, "two", 2))
        assert late.status_code == 503 and "outcome" not in late.text
        assert not tabs
        only(db_url, B)
        answer = await two.post("/api/decide", json=edit(b, "two", 3) | wanted)
        assert answer.status_code == 200


@pytest.mark.parametrize("why", ["no member", "nobody can tell"])
async def test_asking_again_and_again_keeps_no_edit(
    why: str,
    db_url: str,
    world: World,
    clock: Clock,
    ledger: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Of someone who is refused."""
    monkeypatch.setattr(hints, "time", clock)
    monkeypatch.setattr(suppression, "LOOK_AGAIN_S", ())
    a, b = await fill(db_url)
    tabs = hints._tabs  # pyright: ignore[reportPrivateUsage]

    async def edit(report: str, turn: int) -> int:
        async with the_page() as client:
            asks = {"report_id": report, "size": SIZE, "tab": "tab-one-000001", "turn": turn}
            return (await client.post("/api/decide", json=asks)).status_code

    def edits() -> int:
        return sum(bool(tab.edit) for tab in tabs.values())

    assert await edit(a, 1) == 200 and edits() == 1
    if why == "no member":
        await delete_a(db_url)
    else:
        ledger.rename(ledger.with_suffix(".away"))
    for turn in range(2, 8):
        clock.now += 10
        assert await edit(a, turn) == 503
        if why == "no member":
            assert not tabs  # already before any sweep
        hints.forget_old()
    assert not edits()
    if why == "no member":
        only(db_url, B)
        assert await edit(b, 1) == 200 and edits() == 1


async def test_the_api_forgets_by_itself(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app_module, "FORGET_EVERY_S", 0.01)
    tabs = hints._tabs  # pyright: ignore[reportPrivateUsage]
    async with app_module.app.router.lifespan_context(app_module.app):
        long_ago = time.monotonic() - hints.A_TAB_IS_KEPT_S
        tabs["r", "t"] = hints._Tab(0, 0, long_ago)  # pyright: ignore[reportPrivateUsage]
        await until(lambda: not tabs)


# --- A backup from before -----------------------------------------------------


@contextmanager
def restored(url: str) -> Iterator[str]:
    """Another database with what was in this one until now."""
    with own_database(copy_of=str(conninfo_to_dict(url)["dbname"])) as name:
        yield url_of(name)


@pytest.fixture
async def backup(
    db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[str, str, str, dict[str, Any]]]:
    """Made while A and B each had a run to go on with. After it A paid for more, and was deleted.
    The API now runs on the backup."""
    a, b = await fill(db_url)
    alter(
        db_url,
        "insert into runs (id, request, status, owner_id, project_id, session_id, accepted_at) "
        "select 'to-go-on', request, 'running', owner_id, project_id, session_id, now() "
        "from runs where id = %s",
        b,
    )
    alter(db_url, "insert into spend_limits values ('to-go-on', 0.5)")
    with restored(db_url) as url:
        later = await start_for(db_url, A_ID, "p-a", THEIRS)
        await until_ended(db_url, later)
        said = await delete_a(db_url)
        monkeypatch.setenv("DATABASE_URL", url)
        monkeypatch.setattr(auth, "REQUESTS_PER_MINUTE", 10_000)
        monkeypatch.setattr(suppression, "LOOK_AGAIN_S", ())  # so many refusals would take long
        yield url, a, b, said


def limits(url: str, research: int = 4, prices: int = 3) -> None:
    """As the operator sets them again after a replay."""
    for bucket, usd in (("research", research), ("prices", prices)):
        alter(url, "update month_limits set limit_usd = %s where bucket = %s", usd, bucket)


async def all_is_shut(url: str, world: World, a: str, b: str) -> None:
    before, used = rows(url), (world.asked.copy(), world.explained, world.pages_read)
    for who, project, run in ((A, "p-a", a), (B, "p-b", b), (C, "p", "r")):
        async with acting_as(who) as client:
            assert {*await statuses(client, calls(project, run))} == {503}
            for fixed in ("demo", "sample"):
                assert (await client.get(f"/api/reports/{fixed}")).status_code == 503
    assert (await unfinished())[0] == 503
    assert not runs._tasks  # pyright: ignore[reportPrivateUsage]
    assert rows(url) == before
    assert (world.asked, world.explained, world.pages_read) == used


type Backup = tuple[str, str, str, dict[str, Any]]


async def test_a_backup_is_shut_until_all_deletions_are_replayed(
    backup: Backup, db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    url, a, b, last = backup
    assert {*names_a(url, a)} == {*OF_A_RUN, *OF_A_MEMBER}  # it all came back
    with psycopg.connect(url) as conn:
        found = conn.execute("select start_key::text from runs where id = %s", [a]).fetchone()
    assert found
    key = found[0]
    await all_is_shut(url, world, a, b)
    # The daily job too, which would pay for reading prices.
    process = await asyncio.create_subprocess_exec(
        *(sys.executable, "-m", "stack_finder", "prices", "run"),
        env=dict(os.environ) | {"DATABASE_URL": url},
        stdout=asyncio.subprocess.PIPE,
    )
    out, _ = await process.communicate()
    assert process.returncode == 1 and b"HTTPException" in out

    code, said = await command(url, "delete", WHO_A)
    assert code == 1 and "replay" in said["refused"]
    code, said = await command(url, "replay", Ledger().head())
    assert code == 1 and [*said] == ["refused"]
    await all_is_shut(url, world, a, b)

    code, said = await command(url, "replay", last["head"])
    assert code == 0 and said["deletions"] == 1 and said["head"] == last["head"], said
    assert said["month_limits_set_to_zero"] is True
    assert said["deleted"]["runs"] == 2 and said["deleted"]["reports"] == 1
    assert names_a(url, a, key) == ["deletions"]
    # What A spent after the backup is in the totals too.
    assert rows(url)["purged_charges"] == rows(db_url)["purged_charges"]
    assert rows(url)["deletions"] == rows(db_url)["deletions"]
    after = rows(url)
    limits(url)
    after = rows(url)
    code, said = await command(url, "replay", last["head"])
    assert code == 0 and said["month_limits_set_to_zero"] is False and rows(url) == after

    async with the_page() as client:
        assert {*await statuses(client, calls("p-a", a))} == {503}
        client.headers["idempotency-key"] = key  # of the run that the backup brought back
        assert {*await statuses(client, calls("p-a", a)[-2:])} == {503}
    asked = world.asked.total()
    assert await in_as(B, f"/api/reports/{b}") == 200
    only(url, B)
    assert await unfinished() == (200, ["to-go-on"])  # only B's
    await until_ended(url, "to-go-on")
    assert world.asked.total() == asked + 3 and await in_as(B, "/api/reports/to-go-on") == 200
    monkeypatch.setenv("DATABASE_URL", db_url)
    assert await in_as(B, f"/api/reports/{b}") == 200  # the first one may still be used as well


@pytest.mark.parametrize(
    "how", ["missing", "older", "empty", "cut short", "for everyone", "a link", "a folder"]
)
async def test_a_backup_without_the_right_ledger_stays_shut(
    how: str,
    backup: Backup,
    world: World,
    ledger: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    url, a, b, last = backup
    text = ledger.read_text()
    match how:
        case "missing":
            ledger.unlink()
        case "older":  # from before the deletion, as the backup is
            ledger.write_text(Ledger(databases=read_ledger().databases).model_dump_json())
        case "empty":
            ledger.write_text("")
        case "cut short":
            ledger.write_text(text[:-9])
        case "for everyone":
            ledger.chmod(0o644)
        case "a link":
            ledger.rename(ledger.with_suffix(".real"))
            ledger.symlink_to(ledger.with_suffix(".real"))
        case _:
            ledger.unlink()
            ledger.mkdir(0o700)
    await all_is_shut(url, world, a, b)
    code, said = await command(url, "replay", last["head"])
    assert code == 1 and [*said] == ["refused"]
    await all_is_shut(url, world, a, b)


async def test_a_backup_in_the_same_place_is_shut_too(
    backup: Backup, world: World, ledger: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The ledger knows that database already. But not without the deletion."""
    url, a, b, last = backup
    text = ledger.read_text()
    make_ledger(url, ledger)
    [here] = read_ledger().databases
    known = Ledger.model_validate_json(text)
    known.databases.append(here)
    ledger.write_text(known.model_dump_json())
    await all_is_shut(url, world, a, b)
    # Being kept out is not enough either: what was deleted is still there.
    alter(url, "update members set disabled_at = now() where id = %s", A_ID)
    alter(
        url,
        "insert into deletions (owner_id, person) values (%s, %s)",
        A_ID,
        known.deletions[0].person,
    )
    await all_is_shut(url, world, a, b)
    assert (await command(url, "replay", last["head"]))[0] == 0
    assert await in_as(A) == 503 and await in_as(B, f"/api/reports/{b}") == 200


async def test_a_restored_backup_has_nothing_to_spend_until_the_limits_are_set_again(
    db_url: str, world: World
) -> None:
    """Also not for a call that was only reserved when the backup was made."""
    await fill(db_url)
    alter(db_url, "insert into spend_limits values ('prices:2026-01-02', 1)")

    async def reserve(url: str) -> int | spending.Saved:
        async with connect(url) as conn:
            return await spending.reserve(
                conn, "prices:2026-01-02", "prices", "fake", Decimal("0.01"), "prices:x", "x"
            )

    await reserve(db_url)
    with restored(db_url) as url:
        assert (await command(url, "replay", Ledger().head()))[0] == 0
        for paid in (reserve(url), reserve(url)):
            with pytest.raises(SpendLimitReached):
                await paid
        limits(url)
        assert await reserve(url)
    assert await reserve(db_url)  # the one that was not restored


async def test_a_replay_that_is_cut_off_leaves_no_money_to_spend(
    backup: Backup, monkeypatch: pytest.MonkeyPatch
) -> None:
    url, _, _, last = backup
    with pytest.MonkeyPatch.context() as patch, pytest.raises(Cut):
        cut_at("before the ledger", patch)  # the limits are 0 by then
        await deletion.replay(url, last["head"])
    with psycopg.connect(url) as conn:
        assert conn.execute("select max(limit_usd) from month_limits").fetchone() == (0,)


@pytest.mark.parametrize(
    "when",
    [
        "before the first run",
        "between two runs",
        "at ai_calls",
        "at members",
        "before the ledger",
        "before the totals",
    ],
)
async def test_a_replay_that_is_cut_off_stays_shut_and_can_be_repeated(
    when: str, backup: Backup, db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    url, a, b, last = backup
    with pytest.MonkeyPatch.context() as patch:
        cut_at(when, patch)
        if when == "before the totals":

            async def cut(*_: Any) -> None:
                raise Cut

            patch.setattr(deletion, "_take_over", cut)
        with pytest.raises(Cut):
            await deletion.replay(url, last["head"])
    await all_is_shut(url, world, a, b)
    assert (await command(url, "replay", last["head"]))[0] == 0
    assert rows(url)["purged_charges"] == rows(db_url)["purged_charges"]
    assert names_a(url, a) == ["deletions"]
    assert await in_as(A) == 503 and await in_as(B, f"/api/reports/{b}") == 200


@pytest.mark.parametrize("which", ["another person has the id", "they have another id"])
async def test_a_replay_deletes_nobody_else(
    which: str, backup: Backup, world: World, ledger: Path
) -> None:
    """The backup is from before the deletion, so it has no marker to compare with."""
    url, a, b, _ = backup
    known = read_ledger().model_copy(deep=True)
    if which == "another person has the id":
        known.deletions[0].person = "0" * 64
    else:
        known.deletions[0].owner_id = uuid4()
    ledger.write_text(known.model_dump_json())
    before = rows(url), ledger.read_text()
    code, said = await command(url, "replay", known.head())  # even if it is taken for the right one
    assert code == 1 and "id" in said["refused"]
    assert (rows(url), ledger.read_text()) == before
    await all_is_shut(url, world, a, b)


async def test_a_replay_needs_all_its_rights_before_it_begins(
    backup: Backup, world: World, ledger: Path
) -> None:
    url, a, b, last = backup
    with ordinary_role(url) as (admin, role, theirs):
        admin.execute(await grants(role))
        before = rows(url), ledger.read_text()
        for thing, code in (
            ("execute on function pg_control_system()", 3),
            ("execute on function pg_control_checkpoint()", 3),
            ("delete on run_events", 1),
            ("update (disabled_at) on members", 1),
            ("update on month_limits", 1),
        ):
            whose = "public" if "function" in thing else role
            admin.execute(f'revoke {thing} from "{whose}"'.replace('"public"', "public").encode())
            assert (await command(theirs, "replay", last["head"]))[0] == code, thing
            assert (rows(url), ledger.read_text()) == before
            admin.execute(f'grant {thing} to "{whose}"'.replace('"public"', "public").encode())
        await all_is_shut(url, world, a, b)
        assert (await command(theirs, "replay", last["head"]))[0] == 0
    assert names_a(url, a) == ["deletions"] and await in_as(B, f"/api/reports/{b}") == 200


@pytest.mark.parametrize(
    "when",
    [
        "before the fence is saved",
        "before the first run",
        "between two runs",
        "at members",
        "before the ledger is told",
    ],
)
async def test_an_older_backup_cannot_end_a_deletion_that_was_cut_off(
    when: str, db_url: str, world: World, ledger: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After the backup A paid for more, and for something whose cost nobody knows. Only the first
    database can tell, so only there can it end. Then the backup takes those totals."""
    a, b = await fill(db_url)
    with restored(db_url) as url:
        later = await start_for(db_url, A_ID, "p-a", THEIRS)
        await until_ended(db_url, later)
        alter(
            db_url,
            "insert into ai_calls (scope, purpose, model, estimate_usd) values (%s, 'x', 'y', 0.4)",
            later,
        )
        spent = spent_in_all(db_url)
        with pytest.MonkeyPatch.context() as patch, pytest.raises(Cut):
            cut_at(when, patch)
            await delete_here(db_url)
        monkeypatch.setenv("DATABASE_URL", url)
        monkeypatch.setattr(auth, "REQUESTS_PER_MINUTE", 10_000)
        monkeypatch.setattr(suppression, "LOOK_AGAIN_S", ())
        before, text, head = rows(url), ledger.read_text(), read_ledger().head()
        code, said = await command(url, "replay", head)
        assert code == 1 and "not finished" in said["refused"]
        assert (await command(url, "delete", WHO_A))[0] == 1
        assert rows(url) == before and ledger.read_text() == text
        await all_is_shut(url, world, a, b)
        if when != "before the fence is saved":  # then it is known that this is an older copy
            known = read_ledger().model_copy(deep=True)
            make_ledger(url, ledger)  # as if it were in the same place
            [known.deletions[0].began_in] = known.databases = read_ledger().databases
            ledger.write_text(known.model_dump_json())
            code, said = await command(url, "delete", WHO_A)
            assert code == 1 and "newer copy" in said["refused"] and rows(url) == before
            await all_is_shut(url, world, a, b)
            ledger.write_text(text)

        code, last = await command(db_url, "delete", WHO_A)
        assert code == 0 and spent_in_all(db_url) == spent
        assert (await command(url, "replay", last["head"]))[0] == 0
        totals = rows(url)["purged_charges"]
        assert totals == rows(db_url)["purged_charges"] and any("0,0,1,0.4" in t for t in totals)
        assert names_a(url, a) == ["deletions"]
        assert await in_as(A) == 503 and await in_as(B, f"/api/reports/{b}") == 200


@pytest.mark.parametrize("when", ["before the fence is saved", "before the fence is noted"])
async def test_a_copy_that_was_opened_before_cannot_end_it_either(
    when: str, db_url: str, world: World, ledger: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The ledger knows both databases by then. The second has less of what A spent."""
    a, b = await fill(db_url)
    with restored(db_url) as url:
        assert (await command(url, "replay", Ledger().head()))[0] == 0
        assert len(read_ledger().databases) == 2
        later = await start_for(db_url, A_ID, "p-a", THEIRS)
        await until_ended(db_url, later)
        alter(
            db_url,
            "insert into ai_calls (scope, purpose, model, estimate_usd) values (%s, 'x', 'y', 0.4)",
            later,
        )
        spent = spent_in_all(db_url)
        assert spent > spent_in_all(url)
        with pytest.MonkeyPatch.context() as patch, pytest.raises(Cut):
            cut_at(when, patch)
            await delete_here(db_url)
        monkeypatch.setenv("DATABASE_URL", url)
        monkeypatch.setattr(auth, "REQUESTS_PER_MINUTE", 10_000)
        monkeypatch.setattr(suppression, "LOOK_AGAIN_S", ())
        before, text = rows(url), ledger.read_text()
        for name, said in (("delete", WHO_A), ("replay", read_ledger().head())):
            code, answer = await command(url, name, said)
            assert code == 1 and "where it began" in answer["refused"]
        assert rows(url) == before and ledger.read_text() == text
        await all_is_shut(url, world, a, b)

        code, last = await command(db_url, "delete", WHO_A)
        assert code == 0 and spent_in_all(db_url) == spent
        assert (await command(url, "replay", last["head"]))[0] == 0
        assert (await command(db_url, "replay", last["head"]))[0] == 0
        [totals, others] = [rows(u)["purged_charges"] for u in (db_url, url)]
        assert totals == others and any(",y,0,0,1,0.4" in t for t in totals)
        for u in (url, db_url):
            monkeypatch.setenv("DATABASE_URL", u)
            assert spent_in_all(u) == spent and names_a(u, a) == ["deletions"]
            assert await in_as(A) == 503 and await in_as(B, f"/api/reports/{b}") == 200


async def test_a_backup_from_the_middle_of_a_deletion(
    db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It has the fence, but not what was paid after it. So it waits too, and counts all once."""
    a, b = await fill(db_url)
    spent = spent_in_all(db_url)
    with pytest.MonkeyPatch.context() as patch, pytest.raises(Cut):
        cut_at("between two runs", patch)
        await delete_here(db_url)
    head = read_ledger().head()
    with restored(db_url) as url:
        assert (await command(url, "replay", head))[0] == 1
        last = await delete_here(db_url)
        monkeypatch.setenv("DATABASE_URL", url)
        assert await in_as(B) == 503
        code, said = await command(url, "replay", last["head"])
        assert code == 0 and said["head"] == last["head"] and said["deleted"]["runs"] == 1
        assert spent_in_all(url) == spent and names_a(url, a) == ["deletions"]
        assert await in_as(A) == 503 and await in_as(B, f"/api/reports/{b}") == 200
        monkeypatch.setenv("DATABASE_URL", db_url)
        assert await in_as(B) == 200 and spent_in_all(db_url) == spent


async def test_neons_own_timeline_makes_a_branch_another_database(db: Conn) -> None:
    """A branch there has the same identifier, oid and Postgres timeline. Elsewhere there is no such
    setting, and what the ledger knows stays the same."""

    async def identity() -> str:
        row = await (await db.execute(f"select {suppression.IDENTITY}".encode())).fetchone()
        assert row
        return row[0]

    async def timeline(value: str) -> None:
        await db.execute("select set_config('neon.timeline_id', %s, false)", [value])

    rows = await db.execute(
        "select encode(sha256(convert_to(concat_ws('|', s.system_identifier, d.oid, "
        "c.timeline_id), 'UTF8')), 'hex') from pg_control_system() s, pg_control_checkpoint() c, "
        "pg_database d "
        "where d.datname = current_database()"
    )
    plain = await rows.fetchone()
    assert plain and await identity() == plain[0]
    await suppression.check_open(db)

    await timeline("")
    assert await identity() == plain[0]
    await timeline("a" * 32)
    first = await identity()
    await timeline("b" * 32)
    assert len({plain[0], first, await identity()}) == 3
    with pytest.raises(HTTPException) as shut:
        await suppression.check_open(db)
    assert shut.value.status_code == 503


async def test_a_moment_between_the_ledger_and_the_database_is_waited_out(
    db_url: str, ledger: Path
) -> None:
    """The command saves one just before the other. Nobody else hears of that."""
    ready = ledger.read_text()
    person = "0" * 64
    began = read_ledger().model_copy(deep=True)
    began.deletions.append(
        Deletion(owner_id=uuid4(), person=person, began_in="", started_at=datetime.now(UTC))
    )
    ledger.write_text(began.model_dump_json())
    asking = asyncio.create_task(in_as(B))
    await asyncio.sleep(0.1)
    assert not asking.done()
    query = "insert into deletions (owner_id, person) values (%s, %s)"
    alter(db_url, query, began.deletions[0].owner_id, person)
    assert await asking == 200
    ledger.write_text(ready)
    assert await in_as(B) == 503


async def test_an_older_ledger_beside_a_database_that_is_ahead(db_url: str, ledger: Path) -> None:
    older = ledger.read_text()
    await delete_a(db_url)
    ledger.write_text(older)
    assert await in_as(B) == 503 and (await unfinished())[0] == 503
    code, said = await command(db_url, "delete", WHO_A)
    assert code == 1 and "not in the ledger" in said["refused"]
    code, said = await command(db_url, "replay", Ledger().head())
    assert code == 1 and "not in the ledger" in said["refused"]


@pytest.mark.parametrize("where", ["the database", "the ledger"])
async def test_the_same_owner_id_for_someone_else_is_not_the_same_deletion(
    where: str, db_url: str, world: World, ledger: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One of the two was changed or mixed up. Nothing is opened or deleted on such a guess."""
    monkeypatch.setattr(suppression, "LOOK_AGAIN_S", ())
    _, b = await fill(db_url)
    last = await delete_a(db_url)
    assert await in_as(B, f"/api/reports/{b}") == 200
    if where == "the database":
        alter(db_url, "update deletions set person = %s", "0" * 64)
    else:
        known = read_ledger().model_copy(deep=True)
        known.deletions[0].person = "0" * 64
        ledger.write_text(known.model_dump_json())
        last["head"] = known.head()  # even if it is taken for the right one
    before = rows(db_url)
    assert await in_as(A) == await in_as(B) == 503 and (await unfinished())[0] == 503
    for what, said in (("delete", WHO_A), ("replay", last["head"])):
        code, answer = await command(db_url, what, said)
        assert code == 1 and "not in the ledger" in answer["refused"]
    assert rows(db_url) == before


async def test_a_database_that_only_says_it_is_finished(
    db_url: str, world: World, ledger: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Such as one put together from two backups: the marker is newer than the rest. `replay` looks
    for itself, and takes the totals of the ledger."""
    a, _ = await fill(db_url)
    with restored(db_url) as url:
        last = await delete_a(db_url)
        [known] = read_ledger().deletions
        alter(url, "update members set disabled_at = now() where id = %s", A_ID)
        alter(
            url,
            "insert into deletions values (%s, %s, %s, %s)",
            *(known.owner_id, known.person, known.started_at, known.finished_at),
        )
        alter(url, "insert into purged_charges values ('2026-01-01', 'other', 1, 1, 1, 1)")
        monkeypatch.setenv("DATABASE_URL", url)
        with pytest.MonkeyPatch.context() as patch, pytest.raises(Cut):
            cut_at("before the first run", patch)
            await deletion.replay(url, last["head"])
        assert await in_as(B) == 503  # the ledger does not know this database yet
        code, said = await command(url, "replay", last["head"])
        assert code == 0 and said["deleted"]["runs"] == 2 and names_a(url, a) == ["deletions"]
        assert rows(url)["purged_charges"] == rows(db_url)["purged_charges"]
        assert await in_as(A) == 503 and await in_as(B) == 200


async def test_a_backup_from_before_there_were_deletions(old_url: str) -> None:
    """The API answers 503, not 500, until it is migrated."""
    async with connect(old_url) as conn:
        await conn.set_autocommit(True)
        with pytest.raises(Exception) as no:
            await auth.owner(conn)
    assert getattr(no.value, "status_code", None) == 503


def test_what_is_saved_can_be_read_again(ledger: Path) -> None:
    full = Ledger.model_validate_json(
        '{"databases": ["d"], "deletions": [{"owner_id": "00000000-0000-0000-0000-00000000000a", '
        '"person": "p", "began_in": "d", "started_at": "2026-01-01T00:00:00Z", '
        '"finished_at": null}], "charges": '
        '[{"day": "2026-01-01", "model": "m", "settled_calls": 1, "settled_usd": "0.0100", '
        '"unresolved_calls": 0, "unresolved_usd": "0"}]}'
    )
    deletion._write(full)  # pyright: ignore[reportPrivateUsage]
    assert read_ledger() == full and full.head().startswith("1-")
    assert [p.name for p in ledger.parent.iterdir()] == [ledger.name]
