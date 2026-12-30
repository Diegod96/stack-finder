"""Adds a member, and gives one what was saved before anything had an owner.

Only one member may be active, or the API is closed (`owner` in auth.py). `deletion new` adds that
one to a new database.

For an operator, at the command line only. Each command first asks whether this database may be used
(suppression.py), and does all of its work or none of it. Whose something is, a person decides.
"""

import argparse
import asyncio
import json
import os
import sys
from collections import Counter
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .db import Conn, connect
from .logs import broke
from .shapes import Project, Run, RunEvent
from .suppression import IS_MEMBER, check_open, person_of
from .workflow import get_report

# As the table of claims asks: something that is written, not only blanks.
_WRITTEN = r"[^\W_]"


class Refused(Exception):
    """Nothing was changed. Says why, without naming anyone."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class NewMember(_Strict):
    """Both as `members` names them, from when people signed in or made up."""

    issuer: str = Field(pattern=r"^https://[a-z0-9-]+(\.[a-z0-9-]+)*(:[0-9]{1,5})?$")
    subject: str = Field(pattern=r"^user_[A-Za-z0-9_]+$")


class Claim(_Strict):
    owner_id: UUID
    proof: str = Field(pattern=_WRITTEN)
    approved_by: str = Field(pattern=_WRITTEN)


async def add(url: str, who: NewMember) -> dict[str, object]:
    async with connect(url) as conn:
        await check_open(conn)
        person = person_of(who.issuer, who.subject)
        if (await conn.execute("select from deletions where person = %s", [person])).rowcount:
            raise Refused("This person was deleted")
        added = await conn.execute(
            "insert into members (issuer, subject) values (%s, %s) "
            "on conflict (issuer, subject) do nothing returning id",
            [who.issuer, who.subject],
        )
        new = (row := await added.fetchone()) is not None
        if row is None:
            found = await conn.execute(
                "select id from members where issuer = %s and subject = %s",
                [who.issuer, who.subject],
            )
            row = await found.fetchone()
        assert row
    return {"owner_id": str(row[0]), "new": new}


async def claim_old(url: str, claim: Claim, *, apply: bool) -> dict[str, object]:
    """Projects and runs that have no owner become this member's, but for those that cannot be, and
    a run that is `running`. Without `apply` it is all tried and then undone."""
    async with connect(url) as conn:
        await conn.set_autocommit(True)
        await check_open(conn)
        async with conn.transaction(force_rollback=not apply):
            # Locked, so that nobody deletes them until this is saved.
            found = await conn.execute(
                f"select from members m where m.id = %s and {IS_MEMBER} for no key update",
                [claim.owner_id],
            )
            if not found.rowcount:
                raise Refused("There is no member with this owner id")
            said = await _claim(conn, claim)
    return {"did": "claimed" if apply else "nothing, this was a dry run"} | said


async def _claim(conn: Conn, claim: Claim) -> dict[str, object]:
    owner = {"owner": claim.owner_id}
    # Read first: these are all the reports that nobody can see now.
    rows = await conn.execute(
        "select p.id, p.run_id from reports p left join runs r on r.id = p.run_id "
        "where r.owner_id is null"
    )
    reports = await rows.fetchall()

    someone_else = (
        "when exists (select from legacy_claims c where c.item = '{table}' and c.id = old.id "
        "and c.owner_id <> %(owner)s) then 'claimed_for_someone_else' "
    )
    rows = await conn.execute(
        (
            "select old.id, case "
            + someone_else.format(table="projects")
            + "when old.project ->> 'id' is distinct from old.id then 'project_names_another' end "
            "from projects old where old.owner_id is null"
        ).encode(),
        owner,
    )
    projects: dict[str, str | None] = dict(await rows.fetchall())
    for id, why in projects.items():
        if not why:
            await _give(conn, claim, "projects", id, "")

    # After the projects, as a run needs its project to be theirs.
    rows = await conn.execute(
        (
            "select old.id, case when old.status = 'running' then 'run_still_running' "
            + someone_else.format(table="runs")
            + "when not exists (select from projects p where p.owner_id = %(owner)s "
            "and p.id = old.request #>> '{project,id}') then 'project_and_request_differ' end "
            "from runs old where old.owner_id is null"
        ).encode(),
        owner,
    )
    runs: dict[str, str | None] = dict(await rows.fetchall())
    for id, why in runs.items():
        if not why:
            await _give(conn, claim, "runs", id, ", project_id = request #>> '{project,id}'")

    seen, hidden, broken = 0, Counter[str](), set[str]()
    for report_id, run_id in reports:
        if run_id not in runs:
            hidden["report_disputed"] += 1
        elif why := runs[run_id]:
            hidden[why] += 1
        else:
            try:
                if await get_report(conn, report_id, claim.owner_id):
                    seen += 1
                else:
                    hidden["report_disputed"] += 1
            except ValidationError:
                hidden["report_unreadable"] += 1
                broken.add(run_id)
    # Theirs now, but not all of it may be visible. After the reports, as one can be read when its
    # run cannot.
    await _mark_unreadable(conn, projects, runs, broken)
    return {
        "visible": {
            "projects": sum(not why for why in projects.values()),
            "runs": sum(not why for why in runs.values()),
            "reports": seen,
        },
        "hidden": {
            "projects": Counter(why for why in projects.values() if why),
            "runs": Counter(why for why in runs.values() if why),
            "reports": hidden,
        },
    }


async def _mark_unreadable(
    conn: Conn, projects: dict[str, str | None], runs: dict[str, str | None], broken: set[str]
) -> None:
    """Says why for each that was given but that the API cannot read back: a project as app.py
    reads one, a run as `get_run` does. One query for each, as a database may be far away."""
    rows = await conn.execute(
        "select id, project from projects where id = any(%s)",
        [[id for id, why in projects.items() if not why]],
    )
    for id, project in await rows.fetchall():
        try:
            Project.model_validate(project)
        except ValidationError:
            projects[id] = "project_unreadable"

    rows = await conn.execute(
        "select r.id, r.status, r.error, l.limit_usd, "
        "(select coalesce(json_agg(event order by seq), '[]') from run_events "
        "where run_id = r.id), "
        "(select coalesce(sum(coalesce(actual_usd, estimate_usd)), 0) from ai_calls "
        "where scope = r.id) "
        "from runs r left join spend_limits l on l.scope = r.id where r.id = any(%s)",
        [[id for id, why in runs.items() if not why]],
    )
    for id, status, error, limit_usd, events, cost_usd in await rows.fetchall():
        if limit_usd is None:
            runs[id] = "run_has_no_spend_limit"
            continue
        try:
            Run(
                id=id,
                status=status,
                events=[RunEvent.model_validate(event) for event in events],
                cost_usd=cost_usd,
                limit_usd=limit_usd,
                report=None,
                error=error,
            )
        except ValidationError:
            runs[id] = "run_unreadable"
        else:
            if status == "done" and id in broken:  # `get_run` reads its report too
                runs[id] = "run_unreadable"


async def _give(conn: Conn, claim: Claim, table: str, id: str, and_set: str) -> None:
    """The proof first, without which the trigger of 0005 refuses the owner."""
    await conn.execute(
        "insert into legacy_claims (item, id, owner_id, proof, approved_by) "
        "values (%s, %s, %s, %s, %s) on conflict (item, id) do nothing",
        [table, id, claim.owner_id, claim.proof, claim.approved_by],
    )
    given = await conn.execute(
        f"update {table} set owner_id = %s{and_set} where id = %s and owner_id is null".encode(),
        [claim.owner_id, id],
    )
    if given.rowcount != 1:  # someone else was faster
        raise Refused("This changed while it was being claimed. Do the dry run again")


def add_commands(parser: argparse.ArgumentParser) -> None:
    """Adds add, claim-old. `args.run(args)` returns the exit code."""
    commands = parser.add_subparsers(dest="members_command", required=True)
    one = commands.add_parser(
        "add", help='add a member. Reads {"issuer", "subject"} from its input'
    )
    one.set_defaults(run=run)
    old = commands.add_parser(
        "claim-old",
        help="give a member what has no owner. Reads {owner_id, proof, approved_by} from its input",
    )
    old.add_argument("--apply", action="store_true", help="save it. Without this it only counts")
    old.set_defaults(run=run)


def run(args: argparse.Namespace) -> int:
    """One line of JSON. 0 done, 1 refused with nothing changed, 3 it broke: repeat it."""
    try:
        url = os.environ.get("DATABASE_URL")
        if not url:
            raise Refused("DATABASE_URL is not set")
        given = sys.stdin.read()
        if args.members_command == "add":
            said = asyncio.run(add(url, NewMember.model_validate_json(given)))
        else:
            claim = Claim.model_validate_json(given)
            said = asyncio.run(claim_old(url, claim, apply=args.apply))
        code = 0
    except ValidationError:  # its text quotes the input
        code, said = 1, {"refused": "The input is not as this command reads it"}
    except Refused as no:
        code, said = 1, {"refused": str(no)}
    except HTTPException:  # from check_open, which has logged why
        code, said = 1, {"refused": "This database is shut. See `stack-finder deletion`"}
    except (Exception, KeyboardInterrupt, asyncio.CancelledError) as error:
        code, said = 3, {"not_finished": broke(error), "next": "Repeat the same command"}
    print(json.dumps(said))
    return code
