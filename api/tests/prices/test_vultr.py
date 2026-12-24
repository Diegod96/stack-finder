"""Vultr's FAQ page blocks our reader, so its facts moved to docs.vultr.com."""

from datetime import UTC, datetime

import pytest

from stack_finder.db import Conn
from stack_finder.prices import job, store, vendors

from .conftest import Web

FAQ = "https://www.vultr.com/resources/faq/"
DOCS = "https://docs.vultr.com/support"
OVERAGE = f"{DOCS}/platform/billing/what-is-the-bandwidth-overage-rate"
BACKUPS = f"{DOCS}/platform/billing/how-much-does-it-cost-to-enable-automatic-backups"
ROOT = (
    f"{DOCS}/products/compute/instances"
    "/why-did-i-not-receive-an-email-with-my-vultr-instance-root-password"
)

DOCKER = "https://docs.vultr.com/how-to-use-vultrs-docker-marketplace-application"
FULL_DISK = (
    f"{DOCS}/products/compute/instances"
    "/how-do-i-recover-access-to-a-vultr-instance-that-is-at-100-disk-usage"
)
MINECRAFT = "https://www.vultr.com/docs/one-click-minecraft/"

# Saved on 24 December 2026. The two data pages are cut down to what the list uses.
PAGES = {
    "https://api.vultr.com/v2/plans": """{"plans":[
{"id":"vc2-1c-1gb","vcpu_count":1,"ram":1024,"disk":25,"disk_type":"SSD","disk_count":1,"bandwidth":1024,"monthly_cost":5,"hourly_cost":0.007},
{"id":"vc2-1c-2gb","vcpu_count":1,"ram":2048,"disk":55,"disk_type":"SSD","disk_count":1,"bandwidth":2048,"monthly_cost":10,"hourly_cost":0.014},
{"id":"vc2-2c-4gb","vcpu_count":2,"ram":4096,"disk":80,"disk_type":"SSD","disk_count":1,"bandwidth":3072,"monthly_cost":20,"hourly_cost":0.027}]}""",
    "https://api.vultr.com/v2/regions": """{"regions":[
{"id":"ewr","city":"New Jersey","country":"US","continent":"North America"},
{"id":"fra","city":"Frankfurt","country":"DE","continent":"Europe"}]}""",
    OVERAGE: "Bandwidth usage exceeding your plan's allocated quota is billed at an overage rate "
    "of **$0.01 per GB**.",
    BACKUPS: """# How Much Does It Cost to Enable Automatic Backups?

Enabling Automatic Backups on a Vultr instance incurs an additional **20% charge** based on the \
instance\u2019s base hourly or monthly price.""",
    ROOT: """Vultr does not send root passwords via email for security reasons.

When you deploy a new instance, Vultr automatically generates a random root password. You can \
view this password securely from the Vultr Console by selecting your instance and navigating to \
the instance information page.""",
    DOCKER: "The Vultr Docker Marketplace Application deploys Docker Community Edition (CE) with a "
    "pre-configured environment.",
    FULL_DISK: "When disk space is full, services may fail to start, login sessions can be "
    "blocked, and even plan resizing may not succeed until space is freed.",
    MINECRAFT: "- **Always-On Personal World**: Keep your world running 24/7 on a dedicated cloud "
    "instance with automatic backups and DDoS protection.",
}


async def test_published_facts_move_off_the_faq_page(
    db: Conn, web: Web, monkeypatch: pytest.MonkeyPatch
) -> None:
    listing = vendors.listings()["vultr"]
    for module in (job, store):
        monkeypatch.setattr(module, "listings", lambda: {"vultr": listing})
    web.pages = PAGES
    web.now = datetime.now(UTC)

    # What was published before: the same values, with the FAQ page as proof. One plan is held.
    for plan in listing.product.plans:
        faq = {
            slot: fact.model_copy(
                update={"evidence": [e.model_copy(update={"url": FAQ}) for e in fact.evidence]}
            )
            for slot, fact in vendors.facts(plan)
            if any(e.url in (OVERAGE, BACKUPS, ROOT) for e in fact.evidence)
        }
        assert len(faq) == 4  # extra transfer, what happens past the limit, root access, backups
        await store.publish(db, vendors.with_facts(plan, faq), replacing=None)
    old = await store.published(db)
    held = old["vultr/vc2-1c-1gb"]
    assert await store.hold(db, held.plan, "a quote is gone", instead_of=held)
    # After the FAQ facts were checked. The file must be newer than this to replace them.
    await db.execute("update plan_versions set created_at = '2026-12-24T00:00:00Z'")

    assert await job.run(db) == []  # nothing moved, held or failed: every quote is on its page
    assert set(web.read) == set(PAGES)
    assert web.asked == []
    assert await store.held(db) == {}
    new = await store.published(db)
    assert new.keys() == old.keys()
    for plan_id, version in new.items():
        before = dict(vendors.facts(old[plan_id].plan))
        for slot, fact in vendors.facts(version.plan):
            assert (fact.status, fact.value) == (before[slot].status, before[slot].value)
            assert all(e.url in PAGES and e.checked_at == web.now for e in fact.evidence)
        assert version.plan.prices_checked_at == web.now

    web.tomorrow()
    assert await job.run(db) == []
    assert ROOT not in web.read  # no price on it, so once a week
    assert {OVERAGE, BACKUPS} <= set(web.read)
    assert web.asked == []
