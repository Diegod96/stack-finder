"""Deletes one member and all that is theirs, for good, and does it again in a restored backup.

For an operator, at the command line only. The API is another process and is never told: it sees the
row in `deletions` and the ledger (suppression.py). Every step can be cut off anywhere and repeated.
"""

import argparse
import asyncio
import fcntl
import json
import os
import sys
import time
from collections import Counter
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any
from uuid import UUID

from psycopg import sql
from psycopg.rows import class_row
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .db import Conn, connect
from .logs import broke
from .suppression import (
    IDENTITY,
    Charge,
    Deletion,
    Ledger,
    NoLedger,
    ledger_path,
    read_ledger,
)

# An AI call that was sent is let finish, so that its cost is known. It takes 180 at most, and the
# run asks before the next one.
RUNS_MAY_TAKE_S = 200
# For any one lock. A request of theirs that began before has its connection for 15 at most.
A_LOCK_MAY_TAKE_S = 20

CHECKPOINTS = ("checkpoints", "checkpoint_writes", "checkpoint_blobs")  # of LangGraph, by run
# In this order. Once the first has gone, no row in `reports` may still point at the run.
OF_A_RUN = {
    "reports": "run_id = %(id)s or (id = %(id)s and run_id is null)",
    **dict.fromkeys(CHECKPOINTS, "thread_id = %(id)s"),
    "run_events": "run_id = %(id)s",
    "ai_calls": "scope = %(id)s",
    "spend_limits": "scope = %(id)s",
    "runs": "id = %(id)s",
}
OF_A_MEMBER = {
    "legacy_claims": "owner_id = %(id)s",
    "imports": "owner_id = %(id)s",
    "projects": "owner_id = %(id)s",
    "members": "id = %(id)s",
}

# What the operator's role needs, and all it needs.
GRANTS = """\
grant select, delete on {owned} to {role};
grant update (disabled_at) on members to {role};
grant select, insert, update on deletions to {role};
grant select, insert, update, delete on purged_charges to {role};
"""


class Refused(Exception):
    """Nothing was changed. Says why, without naming anyone."""


class NotFinished(Exception):
    """They are kept out, but some of their data is still there. The command must be repeated."""


class Member(BaseModel):
    """Who to delete, as all three were read elsewhere, such as from Clerk and from `members`."""

    model_config = ConfigDict(extra="forbid")

    owner_id: UUID
    issuer: str = Field(min_length=1)
    subject: str = Field(min_length=1)
    code: str | None = None
    """What the command said when it was asked without one."""


type Said = dict[str, object]


# --- The commands -------------------------------------------------------------


async def new(url: str) -> Said:
    """An empty ledger, for a database that has no members yet. One with members may be a backup."""
    with _alone():
        path = ledger_path()
        if path.is_symlink() or path.exists():
            raise Refused("There already is a file at DELETION_LEDGER")
        async with _connected(url) as conn:
            for table in ("members", "deletions"):
                if (await conn.execute(f"select from {table} limit 1".encode())).rowcount:
                    raise Refused("This database has had members, so it needs the ledger it had")
            ledger = Ledger(databases=[await _identity(conn)])
        _write(ledger)
    return {"did": "made an empty ledger", "head": ledger.head()}


async def delete(url: str, who: Member) -> Said:
    """Without the right code this only counts. Once it has begun, it goes on without one."""
    began = time.monotonic()
    with _alone():
        ledger = read_ledger().model_copy(deep=True)
        async with _connected(url) as conn:
            person = sha256(f"{who.issuer}\n{who.subject}".encode()).hexdigest()
            known = next((d for d in ledger.deletions if d.owner_id == who.owner_id), None)
            await _check_same(conn, ledger, may_miss=known)
            found = await conn.execute(
                "select from members where id = %s and issuer = %s and subject = %s",
                [who.owner_id, who.issuer, who.subject],
            )
            if known.person != person if known else not found.rowcount:
                raise Refused("There is no member with this owner id, issuer and subject")
            if known is None:
                if any(d.finished_at is None for d in ledger.deletions):
                    raise Refused("Another deletion is not finished. Repeat that one first")
                code = sha256(f"{ledger.head()} {who.owner_id}".encode()).hexdigest()[:12]
                if who.code != code:
                    counts = await _count(conn, who.owner_id)
                    return {"did": "nothing yet", "would_delete": counts, "code": code}
                known = Deletion(owner_id=who.owner_id, person=person, started_at=datetime.now(UTC))
                ledger.deletions.append(known)
            if known.finished_at:
                return {"did": "nothing, it was done before", "head": ledger.head()}
            await _fence(conn, [known], ledger)
            fenced = time.monotonic()
            gone = await _finish(conn, known, ledger)
    return {
        "did": "deleted",
        "deleted": gone,
        "kept_without_an_owner": await _unowned(url),
        "seconds_until_kept_out": round(fenced - began, 3),
        "seconds": round(time.monotonic() - began, 3),
        "head": ledger.head(),
    }


async def replay(url: str, head: str) -> Said:
    """For a restored backup, after `migrate` and before anything else uses it. `head` is what the
    last command said, so that an older copy of the ledger is not taken for the last one."""
    began = time.monotonic()
    with _alone():
        ledger = read_ledger().model_copy(deep=True)
        if ledger.head() != head:
            raise Refused("This ledger is not the one that the last command left")
        async with _connected(url) as conn:
            if {*await _saved(conn)} - {_key(d) for d in ledger.deletions}:
                raise Refused("The database knows of a deletion that is not in the ledger")
            for known in ledger.deletions:
                again = await conn.execute(
                    "select from members where id <> %s and person_of(issuer, subject) = %s",
                    [known.owner_id, known.person],
                )
                if again.rowcount:
                    raise Refused("Someone who was deleted is a member here under another id")
            await _fence(conn, ledger.deletions)
            saved = await _saved(conn)
            gone = Counter[str]()
            done = [d for d in ledger.deletions if d.finished_at]
            behind = [d for d in done if not saved[_key(d)]]
            for known in done:  # also one that says it is finished here, as that costs nothing
                gone += await _purge(conn, known.owner_id)
            if behind or done == ledger.deletions:
                await _take_over(conn, done, ledger.charges)
            for known in ledger.deletions:  # the last one at most
                if known.finished_at is None:
                    gone += await _finish(conn, known, ledger)
            if (here := await _identity(conn)) not in ledger.databases:
                ledger.databases.append(here)
                _write(ledger)  # only now may anything else use this database
    return {
        "did": "replayed",
        "deletions": len(ledger.deletions),
        "deleted": dict(gone),
        "kept_without_an_owner": await _unowned(url),
        "seconds": round(time.monotonic() - began, 3),
        "head": ledger.head(),
    }


# --- The steps ----------------------------------------------------------------


async def _fence(conn: Conn, deletions: list[Deletion], ledger: Ledger | None = None) -> None:
    """From here on nobody lets them in. The ledger is saved with the row still open, so a cut in
    between leaves everyone out instead of only seeming done."""
    async with conn.transaction():
        for known in deletions:
            await conn.execute(
                "update members set disabled_at = now() where id = %s and disabled_at is null",
                [known.owner_id],
            )
            await conn.execute(
                "insert into deletions (owner_id, person, started_at) values (%s, %s, %s) "
                "on conflict (owner_id) do nothing",
                [known.owner_id, known.person, known.started_at],
            )
        if ledger:
            _write(ledger)


async def _finish(conn: Conn, known: Deletion, ledger: Ledger) -> Counter[str]:
    gone = await _purge(conn, known.owner_id)
    rows = await conn.execute(
        "update deletions set finished_at = coalesce(finished_at, now()) where owner_id = %s "
        "returning finished_at",
        [known.owner_id],
    )
    row = await rows.fetchone()
    assert row
    known.finished_at = row[0]
    async with conn.cursor(row_factory=class_row(Charge)) as cursor:
        await cursor.execute("select * from purged_charges order by day, model")
        ledger.charges = await cursor.fetchall()
    _write(ledger)
    return gone


async def _purge(conn: Conn, owner_id: UUID) -> Counter[str]:
    async with conn.transaction():  # waits for each write of theirs that began before the fence
        await conn.execute("select from members where id = %s for update", [owner_id])
    tables = await _tables(conn)
    gone = Counter[str]()
    until = time.monotonic() + RUNS_MAY_TAKE_S
    rows = await conn.execute(
        "select id from runs where owner_id = %s order by created_at", [owner_id]
    )
    left = [id for (id,) in await rows.fetchall()]
    while left:
        at_work: list[str] = []
        for run_id in left:
            if (counts := await _purge_run(conn, run_id, tables)) is None:
                at_work.append(run_id)
            else:
                gone += counts
        left = at_work
        if left and time.monotonic() >= until:
            raise NotFinished(f"{len(left)} runs are still at work")
        if left:
            await asyncio.sleep(0.5)
    async with conn.transaction():
        for table, theirs in OF_A_MEMBER.items():
            gone += await _delete(conn, table, theirs, owner_id)
    return gone


async def _purge_run(conn: Conn, run_id: str, tables: set[str]) -> Counter[str] | None:
    """All of it at once. None while something works on it, in whatever process: that has this lock
    on the connection it saves checkpoints with (workflow/runs.py)."""
    async with conn.transaction():
        rows = await conn.execute(
            "select pg_try_advisory_xact_lock(hashtextextended(%s, 0))", [run_id]
        )
        if (row := await rows.fetchone()) is None or not row[0]:
            return None
        await conn.execute(
            """
            insert into purged_charges
            select (created_at at time zone 'utc')::date, model,
                count(actual_usd), coalesce(sum(actual_usd), 0),
                count(*) - count(actual_usd),
                coalesce(sum(estimate_usd) filter (where actual_usd is null), 0)
            from ai_calls where scope = %s group by 1, 2
            on conflict (day, model) do update set
                settled_calls = purged_charges.settled_calls + excluded.settled_calls,
                settled_usd = purged_charges.settled_usd + excluded.settled_usd,
                unresolved_calls = purged_charges.unresolved_calls + excluded.unresolved_calls,
                unresolved_usd = purged_charges.unresolved_usd + excluded.unresolved_usd
            """,
            [run_id],
        )
        gone = Counter[str]()
        for table, its in OF_A_RUN.items():
            if table in tables:
                gone += await _delete(conn, table, its, run_id)
        return gone


async def _delete(conn: Conn, table: str, which: str, id: object) -> Counter[str]:
    done = await conn.execute(f"delete from {table} where {which}".encode(), {"id": id})
    return Counter({table: done.rowcount})


async def _take_over(conn: Conn, done: list[Deletion], charges: list[Charge]) -> None:
    """The ledger's totals also have what was spent after the backup was made. Only once, because a
    deletion that goes on from here adds to them."""
    async with conn.transaction():
        await conn.execute("delete from purged_charges")
        for charge in charges:
            await conn.execute(
                "insert into purged_charges values (%(day)s, %(model)s, %(settled_calls)s, "
                "%(settled_usd)s, %(unresolved_calls)s, %(unresolved_usd)s)",
                charge.model_dump(),
            )
        for known in done:
            await conn.execute(
                "update deletions set finished_at = %s where owner_id = %s",
                [known.finished_at, known.owner_id],
            )


# --- What there is ------------------------------------------------------------


async def _check_same(conn: Conn, ledger: Ledger, may_miss: Deletion | None) -> None:
    """Like the API's own look, but it says what is wrong, and goes on with what was cut off."""
    if await _identity(conn) not in ledger.databases:
        raise Refused("The ledger does not know this database. A backup needs `replay` first")
    saved = await _saved(conn)
    listed = {_key(d): d for d in ledger.deletions}
    if {*saved} - {*listed}:
        raise Refused("The database knows of a deletion that is not in the ledger")
    for key, known in listed.items():
        if key not in saved and (known is not may_miss or known.finished_at):
            raise Refused("The ledger knows of a deletion that is not in the database")
        if known.finished_at and not saved[key]:
            raise Refused("A deletion was not finished in this database. It needs `replay`")


type _Key = tuple[UUID, str]


def _key(known: Deletion) -> _Key:
    return known.owner_id, known.person


async def _saved(conn: Conn) -> dict[_Key, bool]:
    """Those in the database, and whether each is finished."""
    rows = await conn.execute("select owner_id, person, finished_at is not null from deletions")
    return {(owner_id, person): done for owner_id, person, done in await rows.fetchall()}


async def _identity(conn: Conn) -> str:
    row = await (await conn.execute(f"select {IDENTITY}".encode())).fetchone()
    assert row
    return row[0]


async def _tables(conn: Conn) -> set[str]:
    """Those of LangGraph are only made by the first run."""
    names = [*OF_A_RUN]
    rows = await conn.execute(
        "select n from unnest(%s::text[]) n where to_regclass(n) is not null", [names]
    )
    return {name for (name,) in await rows.fetchall()}


async def _count(conn: Conn, owner_id: UUID) -> dict[str, int]:
    tables = await _tables(conn)
    counts = dict[str, int]()
    for table, which in OF_A_RUN.items():
        if table in tables:
            query = (
                f"select from runs r, lateral (select from {table} where "
                f"{which.replace('%(id)s', 'r.id')}) t where r.owner_id = %(id)s"
            )
            counts[table] = (await conn.execute(query.encode(), {"id": owner_id})).rowcount
    for table, which in OF_A_MEMBER.items():
        query = f"select from {table} where {which}"
        counts[table] = (await conn.execute(query.encode(), {"id": owner_id})).rowcount
    return counts


async def _unowned(url: str) -> dict[str, int]:
    """From before anything had an owner. Whose it is cannot be known, so it is left alone."""
    async with _connected(url) as conn:
        counts = dict[str, int]()
        for table, which in {
            "projects": "owner_id is null",
            "runs": "owner_id is null",
            "reports": "run_id is null or run_id in (select id from runs where owner_id is null)",
        }.items():
            found = await conn.execute(f"select from {table} where {which}".encode())
            counts[table] = found.rowcount
        return counts


@asynccontextmanager
async def _connected(url: str) -> AsyncIterator[Conn]:
    async with connect(url) as conn:
        await conn.set_autocommit(True)
        await conn.execute(f"set lock_timeout = '{A_LOCK_MAY_TAKE_S}s'".encode())
        yield conn


# --- The ledger ---------------------------------------------------------------


@contextmanager
def _alone() -> Iterator[None]:
    try:
        lock = open(os.open(f"{ledger_path()}.lock", os.O_CREAT | os.O_RDWR, 0o600))
    except OSError:
        raise NoLedger("The folder of the ledger cannot be used") from None
    with lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused("Another command is at work") from None
        yield


def _write(ledger: Ledger) -> None:
    """All of it or nothing, also when the machine stops."""
    path = ledger_path()
    with NamedTemporaryFile(dir=path.parent, prefix=f"{path.name}.", delete=False) as file:
        try:
            file.write(ledger.model_dump_json(indent=1).encode())
            file.flush()
            os.fsync(file.fileno())
            os.replace(file.name, path)
        except BaseException:
            Path(file.name).unlink(missing_ok=True)
            raise
    folder = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(folder)
    finally:
        os.close(folder)


# --- The command line ---------------------------------------------------------


def add_commands(parser: argparse.ArgumentParser) -> None:
    """Adds new, delete, replay, grants. `args.run(args)` returns the exit code."""
    commands = parser.add_subparsers(dest="deletion_command", required=True)

    def add(name: str, help: str) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=help)
        command.set_defaults(run=run)
        return command

    add("new", "make an empty ledger for a database without members")
    add("delete", 'delete a member. Reads {"owner_id", "issuer", "subject", "code"} from its input')
    add("replay", "delete all of them again in a restored backup. Reads the last head from input")
    grants = add("grants", "print what the operator's own database role needs")
    grants.add_argument("role")


def run(args: argparse.Namespace) -> int:
    """One line of JSON. 0 done, 1 refused with nothing changed, 2 a code is needed, 3 repeat it."""
    if args.deletion_command == "grants":
        role = sql.Identifier(args.role).as_string()
        print(GRANTS.format(owned=", ".join([*OF_A_RUN, *OF_A_MEMBER]), role=role), end="")
        return 0
    code, said = 1, dict[str, Any]()
    try:
        url = os.environ.get("DELETION_DATABASE_URL")
        if not url:
            raise Refused("DELETION_DATABASE_URL is not set")
        if args.deletion_command == "new":
            said = asyncio.run(new(url))
        elif args.deletion_command == "delete":
            said = asyncio.run(delete(url, Member.model_validate_json(sys.stdin.read())))
        else:
            said = asyncio.run(replay(url, sys.stdin.read().strip()))
        code = 2 if "code" in said else 0
    except ValidationError:  # its text quotes the input
        said = {"refused": "The input is not a member"}
    except (Refused, NoLedger) as no:
        said = {"refused": str(no)}
    except (Exception, KeyboardInterrupt, asyncio.CancelledError) as error:
        why = str(error) if isinstance(error, NotFinished) else broke(error)
        code, said = 3, {"not_finished": why, "next": "Repeat the same command"}
    print(json.dumps(said))
    return code
