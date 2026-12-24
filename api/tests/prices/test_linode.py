"""akamai.com blocks our reader on Cloudflare, so Linode's facts moved off its pricing page."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from stack_finder.db import Conn
from stack_finder.prices import job, store, vendors
from stack_finder.prices.vendors import Slot
from stack_finder.shapes import NumberFact, Plan

from .conftest import Web

BLOCKED = "https://www.akamai.com/cloud/pricing/cpu"
API = "https://api.linode.com/v4"
DOCS = "https://techdocs.akamai.com/cloud-computing/docs"
TRANSFER = f"{API}/network-transfer/prices"
BILLING = f"{DOCS}/understanding-how-billing-works"
DISKS = f"{DOCS}/manage-disks-on-a-compute-instance"

GIB = Decimal("1.073741824")  # GB

# Saved on 24 December 2026, cut down to what the list uses.
PAGES = {
    f"{API}/linode/types": """{"data": [
{"id": "g6-nanode-1", "label": "Nanode 1GB", "price": {"hourly": 0.0075, "monthly": 5.0}, "region_prices": [{"id": "id-cgk", "hourly": 0.009, "monthly": 6.0}], "memory": 1024, "disk": 25600, "transfer": 1000, "vcpus": 1},
{"id": "g6-standard-1", "label": "Linode 2GB", "price": {"hourly": 0.018, "monthly": 12.0}, "region_prices": [{"id": "id-cgk", "hourly": 0.022, "monthly": 14.4}], "memory": 2048, "disk": 51200, "transfer": 2000, "vcpus": 1},
{"id": "g6-standard-2", "label": "Linode 4GB", "price": {"hourly": 0.036, "monthly": 24.0}, "region_prices": [{"id": "id-cgk", "hourly": 0.043, "monthly": 28.8}], "memory": 4096, "disk": 81920, "transfer": 4000, "vcpus": 2}]}""",  # noqa: E501
    f"{API}/regions": """{"data": [{"id": "us-east", "label": "Newark, NJ", "country": "us"},
{"id": "eu-central", "label": "Frankfurt, DE", "country": "de"}]}""",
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
    f"{DOCS}/create-a-compute-instance": "The root user is the main account and has access to the "
    "entire system, including files and commands.\n\nEach has an address, which is a public IPv4 "
    "address automatically assigned to your Linode. This address is included at no additional cost",
    f"{DOCS}/backup-service": "Backups is a managed service that automatically backs up your disks "
    "at regular intervals.",
    "https://techdocs.akamai.com/quick-deploy-apps/docs/docker": "Deploy Docker, a tool that "
    "enables you to create, deploy, and manage containers.\n\n**Recommended plans:** All plan "
    "types and sizes can be used.",
}


def _as_published(plan: Plan) -> Plan:
    """The plan as it was: two facts from the blocked page, and transfer counted in GB."""
    old = {
        slot: fact.model_copy(
            update={"evidence": [e.model_copy(update={"url": BLOCKED}) for e in fact.evidence]}
        )
        for slot, fact in vendors.facts(plan)
        if any(e.url in (TRANSFER, DISKS) for e in fact.evidence)
    }
    assert len(old) == 2  # extra transfer, and what happens when the disk is full
    i, limit = next((i, x) for i, x in enumerate(plan.limits) if x.metric == "transfer_gb")
    assert limit.value.value
    was = NumberFact.model_validate(
        limit.value.model_dump() | {"value": round(limit.value.value / GIB)}
    )
    plan = vendors.with_facts(plan, {**old, Slot("limit", str(i)): was})
    next(p for p in plan.prices if p.id == "transfer").units = Decimal(1)
    return plan


async def test_published_facts_move_off_the_blocked_page(
    db: Conn, web: Web, monkeypatch: pytest.MonkeyPatch
) -> None:
    listing = vendors.listings()["linode"]
    for module in (job, store):
        monkeypatch.setattr(module, "listings", lambda: {"linode": listing})
    web.pages = PAGES
    web.now = datetime.now(UTC)

    for plan in listing.product.plans:
        await store.publish(db, _as_published(plan), replacing=None)
    # When the job published them. The file must be newer than this to replace them.
    await db.execute("update plan_versions set created_at = '2026-12-24T20:31:00Z'")
    old = await store.published(db)

    assert await job.run(db) == []  # nothing moved, held or failed: every quote is on its page
    assert set(web.read) == set(PAGES)
    assert web.asked == []
    assert await store.held(db) == {}
    new = await store.published(db)
    assert new.keys() == old.keys() == {p.id for p in listing.product.plans}
    for plan_id, version in new.items():
        before = dict(vendors.facts(old[plan_id].plan))
        for slot, fact in vendors.facts(version.plan):
            assert fact.status == before[slot].status
            assert all(e.url in PAGES and e.checked_at == web.now for e in fact.evidence)
            if slot.part != "limit":
                assert fact.value == before[slot].value
        for was, now in zip(old[plan_id].plan.limits, version.plan.limits, strict=True):
            assert was.value.value and now.value.value
            size = GIB if now.metric == "transfer_gb" else 1
            assert now.value.value == was.value.value * size
        extra = next(p for p in version.plan.prices if p.id == "transfer")
        assert extra.units == 1 / GIB
        assert version.plan.prices_checked_at == web.now

    web.tomorrow()
    assert await job.run(db) == []
    assert set(web.read) == {f"{API}/linode/types", TRANSFER}  # the docs once a week
    assert web.asked == []
