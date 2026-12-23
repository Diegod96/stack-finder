"""The plan_versions table: what is published, what waits for a person, and the history."""

from datetime import datetime
from typing import NamedTuple

from psycopg.types.json import Jsonb

from ..db import Conn
from ..shapes import Category, Plan, Product
from .vendors import Listing, listings


class Version(NamedTuple):
    id: int
    plan: Plan
    set_by_person: bool


class Held(NamedTuple):
    id: int
    plan: Plan
    because: str
    since: datetime


async def published(conn: Conn, product_id: str | None = None) -> dict[str, Version]:
    rows = await conn.execute(
        "select plan_id, id, plan, set_by_person from plan_versions where state = 'published' "
        "and product_id = coalesce(%s, product_id)",
        [product_id],
    )
    return {
        plan_id: Version(id, Plan.model_validate(plan), by_person)
        for plan_id, id, plan, by_person in await rows.fetchall()
    }


async def held(conn: Conn) -> dict[str, Held]:
    rows = await conn.execute(
        "select plan_id, id, plan, held_because, created_at from plan_versions "
        "where state = 'held' order by created_at, plan_id"
    )
    return {
        plan_id: Held(id, Plan.model_validate(plan), because, since)
        for plan_id, id, plan, because, since in await rows.fetchall()
    }


async def list_products(conn: Conn, category: Category | None = None) -> list[Product]:
    """The hand-kept tools with their published plans and facts."""
    saved = await published(conn)
    return [
        x.product.model_copy(
            update={
                "plans": [
                    saved[plan.id].plan if not _file_is_newer(x, saved.get(plan.id)) else plan
                    for plan in x.product.plans
                ]
            }
        )
        for x in listings().values()
        if category in (None, x.product.category)
    ]


def _file_is_newer(listing: Listing, saved: Version | None) -> bool:
    """A person edited the file after the job last read this plan."""
    at = saved.plan.prices_checked_at if saved else None
    return at is None or listing.checked > at


async def adopt_file(conn: Conn, listing: Listing) -> None:
    """Save the file's plans as published versions, where they are new or were edited."""
    saved = await published(conn, listing.product.id)
    for plan in listing.product.plans:
        if _file_is_newer(listing, saved.get(plan.id)):
            await publish(conn, plan, replacing=saved.get(plan.id))
    await conn.commit()


async def publish(
    conn: Conn, plan: Plan, *, replacing: Version | None, by_person: bool = False
) -> bool:
    """False, and nothing is saved, when someone else changed the plan since it was read."""
    async with conn.transaction():
        if replacing and not await _lock(conn, replacing):
            return False
        await conn.execute(
            "update plan_versions set state = 'replaced', decided_at = now() "
            "where plan_id = %s and state in ('published', 'held')",
            [plan.id],
        )
        await _insert(conn, plan, "published", by_person=by_person)
    return True


async def hold(conn: Conn, plan: Plan, because: str, *, instead_of: Version) -> bool:
    async with conn.transaction():
        if not await _lock(conn, instead_of):
            return False
        await _insert(conn, plan, "held", because=because)
    return True


async def save_dates(conn: Conn, version: Version, plan: Plan) -> bool:
    """The same facts, read again. No new version."""
    async with conn.transaction():
        if not await _lock(conn, version):
            return False
        await conn.execute(
            "update plan_versions set plan = %s where id = %s",
            [Jsonb(plan.model_dump(mode="json")), version.id],
        )
    return True


async def approve(conn: Conn, plan_id: str) -> bool:
    waiting = (await held(conn)).get(plan_id)
    if waiting is None:
        return False
    async with conn.transaction():
        await conn.execute(
            "update plan_versions set state = 'replaced', decided_at = now() "
            "where plan_id = %s and state = 'published'",
            [plan_id],
        )
        await conn.execute(
            "update plan_versions set state = 'published', decided_at = now() where id = %s",
            [waiting.id],
        )
    return True


async def reject(conn: Conn, plan_id: str) -> bool:
    done = await conn.execute(
        "update plan_versions set state = 'rejected', decided_at = now() "
        "where plan_id = %s and state = 'held'",
        [plan_id],
    )
    return done.rowcount == 1


async def _lock(conn: Conn, version: Version) -> bool:
    row = await conn.execute(
        "select 1 from plan_versions where id = %s and state = 'published' for update",
        [version.id],
    )
    return await row.fetchone() is not None


async def _insert(
    conn: Conn, plan: Plan, state: str, *, because: str | None = None, by_person: bool = False
) -> None:
    await conn.execute(
        "insert into plan_versions (plan_id, product_id, plan, state, held_because, set_by_person) "
        "values (%s, %s, %s, %s, %s, %s)",
        [
            plan.id,
            plan.id.split("/")[0],
            Jsonb(plan.model_dump(mode="json")),
            state,
            because,
            by_person,
        ],
    )
