"""The plan_versions table: what is published, what waits for a person, and the history."""

import json
from datetime import datetime
from functools import partial
from typing import Any, NamedTuple

from psycopg.types.json import Jsonb

from ..db import Conn
from ..shapes import AnyFact, Category, Plan, Product
from .vendors import PRICE_PARTS, Listing, facts, listings, with_facts


class Version(NamedTuple):
    id: int
    plan: Plan
    set_by_person: bool
    since: datetime
    listed: Plan
    """What the list said when this was published."""


class Held(NamedTuple):
    plan: Plan
    because: str
    since: datetime


async def published(conn: Conn, product_id: str | None = None) -> dict[str, Version]:
    rows = await conn.execute(
        "select plan_id, id, plan, set_by_person, coalesce(decided_at, created_at), "
        "coalesce(listed, plan) "
        "from plan_versions where state = 'published' "
        "and product_id = coalesce(%s, product_id)",
        [product_id],
    )
    return {
        plan_id: Version(
            id, Plan.model_validate(plan), by_person, since, Plan.model_validate(listed)
        )
        for plan_id, id, plan, by_person, since, listed in await rows.fetchall()
    }


async def held(conn: Conn) -> dict[str, Held]:
    rows = await conn.execute(
        "select plan_id, plan, held_because, created_at from plan_versions "
        "where state = 'held' order by created_at, plan_id"
    )
    return {
        plan_id: Held(Plan.model_validate(plan), because, since)
        for plan_id, plan, because, since in await rows.fetchall()
    }


async def list_products(conn: Conn, category: Category | None = None) -> list[Product]:
    """The hand-kept tools with their published plans and facts."""
    saved = await published(conn)
    return [
        x.product.model_copy(
            update={
                "plans": [current_plan(x, plan, saved.get(plan.id)) for plan in x.product.plans]
            }
        )
        for x in listings().values()
        if category in (None, x.product.category)
    ]


def current_plan(listing: Listing, plan: Plan, saved: Version | None) -> Plan:
    """Preview the plan adopt_file would publish without writing anything."""
    if saved is None:
        return plan
    return _from_file(listing, plan, saved) or saved.plan


def _from_file(listing: Listing, plan: Plan, saved: Version | None) -> Plan | None:
    """The file's plan, when it is new, was edited, or was read again after the saved one."""
    if saved is None:
        return plan
    read_again = listing.checked > saved.since
    if not read_again and _said(plan) == _said(saved.listed):
        return None
    # What a person set stays. So does what the job read, where the file still says the same.
    before, now = dict(facts(saved.listed)), dict(facts(plan))
    kept = {
        slot: fact
        for slot, fact in facts(saved.plan)
        if slot in now
        and (
            (saved.set_by_person and slot.part == "price")
            or (not read_again and slot in before and _said(before[slot]) == _said(now[slot]))
        )
    }
    plan = with_facts(plan, kept)
    priced = {slot for slot in now if slot.part in ("price", *PRICE_PARTS)}
    old_date = saved.plan.prices_checked_at
    if old_date and priced & kept.keys():  # nobody read those again
        all_kept = priced <= kept.keys()
        plan.prices_checked_at = old_date if all_kept else min(listing.checked, old_date)
    return plan


_READ_AT = {"checked_at", "prices_checked_at", "usd", "usd_rate", "usd_rate_date"}


def _said(what: Plan | AnyFact) -> Any:
    """What the list says, without the dates and exchange rates of the day it was read."""

    def bare(x: Any) -> Any:
        if isinstance(x, dict):
            return {k: bare(v) for k, v in x.items() if k not in _READ_AT}  # pyright: ignore
        return [bare(v) for v in x] if isinstance(x, list) else x  # pyright: ignore

    return bare(what.model_dump())


async def adopt_file(conn: Conn, listing: Listing) -> None:
    """Save the file's plans as published versions, where they are new or were edited."""
    saved = await published(conn, listing.product.id)
    adopted = False
    for plan in listing.product.plans:
        old = saved.get(plan.id)
        if new := _from_file(listing, plan, old):
            by_person = old is not None and old.set_by_person
            adopted |= await publish(conn, new, replacing=old, by_person=by_person, listed=plan)
    if adopted:  # look at every page again, also for plans that were held
        await conn.execute(
            "update source_checks set content_hash = null where product_id = %s",
            [listing.product.id],
        )
    await conn.commit()


async def publish(
    conn: Conn,
    plan: Plan,
    *,
    replacing: Version | None,
    by_person: bool = False,
    listed: Plan | None = None,
) -> bool:
    """False, and nothing is saved, when someone else changed the plan since it was read.

    `listed` is what the list says, when the plan was taken from it just now."""
    async with conn.transaction():
        if replacing and not await _lock(conn, replacing):
            return False
        await conn.execute(
            "update plan_versions set state = 'replaced', decided_at = now() "
            "where plan_id = %s and state in ('published', 'held')",
            [plan.id],
        )
        listed = listed or (replacing.listed if replacing else None)
        await _insert(conn, plan, "published", by_person=by_person, listed=listed)
    return True


async def hold(conn: Conn, plan: Plan, because: str, *, instead_of: Version) -> bool:
    async with conn.transaction():
        if not await _lock(conn, instead_of):
            return False
        await _drop_hold(conn, plan.id)
        await _insert(conn, plan, "held", because=because, listed=instead_of.listed)
    return True


async def save_dates(conn: Conn, version: Version, plan: Plan, *, drop_hold: bool) -> bool:
    """The same facts, read again. No new version."""
    async with conn.transaction():
        if not await _lock(conn, version):
            return False
        await conn.execute(
            "update plan_versions set plan = %s where id = %s",
            [_exact(plan), version.id],
        )
        if drop_hold:
            await _drop_hold(conn, plan.id)
    return True


async def _drop_hold(conn: Conn, plan_id: str) -> None:
    await conn.execute(
        "update plan_versions set state = 'replaced', decided_at = now() "
        "where plan_id = %s and state = 'held'",
        [plan_id],
    )


async def approve(conn: Conn, plan_id: str) -> Plan | None:
    """The plan that is now published, or None when nothing was held."""
    async with conn.transaction():
        # The published row first, as everywhere, so that two people cannot block each other.
        rows = await conn.execute(
            "select id, plan, set_by_person from plan_versions "
            "where plan_id = %s and state = 'published' for update",
            [plan_id],
        )
        old = await rows.fetchone()
        rows = await conn.execute(
            "select id, plan from plan_versions where plan_id = %s and state = 'held' for update",
            [plan_id],
        )
        waiting = await rows.fetchone()
        if waiting is None:
            return None
        plan = Plan.model_validate(waiting[1])
        # It is not saved which price was corrected, so the plan stays protected until a person
        # has approved another value for each of its prices.
        by_person = bool(old and old[2] and _prices(plan) & _prices(Plan.model_validate(old[1])))
        if old:
            await conn.execute(
                "update plan_versions set state = 'replaced', decided_at = now() where id = %s",
                [old[0]],
            )
        await conn.execute(
            "update plan_versions set state = 'published', set_by_person = %s, "
            "decided_at = now() where id = %s",
            [by_person, waiting[0]],
        )
    return plan


def _prices(plan: Plan) -> set[object]:
    return {
        (
            p.id,
            p.price and p.price.value and (p.price.value.amount, p.price.value.currency),
            p.percent and p.percent.value,
        )
        for p in plan.prices
    }


async def reject(conn: Conn, plan_id: str) -> bool:
    done = await conn.execute(
        "update plan_versions set state = 'rejected', decided_at = now() "
        "where plan_id = %s and state = 'held'",
        [plan_id],
    )
    return done.rowcount == 1


def _exact(plan: Plan) -> Jsonb:
    """With each number as text: JSON would round the 21 digits of GiB in one GB."""
    return Jsonb(plan.model_dump(), dumps=partial(json.dumps, default=str))


async def _lock(conn: Conn, version: Version) -> bool:
    row = await conn.execute(
        "select 1 from plan_versions where id = %s and state = 'published' for update",
        [version.id],
    )
    return await row.fetchone() is not None


async def _insert(
    conn: Conn,
    plan: Plan,
    state: str,
    *,
    listed: Plan | None,
    because: str | None = None,
    by_person: bool = False,
) -> None:
    await conn.execute(
        "insert into plan_versions "
        "(plan_id, product_id, plan, state, held_because, set_by_person, listed) "
        "values (%s, %s, %s, %s, %s, %s, %s)",
        [
            plan.id,
            plan.id.split("/")[0],
            _exact(plan),
            state,
            because,
            by_person,
            listed and _exact(listed),
        ],
    )
