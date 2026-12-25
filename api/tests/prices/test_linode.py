"""akamai.com blocks our reader on Cloudflare. Its pricing page proves only that extra transfer is
per GB, which no other page says, and it may fail without changing anything."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from stack_finder.db import Conn
from stack_finder.prices import job, store, vendors
from stack_finder.prices.vendors import Slot
from stack_finder.shapes import Evidence, Money, MoneyFact, NumberFact, Plan

from .conftest import Web

BLOCKED = "https://www.akamai.com/cloud/pricing/cpu"
API = "https://api.linode.com/v4"
SAID = f"linode: blocked, kept the last facts: {BLOCKED}"
DOCS = "https://techdocs.akamai.com/cloud-computing/docs"
TRANSFER = f"{API}/network-transfer/prices"
BILLING = f"{DOCS}/understanding-how-billing-works"
DISKS = f"{DOCS}/manage-disks-on-a-compute-instance"

GIB = Decimal("1.073741824")  # GB

# Published on 24 December 2026: dollars a month, and the transfer that is included.
PUBLISHED = {
    "linode/nanode-1gb": (5, 1000),
    "linode/linode-2gb": (12, 2000),
    "linode/linode-4gb": (24, 4000),
}

# Saved on 24 December 2026, cut down to what the list uses.
PAGES = {
    f"{API}/linode/types": """{"data": [
{"id": "g6-nanode-1", "label": "Nanode 1GB", "price": {"hourly": 0.0075, "monthly": 5.0}, "region_prices": [{"id": "id-cgk", "hourly": 0.009, "monthly": 6.0}], "memory": 1024, "disk": 25600, "transfer": 1000, "vcpus": 1},
{"id": "g6-standard-1", "label": "Linode 2GB", "price": {"hourly": 0.018, "monthly": 12.0}, "region_prices": [{"id": "id-cgk", "hourly": 0.022, "monthly": 14.4}], "memory": 2048, "disk": 51200, "transfer": 2000, "vcpus": 1},
{"id": "g6-standard-2", "label": "Linode 4GB", "price": {"hourly": 0.036, "monthly": 24.0}, "region_prices": [{"id": "id-cgk", "hourly": 0.043, "monthly": 28.8}], "memory": 4096, "disk": 81920, "transfer": 4000, "vcpus": 2}]}""",  # noqa: E501
    f"{API}/regions": """{"data": [{"id": "us-east", "label": "Newark, NJ", "country": "us"},
{"id": "eu-central", "label": "Frankfurt, DE", "country": "de"}]}""",
    f"{API}/regions/us-east/availability": """[
{"region": "us-east", "plan": "g6-nanode-1", "available": true},
{"region": "us-east", "plan": "g6-standard-1", "available": true},
{"region": "us-east", "plan": "g6-standard-2", "available": true}]""",
    f"{API}/regions/eu-central/availability": """[
{"region": "eu-central", "plan": "g6-nanode-1", "available": true},
{"region": "eu-central", "plan": "g6-standard-1", "available": true},
{"region": "eu-central", "plan": "g6-standard-2", "available": true}]""",
    TRANSFER: """{"data": [
{"id": "distributed_network_transfer", "label": "Distributed Network Transfer", "price": {"hourly": 0.01, "monthly": null}, "region_prices": [], "transfer": 0},
{"id": "network_transfer", "label": "Network Transfer", "price": {"hourly": 0.005, "monthly": null}, "region_prices": [{"id": "id-cgk", "hourly": 0.015, "monthly": null}, {"id": "br-gru", "hourly": 0.007, "monthly": null}], "transfer": 0}]}""",  # noqa: E501
    BILLING: "Certain compute services (Object Storage, Block Storage, and compute network "
    "transfer) use the base-2 (binary) conversion, where 1 GB is 230 bytes. While often referred "
    "to colloquially as gigabytes, these are technically **gibibytes (GiB)**, as defined by the "
    "International Electrotechnical Commission (IEC).",
    DISKS: "The local storage capacity of a Linode can only be increased by upgrading to a larger "
    "plan.",
    f"{DOCS}/network-transfer-usage-and-costs": "Any transfer usage that exceeds your monthly "
    "allotment is billed based on the service region",
    "https://techdocs.akamai.com/linode-api/reference/get-linode-transfer.md": "The amount of "
    "network transfer this Linode has used, in GB, past your monthly quota.\n\nThe amount of "
    "network transfer this Linode adds to your transfer pool, in GB, for the current month's "
    "billing cycle.",
    f"{DOCS}/create-a-compute-instance": "The root user is the main account and has access to the "
    "entire system, including files and commands.\n\nEach has an address, which is a public IPv4 "
    "address automatically assigned to your Linode. This address is included at no additional cost",
    f"{DOCS}/backup-service": "Backups is a managed service that automatically backs up your disks "
    "at regular intervals.\n\nThe Backups service is available as a paid add-on for Linodes.",
    "https://techdocs.akamai.com/quick-deploy-apps/docs/docker": "Deploy Docker, a tool that "
    "enables you to create, deploy, and manage containers.\n\n**Recommended plans:** All plan "
    "types and sizes can be used.",
}


def _linode_only(monkeypatch: pytest.MonkeyPatch) -> dict[str, Plan]:
    listing = vendors.listings()["linode"]
    for module in (job, store):
        monkeypatch.setattr(module, "listings", lambda: {"linode": listing})
    return {p.id: p for p in listing.product.plans}


def _transfer(plan: Plan) -> tuple[Slot, NumberFact]:
    return next(
        (Slot("limit", str(i)), x.value)
        for i, x in enumerate(plan.limits)
        if x.metric == "transfer_gb"
    )


def _amount(plan: Plan, price_id: str) -> Decimal:
    price = next(p.price and p.price.value for p in plan.prices if p.id == price_id)
    assert price
    return price.amount


async def test_published_facts_move_off_the_blocked_page(
    db: Conn, web: Web, monkeypatch: pytest.MonkeyPatch
) -> None:
    plans = _linode_only(monkeypatch)
    web.pages = PAGES
    web.failing = {BLOCKED: "blocked"}
    web.now = datetime.now(UTC)

    # As it was: two facts from the blocked page, and transfer counted in GB.
    for plan_id, (_, included) in PUBLISHED.items():
        plan = plans[plan_id]
        old = {
            slot: fact.model_copy(
                update={"evidence": [e.model_copy(update={"url": BLOCKED}) for e in fact.evidence]}
            )
            for slot, fact in vendors.facts(plan)
            if any(e.url in (TRANSFER, DISKS) for e in fact.evidence)
        }
        assert len(old) == 2  # extra transfer, and what happens when the disk is full
        slot, fact = _transfer(plan)
        old[slot] = fact.model_copy(update={"value": Decimal(included)})
        plan = vendors.with_facts(plan, old)
        next(p for p in plan.prices if p.id == "transfer").units = Decimal(1)
        await store.publish(db, plan, replacing=None)
    # When the job published them. The file must be newer than this to replace them.
    await db.execute("update plan_versions set created_at = '2026-12-24T20:31:00Z'")

    assert await job.run(db) == [SAID]  # nothing moved or held: every other quote is on its page
    assert set(web.read) == {*PAGES, BLOCKED}
    assert web.asked == []
    assert await store.held(db) == {}
    new = await store.published(db)
    assert new.keys() == PUBLISHED.keys()
    for plan_id, (dollars, included) in PUBLISHED.items():
        plan = new[plan_id].plan
        assert _amount(plan, "base") == dollars
        assert _amount(plan, "transfer") == Decimal("0.005")
        assert next(p.units for p in plan.prices if p.id == "transfer") == 1 / GIB
        assert _transfer(plan)[1].value == included * GIB
        for _, fact in vendors.facts(plan):
            assert fact.status == "verified"
            read = [e for e in fact.evidence if e.url != BLOCKED]
            assert read and all(e.url in PAGES and e.checked_at == web.now for e in read)
        assert plan.prices_checked_at == web.now

    web.tomorrow()
    assert await job.run(db) == [SAID]
    # The docs once a week, and the blocked page until it can be read.
    assert set(web.read) == {f"{API}/linode/types", TRANSFER, BLOCKED}
    assert web.asked == []


async def test_a_new_transfer_price_is_read_again_by_the_ai(
    db: Conn, web: Web, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three quotes prove it, so code alone does not change it."""
    _linode_only(monkeypatch)
    web.pages = PAGES
    web.failing = {BLOCKED: "blocked"}
    web.now = datetime.now(UTC)
    assert await job.run(db) == [SAID]

    web.tomorrow()
    web.pages = PAGES | {TRANSFER: PAGES[TRANSFER].replace("0.005", "0.006")}
    web.answers["None money"] = MoneyFact(  # the page names no plan
        status="verified",
        value=Money(amount=Decimal("0.006"), currency="USD", usd=Decimal("0.006")),
        evidence=[
            Evidence(quote='"hourly": 0.006', url=TRANSFER, section=None, checked_at=web.now)
        ],
    )
    said = await job.run(db)
    assert len(web.asked) == 3
    assert said[0] == SAID
    assert len(said) == 4 and all("transfer 0.005 USD -> 0.006 USD" in x for x in said[1:]), said
    assert await store.held(db) == {}
