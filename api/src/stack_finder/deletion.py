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
from contextlib import asynccontextmanager, contextmanager, suppress
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import IO, Any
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
    open_sending_lock,
    person_of,
    read_ledger,
)

# An AI call that was sent is let finish, so that its cost is known. It takes 180 at most, and the
# run asks before the next one.
RUNS_MAY_TAKE_S = 200
# For any one lock. A request of theirs that began before has its connection for 15 at most. A paid
# one that is being sent has their row during its last check, and while each of
# its parts is written (permission.py). Mostly that is milliseconds, but nothing bounds the sum. So
# this may be too short, and then they are not kept out yet.
A_LOCK_MAY_TAKE_S = 30

# Issuer and subject of the owner that `new` adds. Made up, as nobody signs in here.
OWNER = ("https://owner.stack-finder.invalid", "user_owner")

CHECKPOINTS = ("checkpoints", "checkpoint_writes", "checkpoint_blobs")  # of LangGraph, by run
# In this order. Once the first has gone, no row in `reports` may still point at the run.
OF_A_RUN = {
    # As `get_report` in workflow/runs.py. See DISPUTED for the others.
    "reports": "run_id = %(id)s and id = run_id and report ->> 'id' = run_id and "
    "report #>> '{project,id}' = (select x.project_id from runs x where x.id = reports.run_id)",
    **dict.fromkeys(CHECKPOINTS, "thread_id = %(id)s"),
    "run_events": "run_id = %(id)s",
    "run_inputs": "run_id = %(id)s",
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

# Reports from before anything had an owner that name a run of theirs, in any place, but are not in
# every place about that run and its project. Whose they are cannot be known here.
DISPUTED = f"""
with theirs as (select id from runs where owner_id = any(%(owners)s))
select from reports where (
    id in (select id from theirs) or run_id in (select id from theirs)
    or (run_id is distinct from id and report ->> 'id' in (select id from theirs))
) and ({OF_A_RUN["reports"].replace("%(id)s", "id")}) is not true
"""

# What the operator's role needs, and all it needs. `_check_rights` looks for the same.
GRANTS = """\
do $grants$ declare t text; begin
    foreach t in array '{{{owned}}}'::text[] loop
        if to_regclass(t) is not null then  -- the first run makes some of them
            execute format('grant select, delete on %I to %s', t, {role_text});
        end if;
    end loop;
end $grants$;
grant update (disabled_at) on members to {role};
grant select, insert, update on deletions to {role};
grant select, insert, update, delete on purged_charges to {role};
grant select, update on month_limits to {role};
"""


class Refused(Exception):
    """Nothing was changed. Says why, without naming anyone."""


class NotFinished(Exception):
    """Something took too long. The command must be repeated."""


class Disputed(Exception):
    """How many reports may be someone else's. Nothing was deleted, and a person must decide."""


class Member(BaseModel):
    """Who to delete, as all three were read elsewhere, such as from `members`."""

    model_config = ConfigDict(extra="forbid")

    owner_id: UUID
    issuer: str = Field(min_length=1)
    subject: str = Field(min_length=1)
    code: str | None = None
    """What the command said when it was asked without one."""


type Said = dict[str, object]


# --- The commands -------------------------------------------------------------


async def new(url: str) -> Said:
    """An empty ledger, and then the owner, for a database that has no members yet. One with members
    may be a backup."""
    with _alone():
        path = ledger_path()
        if path.is_symlink() or path.exists():
            raise Refused("There already is a file at DELETION_LEDGER")
        async with _connected(url) as conn:
            for table in ("members", "deletions"):
                if (await conn.execute(f"select from {table} limit 1".encode())).rowcount:
                    raise Refused("This database has had members, so it needs the ledger it had")
            may = await conn.execute(
                "select from pg_class where oid = 'members'::regclass "
                "and has_table_privilege(oid, 'insert')"
            )
            if not may.rowcount:
                raise Refused("This role may not add the owner. It has no members (insert)")
            ledger = Ledger(databases=[await _identity(conn)])
            async with conn.transaction():  # so that a cut in between leaves neither
                await conn.execute("insert into members (issuer, subject) values (%s, %s)", OWNER)
                _write(ledger)
    return {"did": "made an empty ledger and added the owner", "head": ledger.head()}


async def delete(url: str, who: Member, so_far: Said | None = None) -> Said:
    """Without the right code this only counts. Once it has begun, it goes on without one. `so_far`
    gets what is true at each moment, for when this is cut off."""
    began = time.monotonic()
    so_far = {} if so_far is None else so_far
    with _alone():
        ledger = read_ledger().model_copy(deep=True)
        person = person_of(who.issuer, who.subject)
        known = next((d for d in ledger.deletions if d.owner_id == who.owner_id), None)
        so_far["kept_out"] = "no" if known is None else "yes" if known.fenced else "unknown"
        async with _connected(url) as conn:
            await _check_rights(conn)
            here = await _identity(conn)
            await _check_same(conn, here, ledger, may_miss=known)
            found = await conn.execute(
                "select from members where id = %s and issuer = %s and subject = %s",
                [who.owner_id, who.issuer, who.subject],
            )
            if known.person != person if known else not found.rowcount:
                raise Refused("There is no member with this owner id, issuer and subject")
            if known is None:
                for other in ledger.deletions:  # one that waits for a person must not stop the rest
                    if not other.finished_at and not await _disputed(conn, [other.owner_id]):
                        raise Refused("Another deletion is not finished. Repeat that one first")
                code = sha256(f"{ledger.head()} {who.owner_id}".encode()).hexdigest()[:12]
                if who.code != code:
                    counts = await _count(conn, who.owner_id)
                    return {
                        "did": "nothing yet",
                        "would_delete": counts,
                        "disputed_reports": await _disputed(conn, [who.owner_id]),
                        "code": code,
                    }
                known = Deletion(
                    owner_id=who.owner_id,
                    person=person,
                    began_in=here,
                    started_at=datetime.now(UTC),
                )
                ledger.deletions.append(known)
            if known.finished_at:
                return {"did": "nothing, it was done before", "head": ledger.head()}
            with open_sending_lock(person) as lock:
                async with _fence(conn, [known]):
                    await _until_all_is_sent(lock)
                    # With the row still open, so a cut in between leaves everyone out instead of
                    # only seeming done.
                    if so_far["kept_out"] == "no":
                        so_far["kept_out"] = "unknown"
                    _write(ledger)
            if so_far["kept_out"] != "yes":
                so_far |= {
                    "kept_out": "yes",
                    "seconds_until_kept_out": round(time.monotonic() - began, 3),
                }
            known.fenced = True
            _write(ledger)
            if count := await _disputed(conn, [known.owner_id]):
                raise Disputed(count)
            gone = await _finish(conn, known, ledger)
            with suppress(FileNotFoundError):
                os.unlink(lock.name)
            unowned = await _unowned(conn)
    return {
        "did": "deleted",
        "deleted": gone,
        "kept_without_an_owner": unowned,
        **so_far,
        "seconds": round(time.monotonic() - began, 3),
        "head": ledger.head(),
    }


async def replay(url: str, head: str) -> Said:
    """For a restored backup, after `migrate` and before anything else uses it. `head` is what the
    last command said, so that an older copy of the ledger is not taken for the last one. It never
    finishes a deletion: what they spent after the backup is only known where that began. So the
    head stays the same, and what was cut off can be repeated with it.

    A database that the ledger does not know also lacks what was spent after the backup, so both
    month limits go to 0 until a person sets them again."""
    began = time.monotonic()
    with _alone():
        ledger = read_ledger().model_copy(deep=True)
        if ledger.head() != head:
            raise Refused("This ledger is not the one that the last command left")
        if any(d.finished_at is None for d in ledger.deletions):
            raise Refused("A deletion is not finished. Repeat `delete` where it began, then this")
        async with _connected(url) as conn:
            here = await _identity(conn)
            await _check_rights(conn)
            saved, listed = {*await _saved(conn)}, {_key(d) for d in ledger.deletions}
            if saved - listed:
                raise Refused("The database knows of a deletion that is not in the ledger")
            if listed - saved:
                await _check_owners_were_set(conn)
            owners = [d.owner_id for d in ledger.deletions]
            if count := await _disputed(conn, owners):
                raise Disputed(count)
            async with _fence(conn, ledger.deletions):
                pass
            gone = Counter[str]()
            for known in ledger.deletions:  # also one that is finished here, as that costs nothing
                gone += await _purge(conn, known.owner_id)
            await _take_over(conn, ledger)
            if restored := here not in ledger.databases:
                await conn.execute("update month_limits set limit_usd = 0")  # before it opens
                ledger.databases.append(here)
                _write(ledger)  # only now may anything else use this database
            unowned = await _unowned(conn)
    return {
        "did": "replayed",
        "deletions": len(ledger.deletions),
        "deleted": dict(gone),
        "kept_without_an_owner": unowned,
        "month_limits_set_to_zero": restored,
        "seconds": round(time.monotonic() - began, 3),
        "head": ledger.head(),
    }


# --- The steps ----------------------------------------------------------------


@asynccontextmanager
async def _fence(conn: Conn, deletions: list[Deletion]) -> AsyncIterator[None]:
    """After this nobody lets them in. Inside, it is written but not yet saved."""
    ids, persons = [d.owner_id for d in deletions], [d.person for d in deletions]
    async with conn.transaction():
        # Waits for whoever is changing them right now, also when they are out already: that may be
        # to let them in again. And for a paid request of theirs that is being sent.
        await conn.execute(
            "select from members where id = any(%s) order by id for no key update", [ids]
        )
        await _check_people(conn, ids, persons)
        await conn.execute(
            "update members set disabled_at = coalesce(disabled_at, now()) where id = any(%s)",
            [ids],
        )
        await conn.execute(
            "insert into deletions (owner_id, person, started_at) "
            "select * from unnest(%s::uuid[], %s::text[], %s::timestamptz[]) "
            "on conflict (owner_id) do nothing",
            [ids, persons, [d.started_at for d in deletions]],
        )
        yield


async def _until_all_is_sent(lock: IO[str]) -> None:
    """Those of their paid requests whose connection to Postgres was lost have no row locked any
    more. They still have this. A new one can only begin after us, and then finds them gone."""
    until = time.monotonic() + A_LOCK_MAY_TAKE_S
    while True:
        try:
            return fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if time.monotonic() >= until:
                raise NotFinished("A paid request of theirs is still being sent") from None
        await asyncio.sleep(0.05)


async def _check_people(conn: Conn, ids: list[UUID], persons: list[str]) -> None:
    """Whoever has the id must be that person, and that person must not have another id."""
    wrong = await conn.execute(
        """
        with gone as (select * from unnest(%s::uuid[], %s::text[]) g (id, person)),
            here as (select id, person_of(issuer, subject) as person from members)
        select from here join gone using (id) where here.person <> gone.person
        union all
        select from here join gone using (person) where here.id <> gone.id
        """,
        [ids, persons],
    )
    if wrong.rowcount:
        raise Refused("Someone here has the id of who was deleted, or is them under another id")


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


async def _take_over(conn: Conn, ledger: Ledger) -> None:
    """Its totals also have what was spent after the backup was made."""
    async with conn.transaction():
        await conn.execute("delete from purged_charges")
        for charge in ledger.charges:
            await conn.execute(
                "insert into purged_charges values (%(day)s, %(model)s, %(settled_calls)s, "
                "%(settled_usd)s, %(unresolved_calls)s, %(unresolved_usd)s)",
                charge.model_dump(),
            )
        await conn.execute(
            "update deletions d set finished_at = l.finished_at "
            "from unnest(%s::uuid[], %s::timestamptz[]) l (owner_id, finished_at) "
            "where d.owner_id = l.owner_id",
            [[d.owner_id for d in ledger.deletions], [d.finished_at for d in ledger.deletions]],
        )


# --- What there is ------------------------------------------------------------


async def _check_same(conn: Conn, here: str, ledger: Ledger, may_miss: Deletion | None) -> None:
    """Like the API's own look, but it says what is wrong, and goes on with what was cut off."""
    if here not in ledger.databases:
        raise Refused("The ledger does not know this database. A backup needs `replay` first")
    if any(d.finished_at is None and d.began_in != here for d in ledger.deletions):
        raise Refused("A deletion is not finished. Repeat `delete` where it began")
    saved = await _saved(conn)
    listed = {_key(d): d for d in ledger.deletions}
    if {*saved} - {*listed}:
        raise Refused("The database knows of a deletion that is not in the ledger")
    for key, known in listed.items():
        if known.finished_at and not saved.get(key):
            raise Refused("A deletion was not finished in this database. It needs `replay`")
        if key not in saved and (known is not may_miss or known.fenced):
            raise Refused("A deletion began in a newer copy of this database, and must end there")


type _Key = tuple[UUID, str]


def _key(known: Deletion) -> _Key:
    return known.owner_id, known.person


async def _saved(conn: Conn) -> dict[_Key, bool]:
    """Those in the database, and whether each is finished."""
    rows = await conn.execute("select owner_id, person, finished_at is not null from deletions")
    return {(owner_id, person): done for owner_id, person, done in await rows.fetchall()}


async def _check_rights(conn: Conn) -> None:
    """All of them, before anything is changed. A table that is not there yet needs none."""
    every = [
        (table, right) for table in (*OF_A_RUN, *OF_A_MEMBER) for right in ("select", "delete")
    ]
    every += [("deletions", right) for right in ("select", "insert", "update")]
    every += [("purged_charges", right) for right in ("select", "insert", "update", "delete")]
    every += [("month_limits", right) for right in ("select", "update")]
    rows = await conn.execute(
        """
        select t || ' (' || r || ')' from unnest(%s::text[], %s::text[]) e (t, r)
        where not has_table_privilege(to_regclass(t), r)
        union all
        select 'members (update)' where not has_column_privilege('members', 'disabled_at', 'update')
        """,
        [[table for table, _ in every], [right for _, right in every]],
    )
    if missing := [name for (name,) in await rows.fetchall()]:
        raise Refused(f"This role needs what `grants` says. It has no {', '.join(missing)}")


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


async def _disputed(conn: Conn, owners: list[UUID]) -> int:
    return (await conn.execute(DISPUTED.encode(), {"owners": owners})).rowcount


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


async def _unowned(conn: Conn) -> dict[str, int]:
    """From before anything had an owner. Whose it is cannot be known, so it is left alone."""
    counts = dict[str, int]()
    for table, which in {
        "projects": "owner_id is null",
        "runs": "owner_id is null",
        "reports": "run_id is null or run_id in (select id from runs where owner_id is null)",
    }.items():
        found = await conn.execute(f"select from {table} where {which}".encode())
        counts[table] = found.rowcount
    return counts


async def _check_owners_were_set(conn: Conn) -> None:
    """For a backup that does not know of a deletion. From before `claim-old`, what they had is not
    theirs in it, so nothing would delete it. A claim shows that it is from after. Claims go with
    their member, so a backup that knows all the deletions is not asked."""
    if (await conn.execute("select from legacy_claims limit 1")).rowcount:
        return
    if any((await _unowned(conn)).values()):
        raise Refused(
            "This backup is from before the owners were set, so nobody can tell what was deleted. "
            "A later backup is needed"
        )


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

    add("new", "make an empty ledger and add the owner, for a database without members")
    add("delete", 'delete a member. Reads {"owner_id", "issuer", "subject", "code"} from its input')
    add("replay", "delete all of them again in a restored backup. Reads the last head from input")
    grants = add("grants", "print what the operator's own database role needs")
    grants.add_argument("role")


def run(args: argparse.Namespace) -> int:
    """One line of JSON. 0 done, 1 refused with nothing changed, 2 a code is needed, 3 repeat it,
    4 a person must decide first. With 3 and 4 `delete` also says whether they are kept out by now:
    yes, no, or unknown when it was cut off while that was being saved."""
    if args.deletion_command == "grants":
        role = sql.Identifier(args.role).as_string()
        owned = ",".join([*OF_A_RUN, *OF_A_MEMBER])
        text = sql.Literal(role).as_string()
        print(GRANTS.format(owned=owned, role=role, role_text=text), end="")
        return 0
    code, said = 1, dict[str, Any]()
    so_far: Said = {}
    try:
        url = os.environ.get("DELETION_DATABASE_URL")
        if not url:
            raise Refused("DELETION_DATABASE_URL is not set")
        if args.deletion_command == "new":
            said = asyncio.run(new(url))
        elif args.deletion_command == "delete":
            who = Member.model_validate_json(sys.stdin.read())
            said = asyncio.run(delete(url, who, so_far))
        else:
            said = asyncio.run(replay(url, sys.stdin.read().strip()))
        code = 2 if "code" in said else 0
    except ValidationError:  # its text quotes the input
        said = {"refused": "The input is not a member"}
    except (Refused, NoLedger) as no:
        said = {"refused": str(no)}
    except Disputed as error:
        why = "Some reports name their runs but may be someone else's. Nothing was deleted"
        code, said = 4, {"unresolved": why, "disputed_reports": error.args[0], **so_far}
        said["next"] = "Settle whose they are, as the README says. Then repeat the same command"
    except (Exception, KeyboardInterrupt, asyncio.CancelledError) as error:
        why = str(error) if isinstance(error, NotFinished) else broke(error)
        code, said = 3, {"not_finished": why, **so_far, "next": "Repeat the same command"}
    print(json.dumps(said))
    return code
