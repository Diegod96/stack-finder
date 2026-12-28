"""What the job does, and says, when the database refuses to save something."""

import pytest

from stack_finder.db import Conn
from stack_finder.prices import job, store, vendors
from stack_finder.prices.job import run

from .conftest import PRICES, VENDORS, Web

OTHER = VENDORS[VENDORS.index("[[product]]") :].replace("acme-db", "other-db")
REFUSED = "the database refused it, RaiseException"


@pytest.fixture
def two(web: Web, monkeypatch: pytest.MonkeyPatch) -> Web:
    """The same vendor sells a second tool, which comes after the first in the list."""
    both = vendors.parse(VENDORS + OTHER)
    for module in (job, store):
        monkeypatch.setattr(module, "listings", lambda: both)
    return web


async def refuse(db: Conn, table: str, when: str, timing: str = "") -> None:
    """Postgres refuses these rows, at once or only when the transaction is committed."""
    await db.execute(
        "create or replace function refuse() returns trigger language plpgsql "
        "as $$ begin raise exception 'canary'; end $$"
    )
    kind = "constraint trigger refuse after" if timing else "trigger refuse before"
    await db.execute(
        f"create {kind} insert or update on {table} {timing} "
        f"for each row when ({when}) execute function refuse()".encode()
    )
    await db.commit()


async def amounts(db: Conn) -> dict[str, int]:
    await db.rollback()
    saved = await store.published(db)
    prices = {id: v.plan.prices[0].price for id, v in saved.items() if id.endswith("/small")}
    return {id: int(p.value.amount) for id, p in prices.items() if p and p.value}


async def test_a_tool_whose_list_cannot_be_saved_does_not_stop_the_others(
    db: Conn, two: Web
) -> None:
    await refuse(db, "plan_versions", "new.plan_id = 'acme-db/big'")
    two.edit("$20", "$21")
    said = await run(db)
    assert len(said) == 2
    assert said[0] == f"acme-db: could not be checked: {REFUSED}"
    assert said[1] == "other-db/small: published, base 20 USD -> 21 USD"
    assert await amounts(db) == {"other-db/small": 21}


@pytest.mark.parametrize(
    ("table", "when", "timing"),
    [
        ("plan_versions", "new.plan_id = 'acme-db/big' and new.state = 'published'", ""),
        ("source_checks", "new.product_id = 'acme-db'", ""),
        ("source_checks", "new.product_id = 'acme-db'", "deferrable initially deferred"),
    ],
    ids=["plan", "vendor check", "commit"],
)
async def test_what_was_rolled_back_is_not_called_published(
    db: Conn, two: Web, table: str, when: str, timing: str
) -> None:
    await run(db)
    await refuse(db, table, when, timing)
    two.tomorrow()
    two.edit("$20", "$21")
    said = await run(db)
    assert len(said) == 2
    assert said[0] == f"acme-db: could not be checked: {REFUSED}"
    assert said[1] == "other-db/small: published, base 20 USD -> 21 USD"
    assert await amounts(db) == {"acme-db/small": 20, "other-db/small": 21}  # the last good price

    await db.execute(f"drop trigger refuse on {table}".encode())
    two.tomorrow()
    assert await run(db) == ["acme-db/small: published, base 20 USD -> 21 USD"]


async def test_a_lost_connection_is_reported_with_what_was_saved_before(db: Conn, two: Web) -> None:
    await run(db)
    await db.execute(
        "create function hang_up() returns trigger language plpgsql as $$ begin "
        "perform pg_terminate_backend(pg_backend_pid()); perform pg_sleep(5); return new; end $$"
    )
    await db.execute(
        "create trigger hang_up before insert on plan_versions for each row "
        "when (new.plan_id = 'other-db/small') execute function hang_up()"
    )
    await db.commit()
    two.edit("$20", "$21")
    said = await run(db)
    assert said[0] == "acme-db/small: published, base 20 USD -> 21 USD"
    assert len(said) == 2
    assert said[1].startswith("other-db: could not be checked: the database connection was lost, ")


@pytest.mark.parametrize("now", ["$24", "$40", "$20"], ids=["publish", "hold", "drop hold"])
async def test_a_plan_that_a_person_changes_meanwhile_is_not_called_saved(
    db: Conn, web: Web, monkeypatch: pytest.MonkeyPatch, now: str
) -> None:
    await run(db)
    if now == "$20":  # a higher price waits for a person, and is then gone from the page
        web.edit("$20", "$40")
        await run(db)
        web.edit("$40", "$20")
    else:
        web.edit("$20", now)
    real = job._read_since  # pyright: ignore[reportPrivateUsage]

    async def after_a_person(conn: Conn, id: str, good: dict[str, object]) -> bool:
        """The job knows the plans of a moment ago when a person sets this one by hand."""
        version = (await store.published(conn))["acme-db/small"]
        await store.publish(conn, version.plan, replacing=version, by_person=True)
        return await real(conn, id, good)  # pyright: ignore[reportArgumentType]

    with monkeypatch.context() as patch:
        patch.setattr(job, "_read_since", after_a_person)
        web.tomorrow()
        assert await run(db) == ["acme-db/small: not saved, it was changed at the same time"]
    assert await amounts(db) == {"acme-db/small": 20}
    web.tomorrow()
    said = await run(db)  # it looks again, though the page is as it was
    assert PRICES in web.read
    assert [line.split(",")[0] for line in said] == (
        [] if now == "$20" else ["acme-db/small: held"]
    )
