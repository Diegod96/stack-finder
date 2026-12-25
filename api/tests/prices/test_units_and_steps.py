"""Prices per GiB or sold in steps, and plans that are free up to an amount."""

import argparse
import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from fractions import Fraction
from typing import Literal

import pytest

from stack_finder.db import Conn
from stack_finder.prices import add_commands, job, store, vendors
from stack_finder.prices.vendors import Slot, facts, listings
from stack_finder.rules import decide
from stack_finder.rules.bill import Cost, Usage, cost
from stack_finder.rules.words import METRIC_NAMES
from stack_finder.shapes import (
    Category,
    DecisionInputs,
    Evidence,
    Feature,
    FeatureTest,
    Money,
    MoneyFact,
    Need,
    NumberFact,
    Plan,
    Size,
)
from stack_finder.sizes import sizes_for

from .conftest import DOCS, PRICES, VENDORS, Web

GIB = Decimal("1.073741824")

LIST = f"""
rates = {{}}
[[product]]
id = "acme-db"
name = "Acme DB"
vendor = "Acme"
category = "database"
url = "https://acme.example.com"
checked = 2026-12-01T00:00:00Z
sources.pricing = {{ url = "{PRICES}", covers = "prices" }}

[[product.plans]]
id = "small"
name = "Small"
free_up_to = {{ value = 5, from = "pricing", quote = "$5 of usage a month is free" }}
limits = [
  {{ metric = "memory_gb", value = 1, from = "pricing", quote = "1 GiB of memory" }},
  {{ metric = "storage_gb", value = 10, unit = "GiB", from = "pricing", quote = "10 GiB of disk" }},
]
[[product.plans.prices]]
id = "transfer"
label = "Transfer, per GiB"
kind = "usage"
metric = "transfer_gb"
value = 0.02
unit = "GiB"
from = "pricing"
quote = "$0.02 per GiB of transfer"
[[product.plans.prices]]
id = "storage"
label = "Storage, per GiB"
kind = "usage"
metric = "storage_gb"
value = 0.20
unit = "GiB"
from = "pricing"
quote = "$0.20 per GiB of storage"
smallest_step = 1
sold_in = {{ value = 10, unit = "GiB", from = "pricing", quote = "1 GB or steps of 10 GiB" }}
"""

STEPS = "1 GB or steps of 10 GiB"

PAGE = """# Small
$5 of usage a month is free
1 GiB of memory
10 GiB of disk
$0.02 per GiB of transfer
$0.20 per GiB of storage
1 GB or steps of 10 GiB
"""


@pytest.fixture
def acme(web: Web, monkeypatch: pytest.MonkeyPatch) -> Web:
    listed = vendors.parse(LIST)
    for module in (job, store):
        monkeypatch.setattr(module, "listings", lambda: listed)
    web.pages[PRICES] = PAGE
    return web


async def small(db: Conn) -> Plan:
    return (await store.published(db, "acme-db"))["acme-db/small"].plan


def amounts(plan: Plan) -> dict[Slot, object]:
    return {slot: vendors.shown(fact) for slot, fact in facts(plan)}


def test_the_list_keeps_the_vendors_numbers_and_turns_gib_into_gb() -> None:
    plan = vendors.parse(LIST)["acme-db"].product.plans[0]
    transfer, storage = plan.prices
    assert [x.value.value for x in plan.limits] == [1, 10 * GIB]  # memory is the same in both
    assert transfer.price and transfer.price.value
    assert transfer.price.value.amount == Decimal("0.02")
    assert transfer.units == Decimal("0.931322574615478515625")  # GiB in one GB
    assert storage.sold_in and storage.sold_in.value == 10 * GIB
    assert (storage.units, storage.smallest_step) == (10, 1)
    assert plan.free_up_to and plan.free_up_to.value and plan.free_up_to.value.amount == 5


async def test_old_published_facts_move_over_and_stay_quiet(db: Conn, acme: Web) -> None:
    new = vendors.parse(LIST)["acme-db"].product.plans[0]
    old = new.model_copy(deep=True)
    old.free_up_to = None
    old.limits[1].value.value = Decimal(10)
    for price in old.prices:
        price.units, price.sold_in, price.smallest_step = Decimal(1), None, None
    await store.publish(db, old, replacing=None)
    await db.execute("update plan_versions set created_at = '2026-11-30T00:00:00Z'")

    for _ in range(3):
        assert await job.run(db) == []
        assert amounts(await small(db)) == amounts(new)
        assert [(p.units, p.smallest_step) for p in (await small(db)).prices] == [
            (p.units, p.smallest_step)
            for p in new.prices  # to the last digit
        ]
        acme.tomorrow()
    assert acme.asked == []
    assert await store.held(db) == {}


async def test_a_new_price_per_gib_needs_no_ai_and_keeps_its_unit(db: Conn, acme: Web) -> None:
    await job.run(db)
    units = (await small(db)).prices[0].units
    acme.edit("$0.02 per GiB", "$0.022 per GiB")
    acme.tomorrow()
    assert await job.run(db) == ["acme-db/small: published, transfer 0.02 USD -> 0.022 USD"]
    assert (await small(db)).prices[0].units == units
    assert acme.asked == []


@pytest.mark.parametrize(
    ("quote", "step", "units"),
    [
        ("steps of 20 GiB", 20 * GIB, 20),
        ("steps of 10 GiB", 10 * GIB, 10),
        ("steps of 1 GB", Decimal(1), 1 / GIB),  # as small as the first step was
    ],
)
async def test_new_steps_wait_for_a_person(
    db: Conn, acme: Web, quote: str, step: Decimal, units: Decimal
) -> None:
    await job.run(db)
    acme.edit(STEPS, quote)
    proof = Evidence(quote=quote, url=PRICES, section="Small", checked_at=datetime.now(UTC))
    acme.answers["Small number"] = NumberFact(status="verified", value=step, evidence=[proof])
    acme.tomorrow()
    (said,) = await job.run(db)
    assert said == "acme-db/small: held, the steps storage is sold in changed"
    assert [a.question for a in acme.asked] == ["What increments of storage in GB can you buy?"]

    assert await store.approve(db, "acme-db/small")
    storage = (await small(db)).prices[1]
    assert storage.sold_in and storage.sold_in.value == step
    assert storage.units == pytest.approx(units, abs=Decimal("1e-20"))
    assert storage.smallest_step is None  # the old quote gave the 1 GB


async def test_a_new_free_amount_waits_for_a_person(
    db: Conn,
    db_url: str,
    acme: Web,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The old quote also said that past it everything is charged. The new one may not."""
    await job.run(db)
    acme.edit("$5 of usage a month is free", "$6 of usage a month is free")
    acme.tomorrow()
    (said,) = await job.run(db)
    assert said == "acme-db/small: held, the quote for how much is free changed"

    monkeypatch.setenv("DATABASE_URL", db_url)
    # The command runs in a thread here, and only the main one may handle signals.
    monkeypatch.setattr(asyncio.SelectorEventLoop, "add_signal_handler", lambda *_: None)
    parser = argparse.ArgumentParser()
    add_commands(parser)
    args = parser.parse_args(["held"])
    assert await asyncio.to_thread(args.run, args) == 0
    shown = capsys.readouterr().out
    assert "how much is free: 6 USD" in shown
    assert "the steps storage is sold in: 10.73741824" in shown
    assert "1 GB or steps of 10 GiB" in shown


@pytest.mark.parametrize(
    ("quote", "step", "units", "smallest"),
    [
        (STEPS, 10 * GIB, 10, 1),
        ("20 GiB steps", 20 * GIB, 20, None),
        ("1 GB steps", Decimal(1), 1 / GIB, None),  # costs as much as with no known step
    ],
)
async def test_steps_that_left_the_page_can_come_back(
    db: Conn, acme: Web, quote: str, step: Decimal, units: Decimal, smallest: int | None
) -> None:
    await job.run(db)
    acme.edit(STEPS, "")
    acme.tomorrow()
    (said,) = await job.run(db)
    assert "the quote for the steps storage is sold in is gone" in said
    storage = (await small(db)).prices[1]
    assert storage.sold_in and storage.sold_in.value == 10 * GIB  # still the published one
    assert await store.approve(db, "acme-db/small")

    acme.pages[PRICES] += quote
    proof = Evidence(quote=quote, url=PRICES, section="Small", checked_at=datetime.now(UTC))
    acme.answers["Small number"] = NumberFact(status="verified", value=step, evidence=[proof])
    acme.tomorrow()
    (said,) = await job.run(db)
    assert said.startswith("acme-db/small: held, ")
    assert "the steps storage is sold in changed" in said
    assert await store.approve(db, "acme-db/small")
    storage = (await small(db)).prices[1]
    assert storage.sold_in and storage.sold_in.value == step
    assert storage.units == pytest.approx(units, abs=Decimal("1e-20"))
    assert storage.smallest_step == smallest


async def test_new_words_about_what_is_free_stay_held_while_their_page_is_down(
    db: Conn, acme: Web, monkeypatch: pytest.MonkeyPatch
) -> None:
    listed = vendors.parse(
        LIST.replace(
            "sources.pricing",
            f'sources.free = {{ url = "{DOCS}", covers = "docs" }}\nsources.pricing',
        ).replace('value = 5, from = "pricing"', 'value = 5, from = "free"')
    )
    for module in (job, store):
        monkeypatch.setattr(module, "listings", lambda: listed)
    acme.pages[DOCS] = "# Small\n$5 of usage a month is free"
    await job.run(db)
    acme.pages[DOCS] = "# Small\n$5 of usage is free in your first month"
    proof = Evidence(
        quote="$5 of usage is free", url=DOCS, section="Small", checked_at=datetime.now(UTC)
    )
    five = Money(amount=Decimal(5), currency="USD", usd=Decimal(5))
    acme.answers["None money"] = MoneyFact(status="verified", value=five, evidence=[proof])
    acme.tomorrow()
    (said,) = await job.run(db)
    assert said == "acme-db/small: held, the quote for how much is free changed"

    acme.failing[DOCS] = "timed_out"
    acme.edit("$0.02 per GiB", "$0.021 per GiB")
    acme.tomorrow()
    await job.run(db)
    assert set(await store.held(db)) == {"acme-db/small"}


def test_a_plan_that_charges_from_the_first_gib_has_a_bill() -> None:
    """CockroachDB, whose price also drops with use."""
    plans = listings()["cockroachdb"].product.plans

    def bill(plan: Plan, gib: int) -> Cost:
        usage: Usage = dict.fromkeys(METRIC_NAMES, Fraction(0))
        usage["transfer_gb"] = gib * Fraction(GIB)
        return cost(plan, usage, "database", 1)

    for plan in plans:
        nothing = bill(plan, 0).total
        assert nothing is not None
        # The price drops past 10, 50 and 150 TiB, and 1 TiB is 1,024 GiB.
        for gib, usd in (
            (1, "0.09216"),
            (10_240, "943.7184"),
            (10_241, "943.80544"),
            (51_200, "4508.8768"),  # and 40,960 x 0.08704
            (51_201, "4508.94848"),
            (153_600, "11848.9088"),  # and 102,400 x 0.07168
            (153_601, "11848.96"),
        ):
            assert bill(plan, gib).total == nothing + Fraction(usd)


@pytest.mark.parametrize(
    ("product", "category", "used", "europe", "elsewhere"),
    [
        # 10 GB past what is included: $0.138 in Dublin, and $0.125 in the US.
        ("planetscale-postgres", "database", {"storage_gb": 20}, "6.38", "6.25"),
        # 3.69 x 1.154 + 45 x 0.02 is past the $5 that is free, and 3.69 + 45 x 0.02 is not.
        ("fly-io", "app_hosting", {"memory_gb": 0.5, "transfer_gb": 45}, "5.15826", "0"),
    ],
)
def test_a_project_in_europe_gets_the_price_there(
    product: str, category: Category, used: dict[str, float], europe: str, elsewhere: str
) -> None:
    listing = listings()[product]
    size = sizes_for(category)[0].model_dump()
    for metric, value in used.items():
        size["usage"][metric] = {"low": value, "value": value, "high": value}
    levels: tuple[tuple[Literal["must", "nice"], str], ...] = (
        ("must", europe),
        ("nice", elsewhere),
    )
    for level, usd in levels:
        need = Need(
            id="eu",
            label="Hosted in Europe",
            categories=[category],
            test=FeatureTest(feature="eu_region"),
            level=level,
            source="person",
            why="You said so.",
        )
        inputs = DecisionInputs(category=category, needs=[need], size=Size.model_validate(size))
        found = decide([listing.product], inputs, [], listing.checked)
        assert found.results[0].bill.usd == Decimal(usd)
        assert found.results[0].plan_id.endswith("-eu") == (level == "must")


@pytest.mark.parametrize("feature", ["background_workers", "eu_region"])
def test_fly_ios_free_amount_does_not_tie_with_its_paid_machine(feature: Feature) -> None:
    """Past $5 a month the two were one plan at one price, so the pick was a tie."""
    fly = listings()["fly-io"]
    plans = {p.id: p for p in fly.product.plans}
    pairs = [(p, plans[p.becomes]) for p in fly.product.plans if p.becomes]
    assert len(pairs) == 4
    for free, paid in pairs:
        assert free.free_up_to and not paid.free_up_to
        same = [[(x.kind, x.price and x.price.value) for x in p.prices] for p in (free, paid)]
        assert same[0] == same[1]
    need = Need(
        id="must",
        label="Must",
        categories=["app_hosting"],
        test=FeatureTest(feature=feature),
        level="must",
        source="person",
        why="You said so.",
    )
    for size in sizes_for("app_hosting"):
        inputs = DecisionInputs(category="app_hosting", needs=[need], size=size)
        found = decide([fly.product], inputs, [], fly.checked)
        assert found.pick and not found.tied
        picked = next(r for r in found.results if r.plan_id == found.pick)
        assert (picked.bill.usd == 0) == bool(plans[picked.plan_id].becomes)


def test_hetzner_charges_one_euro_for_each_1000_gb_in_blocks_of_100_mb() -> None:
    for plan in listings()["hetzner-cloud"].product.plans:
        transfer = next(p.price and p.price.value for p in plan.prices if p.id == "transfer")
        assert transfer and transfer.usd and (transfer.amount, transfer.currency) == (1, "EUR")
        usage: Usage = dict.fromkeys(METRIC_NAMES, Fraction(0))
        usage["transfer_gb"] = Fraction(20000)
        base = cost(plan, usage, "server", 1).total
        usage["transfer_gb"] = Fraction("22500.01")
        more = cost(plan, usage, "server", 1).total
        assert base is not None and more is not None
        assert more - base == Fraction("2.5001") * Fraction(transfer.usd)


async def test_a_yes_that_became_a_no_in_the_list_is_not_held(
    db: Conn, web: Web, monkeypatch: pytest.MonkeyPatch
) -> None:
    listed = vendors.parse(VENDORS.replace("value = true", "value = false"))
    for module in (job, store):
        monkeypatch.setattr(module, "listings", lambda: listed)
    for plan in vendors.parse(VENDORS)["acme-db"].product.plans:
        assert plan.features["session_locks"].value is True
        await store.publish(db, plan, replacing=None)
    await db.execute("update plan_versions set created_at = '2026-11-30T00:00:00Z'")
    for _ in range(3):
        said = await job.run(db)
        assert not any("held" in x or "session_locks" in x for x in said)
        now = await store.published(db, "acme-db")
        assert [v.plan.features["session_locks"].value for v in now.values()] == [False, False]
        web.tomorrow()
    assert web.asked == []
    assert await store.held(db) == {}


async def test_the_whole_list_replaces_what_was_published_before(db: Conn) -> None:
    """Nothing is held or lost when the file is newer, whatever facts a plan had."""
    for listing in listings().values():
        for plan in listing.product.plans:
            old = plan.model_copy(deep=True)
            old.free_up_to, old.features = None, {}
            for price in old.prices:
                price.units, price.sold_in, price.smallest_step = Decimal(1), None, None
            old.limits = old.limits[:1]
            await store.publish(db, old, replacing=None)
    await db.execute("update plan_versions set created_at = '2026-12-01T00:00:00Z'")
    for listing in listings().values():
        await store.adopt_file(db, listing)
        now = await store.published(db, listing.product.id)
        for plan in listing.product.plans:
            assert amounts(now[plan.id].plan) == amounts(plan)
    assert await store.held(db) == {}
