"""The operator adds a member, and gives one what was saved before anything had an owner."""

# ruff: noqa: ASYNC240  a small file on this disk, and nothing else has to go on meanwhile

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

import psycopg
import pytest

from stack_finder import auth, deletion, members
from stack_finder.auth import Principal
from stack_finder.db import Conn, migrate
from stack_finder.deletion import Member
from stack_finder.sample import sample_report
from stack_finder.suppression import Ledger

from .conftest import add_people
from .people import A_ID, B_ID, C_ID, A, B, acting_as
from .test_deletion import command as deletion_command
from .test_deletion import delete_a, restored, rows, until_blocked

NEW = {"issuer": A.issuer, "subject": "user_new"}
PROOF = {"owner_id": str(A_ID), "proof": "MARKER-OF-PROOF 1", "approved_by": "MARKER-OF-PERSON"}


async def command(url: str, *args: str, said: object) -> tuple[int, dict[str, Any]]:
    """The real one, with nothing that it does not need. What it prints names nobody."""
    env = {n: os.environ[n] for n in ("PATH", "HOME", "DELETION_LEDGER") if n in os.environ}
    process = await asyncio.create_subprocess_exec(
        *(sys.executable, "-m", "stack_finder", "members", *args),
        env=env | {"DATABASE_URL": url},
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    told = said if isinstance(said, str) else json.dumps(said)
    async with asyncio.timeout(60):
        out, err = await process.communicate(told.encode())
    assert process.returncode is not None
    for private in ("MARKER", "user_", A.issuer, url, "Traceback"):
        assert private not in out.decode() + err.decode()
    return process.returncode, json.loads(out)


async def owner_of(url: str, subject: str) -> object:
    async with await psycopg.AsyncConnection.connect(url) as conn:
        return await auth.owner(conn, Principal(A.issuer, subject, "sess_new"))


# --- members add --------------------------------------------------------------


async def test_add_makes_a_member_once(db_url: str) -> None:
    code, said = await command(db_url, "add", said=NEW)
    assert code == 0 and said["new"] is True
    assert str(await owner_of(db_url, "user_new")) == said["owner_id"]
    before = rows(db_url)
    assert await command(db_url, "add", said=NEW) == (0, said | {"new": False})
    assert rows(db_url) == before


@pytest.mark.parametrize(
    "said",
    [
        "",
        "not json",
        "[]",
        {"subject": "user_new"},
        NEW | {"extra": "1"},
        NEW | {"issuer": "http://clerk.test.invalid"},
        NEW | {"issuer": f"{A.issuer}/"},
        NEW | {"issuer": f"{A.issuer}/path"},
        NEW | {"issuer": f"{A.issuer}?q=1"},
        NEW | {"issuer": "https://someone@clerk.test.invalid"},
        NEW | {"issuer": "https://"},
        NEW | {"issuer": f"{A.issuer}\n"},
        NEW | {"subject": "user_"},
        NEW | {"subject": "sess_new"},
        NEW | {"subject": "user_né"},
        NEW | {"subject": "user_new "},
        NEW | {"subject": 1},
    ],
)
async def test_add_takes_only_a_person_who_is_written_as_a_sign_in_names_them(
    db_url: str, said: object
) -> None:
    before = rows(db_url)
    code, answer = await command(db_url, "add", said=said)
    assert code == 1 and answer == {"refused": "The input is not as this command reads it"}
    assert rows(db_url) == before


async def test_add_refuses_who_was_deleted(db_url: str) -> None:
    who = Member(owner_id=A_ID, issuer=A.issuer, subject=A.subject)
    said = await deletion.delete(db_url, who)
    await deletion.delete(db_url, who.model_copy(update={"code": said["code"]}))
    before = rows(db_url)
    code, answer = await command(db_url, "add", said={"issuer": A.issuer, "subject": A.subject})
    assert code == 1 and answer == {"refused": "This person was deleted"}
    assert rows(db_url) == before
    code, answer = await command(db_url, "add", said=NEW)
    assert code == 0 and answer["new"] is True


@pytest.mark.parametrize("args", [("add",), ("claim-old",), ("claim-old", "--apply")])
async def test_nothing_is_done_while_the_ledger_and_the_database_differ(
    db_url: str, ledger: Path, args: tuple[str, ...]
) -> None:
    before = rows(db_url)
    ledger.write_text(Ledger(databases=["another"]).model_dump_json())
    code, said = await command(db_url, *args, said=NEW if args == ("add",) else PROOF)
    assert code == 1 and said["refused"].startswith("This database is shut")
    assert rows(db_url) == before


# --- members claim-old --------------------------------------------------------


def a_report(id: str, project_id: str = "p1") -> str:
    report = sample_report()
    project = report.project.model_copy(update={"id": project_id})
    return report.model_copy(update={"id": id, "project": project}).model_dump_json()


def a_project(id: str) -> str:
    return sample_report().project.model_copy(update={"id": id}).model_dump_json()


def save_old(conn: psycopg.Connection, id: str, status: str, project_id: str, report: str) -> None:
    request = json.dumps({"project": {"id": project_id}})
    add = "insert into runs (id, request, status) values (%s, %s, %s)"
    conn.execute(add, [id, request, status])
    conn.execute("insert into spend_limits values (%s, 1)", [id])
    if report:
        conn.execute("insert into reports values (%s, %s, %s)", [id, id, report])


async def old_data(url: str) -> None:
    """One of each kind, from before anything had an owner. Then members, and B has something."""
    with psycopg.connect(url) as conn:
        for id, inside in (("p1", "p1"), ("p-b", "p-b"), ("p-odd", "another"), ("p2", "p2")):
            add = "insert into projects (id, project) values (%s, %s)"
            conn.execute(add, [id, a_project(inside)])
        save_old(conn, "good", "done", "p1", a_report("good"))
        save_old(conn, "plain", "failed", "p1", "")
        save_old(conn, "running", "running", "p1", a_report("running"))
        save_old(conn, "nowhere", "done", "p9", a_report("nowhere", "p9"))
        save_old(conn, "bad-project", "done", "p-odd", a_report("bad-project", "p-odd"))
        short = {"id": "unreadable", "project": {"id": "p1", "name": "MARKER-OF-OLD"}}
        save_old(conn, "unreadable", "done", "p1", json.dumps(short))
        save_old(conn, "disputed", "done", "p1", a_report("disputed", "p2"))
        save_old(conn, "theirs", "done", "p-b", a_report("theirs", "p-b"))
        conn.execute("insert into reports values ('detached', null, %s)", [a_report("detached")])
    await migrate(url)
    add_people(url)
    with psycopg.connect(url) as conn:
        for item, id in (("projects", "p-b"), ("runs", "theirs")):
            conn.execute(
                "insert into legacy_claims (item, id, owner_id, proof, approved_by) "
                "values (%s, %s, %s, 'MARKER-OF-B', 'someone')",
                [item, id, B_ID],
            )


COUNTS = {
    "visible": {"projects": 2, "runs": 3, "reports": 1},
    "hidden": {
        "projects": {"claimed_for_someone_else": 1, "project_names_another": 1},
        "runs": {
            "run_still_running": 1,
            "project_and_request_differ": 2,
            "claimed_for_someone_else": 1,
            "run_unreadable": 1,  # it is done, and `get_run` reads its report
        },
        "reports": {
            "run_still_running": 1,
            "project_and_request_differ": 2,
            "claimed_for_someone_else": 1,
            "report_unreadable": 1,
            "report_disputed": 2,
        },
    },
}


def owners(url: str, table: str) -> dict[str, object]:
    with psycopg.connect(url) as conn:
        return dict(conn.execute(f"select id, owner_id from {table}".encode()).fetchall())


async def test_claim_old_counts_first_and_saves_only_when_told(
    old_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    await old_data(old_url)
    before = rows(old_url)
    dry = {"did": "nothing, this was a dry run"} | COUNTS
    assert await command(old_url, "claim-old", said=PROOF) == (0, dry)
    assert rows(old_url) == before

    applied = {"did": "claimed"} | COUNTS
    assert await command(old_url, "claim-old", "--apply", said=PROOF) == (0, applied)
    mine = {id for id, who in owners(old_url, "runs").items() if who == A_ID}
    assert mine == {"good", "plain", "unreadable", "disputed"}
    assert {id for id, who in owners(old_url, "projects").items() if who} == {"p1", "p2"}
    assert {who for who in owners(old_url, "runs").values()} == {A_ID, None}
    with psycopg.connect(old_url) as conn:
        claims = conn.execute(
            "select item, id from legacy_claims where owner_id = %s order by 1, 2", [A_ID]
        ).fetchall()
    assert claims == [("projects", "p1"), ("projects", "p2")] + [
        ("runs", id) for id in sorted(mine)
    ]

    monkeypatch.setenv("DATABASE_URL", old_url)
    async with acting_as(A) as client:
        assert (await client.get("/api/reports/good")).status_code == 200
        for id in ("running", "nowhere", "disputed", "theirs", "detached"):
            assert (await client.get(f"/api/reports/{id}")).status_code == 404
    async with acting_as(B) as client:
        assert (await client.get("/api/reports/good")).status_code == 404

    # Again, it finds nothing more to give, and touches nothing that has an owner.
    after = rows(old_url)
    code, said = await command(
        old_url, "claim-old", "--apply", said=PROOF | {"owner_id": str(B_ID)}
    )
    assert code == 0 and said["visible"] == {"projects": 1, "runs": 1, "reports": 1}
    now = owners(old_url, "runs")
    assert all(now[id] == A_ID for id in mine) and now["theirs"] == B_ID
    assert rows(old_url)["reports"] == after["reports"]


@pytest.mark.parametrize("apply", [(), ("--apply",)])
async def test_claim_old_counts_as_visible_only_what_the_api_can_read(
    old_url: str, monkeypatch: pytest.MonkeyPatch, apply: tuple[str, ...]
) -> None:
    one_old(old_url)
    with psycopg.connect(old_url) as conn:
        conn.execute("""insert into projects (id, project) values ('bare', '{"id": "bare"}')""")
        for id in ("no-limit", "odd-event"):
            save_old(conn, id, "failed", "p1", "")
        conn.execute("delete from spend_limits where scope = 'no-limit'")
        conn.execute("""insert into run_events values ('odd-event', 1, '{"message": "x"}')""")
    await migrate(old_url)
    add_people(old_url)
    code, said = await command(old_url, "claim-old", *apply, said=PROOF)
    assert code == 0
    assert said["visible"] == {"projects": 1, "runs": 1, "reports": 1}
    assert said["hidden"]["projects"] == {"project_unreadable": 1}
    assert said["hidden"]["runs"] == {"run_has_no_spend_limit": 1, "run_unreadable": 1}
    if apply:
        monkeypatch.setenv("DATABASE_URL", old_url)
        async with acting_as(A) as client:
            assert (await client.get("/api/runs/good")).status_code == 200
            assert (await client.get("/api/runs/no-limit")).status_code == 404


async def test_claim_old_saves_all_or_nothing(old_url: str) -> None:
    await old_data(old_url)
    with psycopg.connect(old_url) as conn:
        conn.execute("""
            create function no_more() returns trigger language plpgsql as
                $$ begin raise exception 'MARKER-OF-FAULT'; end $$;
            create trigger no_more before update on runs for each row
                when (old.id = 'unreadable') execute function no_more();
        """)
    before = rows(old_url)
    code, said = await command(old_url, "claim-old", "--apply", said=PROOF)
    assert code == 3 and said["not_finished"].startswith("RaiseException")
    assert rows(old_url) == before


async def test_of_two_claims_at_once_only_one_says_it_got_something(old_url: str) -> None:
    one_old(old_url)
    await migrate(old_url)
    add_people(old_url)
    with psycopg.connect(old_url) as holder:
        holder.execute("select from projects where id = 'p1' for update")
        claims = [
            asyncio.create_task(
                command(old_url, "claim-old", "--apply", said=PROOF | {"owner_id": str(who)})
            )
            for who in (A_ID, B_ID)
        ]
        await until_blocked(old_url, 2)
    answers = sorted(await asyncio.gather(*claims), key=lambda answer: answer[0])
    assert [code for code, _ in answers] == [0, 1]
    assert answers[1][1] == {
        "refused": "This changed while it was being claimed. Do the dry run again"
    }
    assert len({*owners(old_url, "projects").values(), *owners(old_url, "runs").values()}) == 1


@pytest.mark.parametrize(
    "said",
    [
        PROOF | {"owner_id": "00000000-0000-0000-0000-000000000099"},
        PROOF | {"owner_id": str(C_ID)},  # disabled
        PROOF | {"owner_id": "user_a"},
        PROOF | {"proof": " \n"},
        PROOF | {"approved_by": ""},
        {name: value for name, value in PROOF.items() if name != "proof"},
        PROOF | {"apply": True},
    ],
)
async def test_claim_old_needs_a_member_and_a_proof(old_url: str, said: dict[str, Any]) -> None:
    await old_data(old_url)
    before = rows(old_url)
    code, _ = await command(old_url, "claim-old", "--apply", said=said)
    assert code == 1
    assert rows(old_url) == before


# --- A backup, and what had no owner ------------------------------------------


def one_old(url: str) -> None:
    """What `claim-old` gives, and what it never can."""
    with psycopg.connect(url) as conn:
        conn.execute("insert into projects (id, project) values ('p1', %s)", [a_project("p1")])
        save_old(conn, "good", "done", "p1", a_report("good"))
        conn.execute("insert into reports values ('detached', null, %s)", [a_report("detached")])


async def claim_for_a(url: str) -> None:
    await members.claim_old(url, members.Claim.model_validate_json(json.dumps(PROOF)), apply=True)


@pytest.mark.parametrize("when", ["before migrate", "before the claim"])
async def test_a_backup_from_before_the_owners_were_set_is_not_replayed(
    old_url: str, ledger: Path, when: str
) -> None:
    """What A had is not theirs in it, so deleting A again would leave all of it."""
    one_old(old_url)
    if when == "before the claim":
        await migrate(old_url)
        add_people(old_url)
    with restored(old_url) as backup:
        await migrate(old_url)
        if when == "before migrate":
            add_people(old_url)
        await claim_for_a(old_url)
        last = await delete_a(old_url)
        await migrate(backup)
        before = rows(backup), ledger.read_text()
        code, said = await deletion_command(backup, "replay", last["head"])
        assert code == 1 and "from before the owners were set" in said["refused"], said
        assert (rows(backup), ledger.read_text()) == before


@pytest.mark.parametrize("when", ["after the claim", "after the deletion"])
async def test_a_backup_from_after_the_claim_is_replayed_with_what_has_no_owner(
    old_url: str, when: str
) -> None:
    one_old(old_url)
    await migrate(old_url)
    add_people(old_url)
    await claim_for_a(old_url)
    last = await delete_a(old_url) if when == "after the deletion" else {}
    with restored(old_url) as backup:
        last = last or await delete_a(old_url)  # their claims go with them
        code, said = await deletion_command(backup, "replay", last["head"])
        assert code == 0 and said["kept_without_an_owner"]["reports"] == 1, said


async def test_the_first_launch_is_not_held_up(old_url: str, ledger: Path) -> None:
    """A new ledger, and nothing has an owner yet."""
    one_old(old_url)
    await migrate(old_url)
    ledger.unlink()
    assert (await deletion_command(old_url, "new"))[0] == 0
    code, added = await command(old_url, "add", said=NEW)
    assert code == 0
    proof = PROOF | {"owner_id": added["owner_id"]}
    for args in (("claim-old",), ("claim-old", "--apply")):
        code, said = await command(old_url, *args, said=proof)
        assert code == 0 and said["visible"] == {"projects": 1, "runs": 1, "reports": 1}


async def test_an_empty_ledger_replays_what_has_no_owner_and_it_can_still_be_claimed(
    old_url: str,
) -> None:
    one_old(old_url)
    await migrate(old_url)
    add_people(old_url)
    with restored(old_url) as backup:
        code, said = await deletion_command(backup, "replay", Ledger().head())
        assert code == 0 and said["kept_without_an_owner"]["runs"] == 1, said
        code, said = await command(backup, "claim-old", "--apply", said=PROOF)
        assert code == 0 and said["visible"] == {"projects": 1, "runs": 1, "reports": 1}


async def test_claim_old_in_a_database_with_nothing_old(db_url: str, db: Conn) -> None:
    code, said = await command(db_url, "claim-old", said=PROOF)
    assert code == 0
    assert said["visible"] == {"projects": 0, "runs": 0, "reports": 0}
    assert said["hidden"] == {"projects": {}, "runs": {}, "reports": {}}
