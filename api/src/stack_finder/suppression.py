"""Whether this database may be used at all: not after a backup came back with what was deleted.

DELETION_LEDGER is a private file that lists every deletion. It is no part of the database, so it is
in none of its backups. Everything that shows a member's data, goes on with a run or pays for
something reads both together. While they differ all of it is refused, until `stack-finder deletion`
has made them the same again.
"""

import asyncio
import fcntl
import logging
import os
import stat
from datetime import date, datetime
from decimal import Decimal
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from typing import IO, Any
from uuid import UUID

from fastapi import HTTPException
from psycopg.errors import InsufficientPrivilege, UndefinedFunction, UndefinedTable
from psycopg.rows import TupleRow
from pydantic import BaseModel, ConfigDict

from .db import Conn
from .logs import broke

# In between two looks. `deletion` saves the file a moment before the database.
LOOK_AGAIN_S = (0.05, 0.2, 0.75)

# A copy of a database is another one, and so is one that was started from a backup. Postgres lets
# every role read these unless someone took that away. Then nothing opens. On Neon all three stay
# the same for every branch and restore, but its server gives each its own `neon.timeline_id`.
# Elsewhere that is not set, and concat_ws leaves it out.
IDENTITY = """(
    select encode(sha256(convert_to(concat_ws('|', s.system_identifier, d.oid, c.timeline_id,
        nullif(current_setting('neon.timeline_id', true), '')), 'UTF8')), 'hex')
    from pg_control_system() s, pg_control_checkpoint() c, pg_database d
    where d.datname = current_database()
)"""

_IS_OPEN = f"""(
    {IDENTITY} = any(%(databases)s) and not exists (
        select from unnest(%(listed)s::uuid[], %(persons)s::text[]) l (owner_id, person)
        full join deletions d using (owner_id, person)
        where l.owner_id is null or d.owner_id is null
            or (d.finished_at is null and d.owner_id = any(%(finished)s::uuid[]))
    )
)"""


# Of the row `m` in `members`. A marker counts by itself, whatever `disabled_at` says.
IS_MEMBER = (
    "(m.disabled_at is null and not exists (select from deletions gone where gone.owner_id = m.id))"
)

log = logging.getLogger(__name__)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Deletion(_Strict):
    owner_id: UUID
    person: str
    """The sha256 of who they are, so they are known again under another id."""
    began_in: str
    """The database, as in `databases`. Only there is all that they spent, so only there it ends."""
    started_at: datetime
    fenced: bool = False
    """Whether the database is known to have saved its row. If that row is not there, it is an older
    copy, and not one in which this deletion was cut off as it began."""
    finished_at: datetime | None = None


class Charge(_Strict):
    """A row of `purged_charges`."""

    day: date
    model: str
    settled_calls: int
    settled_usd: Decimal
    unresolved_calls: int
    unresolved_usd: Decimal


class Ledger(_Strict):
    databases: list[str] = []
    deletions: list[Deletion] = []
    charges: list[Charge] = []

    def head(self) -> str:
        """Another one after each change. Whoever has the last one knows an old file by it."""
        said = self.model_dump_json(exclude={"databases"})
        return f"{len(self.deletions)}-{sha256(said.encode()).hexdigest()[:16]}"


class NoLedger(Exception):
    """It is missing, broken, or open to others."""


def ledger_path() -> Path:
    path = os.environ.get("DELETION_LEDGER")
    if not path:
        raise NoLedger("DELETION_LEDGER is not set")
    return Path(path)


def person_of(issuer: str, subject: str) -> str:
    return sha256(f"{issuer}\n{subject}".encode()).hexdigest()  # as in 0009


def open_sending_lock(person: str) -> IO[str]:
    """A file beside the ledger. Each paid request of theirs shares its lock while it leaves this
    machine, and the command that keeps them out must have it alone. Unlike a lock in Postgres it
    does not end with a connection. ponytail: only for processes on one machine with the same
    ledger. More machines need something that the provider itself checks."""
    flags = os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW
    try:
        return open(f"{ledger_path()}.{person}", opener=lambda path, _: os.open(path, flags, 0o600))
    except OSError:
        raise NoLedger("The folder of the ledger cannot be used") from None


def share_sending_lock(person: str) -> IO[str]:
    """Look whether they are a member after this, and close it once all is sent. 503 at once while
    it is taken, or when nobody can tell."""
    try:
        lock = open_sending_lock(person)
    except NoLedger as error:
        log.error("nothing can be sent: %s", broke(error))
        raise HTTPException(503, "Try again.") from None
    try:
        fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        raise HTTPException(503, "Try again.") from None
    return lock


def read_ledger() -> Ledger:
    path = ledger_path()
    try:
        found = path.lstat()
    except OSError:
        raise NoLedger("There is no ledger") from None
    if not stat.S_ISREG(found.st_mode) or found.st_mode & 0o077:
        raise NoLedger("The ledger must be a file that only its owner can read")
    return _read(path, found.st_ino, found.st_mtime_ns, found.st_size)


@lru_cache(maxsize=1)
def _read(path: Path, *_: int) -> Ledger:
    try:
        return Ledger.model_validate_json(path.read_bytes())
    except (OSError, ValueError):
        raise NoLedger("The ledger cannot be read") from None


async def when_open(conn: Conn, query: str, **values: object) -> list[TupleRow]:
    """The rows of a query that only reads, from the same moment as the look at both lists.
    503 when they differ. Its first column must never be null."""
    closed = HTTPException(503, "Stack Finder is closed for now. Try again later.")
    asks = f"select o.open, q.* from (select {_IS_OPEN} as open) o left join ({query}) q on o.open"
    for wait in (*LOOK_AGAIN_S, None):
        try:
            ledger = read_ledger()
            found = await conn.execute(asks.encode(), values | _expected(ledger))
        except (NoLedger, UndefinedTable, UndefinedFunction, InsufficientPrivilege) as error:
            # Also when it is older than 0009, or this role may not look.
            log.error("this database is shut: %s", broke(error))
            raise closed from None
        rows = await found.fetchall()
        if rows[0][0]:
            return [row[1:] for row in rows if row[1] is not None]
        if wait is None:
            break
        await asyncio.sleep(wait)
    log.error("this database is shut: it and the ledger differ")
    raise closed


async def check_open(conn: Conn) -> None:
    await when_open(conn, "select 1")


def _expected(ledger: Ledger) -> dict[str, Any]:
    return {
        "databases": ledger.databases,
        "listed": [d.owner_id for d in ledger.deletions],
        "persons": [d.person for d in ledger.deletions],
        "finished": [d.owner_id for d in ledger.deletions if d.finished_at],
    }
