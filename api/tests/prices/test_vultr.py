"""Vultr's FAQ page has blocked our reader, so no price or limit is from it. And its $3.50 plan."""

from datetime import UTC, datetime

import pytest

from stack_finder.db import Conn
from stack_finder.prices import job, store, vendors
from stack_finder.rules import decide
from stack_finder.shapes import Decision, DecisionInputs, Feature, FeatureTest, Need
from stack_finder.sizes import SIZES

from .conftest import Web

FAQ = "https://www.vultr.com/resources/faq/"
DOCS = "https://docs.vultr.com/support"
OVERAGE = f"{DOCS}/platform/billing/what-is-the-bandwidth-overage-rate"
CAPS = f"{DOCS}/platform/billing/how-are-bandwidth-caps-calculated"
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
FREE_GB = "https://raw.githubusercontent.com/vultr/govultr/master/account_test.go"

# Saved on 24 December 2026. The two data pages are cut down to what the list uses.
PAGES = {
    "https://api.vultr.com/v2/plans": """{"plans":[
{"id":"vc2-1c-0.5gb","vcpu_count":1,"ram":512,"disk":10,"disk_type":"SSD","disk_count":1,"bandwidth":512,"monthly_cost":3.5,"hourly_cost":0.005,"monthly_cost_preemptible":3.5,"hourly_cost_preemptible":0.005,"invoice_type":"monthly","type":"vc2","locations":["ewr"]},
{"id":"vc2-1c-1gb","vcpu_count":1,"ram":1024,"disk":25,"disk_type":"SSD","disk_count":1,"bandwidth":1024,"monthly_cost":5,"hourly_cost":0.007,"monthly_cost_preemptible":5,"hourly_cost_preemptible":0.007,"invoice_type":"monthly","type":"vc2","locations":["ewr","ord","dfw","sea","lax","atl","ams","lhr","fra"]},
{"id":"vc2-1c-2gb","vcpu_count":1,"ram":2048,"disk":55,"disk_type":"SSD","disk_count":1,"bandwidth":2048,"monthly_cost":10,"hourly_cost":0.014,"monthly_cost_preemptible":10,"hourly_cost_preemptible":0.014,"invoice_type":"monthly","type":"vc2","locations":["ewr","ord","dfw","sea","lax","atl","ams","lhr","fra"]},
{"id":"vc2-2c-4gb","vcpu_count":2,"ram":4096,"disk":80,"disk_type":"SSD","disk_count":1,"bandwidth":3072,"monthly_cost":20,"hourly_cost":0.027,"monthly_cost_preemptible":20,"hourly_cost_preemptible":0.027,"invoice_type":"monthly","type":"vc2","locations":["ewr","ord","dfw","sea","lax","atl","ams","lhr","fra"]}]}""",
    FAQ: "The $3.50 plan is similar to the $2.50 plan but it also includes an IPv4 address by "
    "default. The limit on the $3.50 plan is 5 instances per account. Their primary purpose is for "
    "early development and testing of ideas before upgrading or snapshot re-deployment to a larger "
    "permanent instance. These plans are not available for API automation.",
    "https://api.vultr.com/v2/regions": """{"regions":[
{"id":"ewr","city":"New Jersey","country":"US","continent":"North America"},
{"id":"fra","city":"Frankfurt","country":"DE","continent":"Europe"}]}""",
    OVERAGE: "Bandwidth usage exceeding your plan's allocated quota is billed at an overage rate "
    "of **$0.01 per GB**.",
    CAPS: """Your bandwidth cap is the total of your free bandwidth, instance bandwidth, and any \
purchased bandwidth.

* **Free Bandwidth**: Each month you receive a **2 TB** allotment of free bandwidth.

* **Instance Bandwidth**: Each instance plan has a different monthly cap, so each hour the \
instance runs, you accrue one hour's worth of that instance's monthly cap.""",
    FREE_GB: '"free_bandwidth_credits": 2048,',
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
}


async def test_published_facts_move_off_the_faq_page(
    db: Conn, web: Web, monkeypatch: pytest.MonkeyPatch
) -> None:
    listing = vendors.listings()["vultr"]
    for module in (job, store):
        monkeypatch.setattr(module, "listings", lambda: {"vultr": listing})
    web.pages = PAGES
    web.now = datetime.now(UTC)

    # What was published before: the same values, with the FAQ page as proof. One plan is held,
    # and one was not on the list yet.
    (added, *plans) = listing.product.plans
    for plan in plans:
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
    assert added.id == "vultr/vc2-1c-0.5gb"
    assert new.keys() == old.keys() | {added.id}
    for plan_id, version in new.items():
        before = dict(vendors.facts(old[plan_id].plan if plan_id in old else added))
        for slot, fact in vendors.facts(version.plan):
            assert (fact.status, fact.value) == (before[slot].status, before[slot].value)
            assert all(e.url in PAGES and e.checked_at == web.now for e in fact.evidence)
        assert version.plan.prices_checked_at == web.now

    web.tomorrow()
    assert await job.run(db) == []
    assert not {ROOT, FAQ} & set(web.read)  # no price on them, so once a week
    assert {OVERAGE, BACKUPS} <= set(web.read)
    assert web.asked == []


async def test_a_blocked_faq_page_changes_nothing(
    db: Conn, web: Web, monkeypatch: pytest.MonkeyPatch
) -> None:
    listing = vendors.listings()["vultr"]
    for module in (job, store):
        monkeypatch.setattr(module, "listings", lambda: {"vultr": listing})
    web.pages = PAGES
    web.now = datetime.now(UTC)
    web.failing = {FAQ: "blocked"}
    assert await job.run(db) == [f"vultr: blocked, kept the last facts: {FAQ}"]
    plan = (await store.published(db))["vultr/vc2-1c-0.5gb"].plan
    assert plan.prices_checked_at == web.now
    faq, sold_in = plan.good_to_know
    assert faq == listing.product.plans[0].good_to_know[0]
    assert sold_in.evidence[0].checked_at == web.now
    assert await store.held(db) == {}


def test_the_smallest_server_is_picked_only_where_it_is_sold() -> None:
    listings = vendors.listings()
    products = [x.product for x in listings.values()]
    checked = listings["vultr"].product.plans[0].prices_checked_at
    assert checked
    size = next(s for s in SIZES if s.name == "side_project")

    def decision(*features: Feature) -> Decision:
        needs = [
            Need(
                id=name,
                label=name,
                categories=["server"],
                test=FeatureTest(feature=name),
                level="must",
                source="person",
                why="Because.",
            )
            for name in features
        ]
        inputs = DecisionInputs(category="server", needs=needs, size=size)
        return decide(products, inputs, SIZES, checked)

    for found in (decision("docker"), decision("docker", "us_region")):
        assert found.pick == "vultr/vc2-1c-0.5gb"
        assert "Vultr means this server for early development and testing" in found.summary
        assert "It is sold in New Jersey only." in found.summary
    assert decision("docker", "eu_region").pick == "digitalocean-droplets/basic-512mb"
