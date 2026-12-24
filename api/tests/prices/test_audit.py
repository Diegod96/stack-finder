"""What the audits of 24 December 2026 found wrong or missing in the price list (docs/accuracy/).

Each fact is checked again on `audit_pages.md`: the few lines we need of the vendors' own pages,
saved that day.
"""

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import ANY

import pytest

from stack_finder.prices import read
from stack_finder.prices.vendors import Slot, facts, listings
from stack_finder.reader.text import split_sections
from stack_finder.shapes import AnyFact, Money, Page, Plan, ReaderSettings


def _pages() -> dict[str, Page]:
    pages: dict[str, Page] = {}
    text = (Path(__file__).parent / "audit_pages.md").read_text()
    for part in text.split("<!-- page: ")[1:]:
        url, body = part.split(" -->\n", 1)
        pages[url] = Page(
            url=url,
            settings=ReaderSettings(),
            status="ok",
            sections=split_sections(body),
            fetched_at=datetime(2026, 12, 24, tzinfo=UTC),
        )
    return pages


PAGES = _pages()
GIB = Decimal("1.073741824")  # GB
PER_GIB = 1 / GIB
GIB_PRICE = "per GiB"
LAUNCH = "launch-0.25cu launch-0.5cu launch-1cu"
PAID = "0.1c-256mb 0.5c-1g 1c-2g 1c-4g"

# product, its plans (all of them when empty), part of the plan, value, words the quote must hold
CASES: list[tuple[str, str, str, object, str]] = [
    # Databases
    ("aiven-postgres", "free developer hobbyist", "past storage_gb", "cutoff", "stops further"),
    ("aiven-postgres", "startup-4", "past storage_gb", "pay_as_you_go", "pay only for extra"),
    ("aiven-postgres", "hobbyist", "feature backups", True, "Single backup only"),
    ("aiven-postgres", "startup-4", "past storage_gb", "pay_as_you_go", "business needs | Not"),
    ("aiven-postgres", "free developer", "feature eu_region", True, "Europe or North America"),
    ("aiven-postgres", "hobbyist startup-4", "feature us_region", True, "do-nyc"),
    ("aiven-postgres", "hobbyist startup-4", "feature eu_region", True, "Germany: Frankfurt"),
    ("aiven-postgres", "hobbyist", "feature eu_region", True, '"do-fra":{"disk_space_mb":8192'),
    ("aiven-postgres", "free", "limit storage_gb", GIB, "1 GB"),
    ("aiven-postgres", "developer hobbyist", "limit storage_gb", 8 * GIB, "8 GB"),
    ("aiven-postgres", "startup-4", "limit storage_gb", 80 * GIB, "80 GB"),
    ("aiven-postgres", "", "past storage_gb", ANY, "80-GiB disk"),
    ("aiven-postgres", "startup-4", "ceiling storage_gb", 400 * GIB, '"disk_space_cap_mb":409600'),
    ("aiven-postgres", "startup-4", "price storage", ("0.00054", 10), "disk_space_gb_price_usd"),
    ("aiven-postgres", "startup-4", "sold_in storage", 10 * GIB, '"disk_space_step_mb":10240'),
    ("cockroachdb", "", "feature listen_notify", False, "does not implement this mechanism"),
    ("cockroachdb", "standard-2vcpu", "feature eu_region", False, "N. Virginia"),
    ("cockroachdb", "standard-2vcpu-eu", "feature us_region", False, "Ireland"),
    ("cockroachdb", "standard-2vcpu-eu", "feature eu_region", True, "Ireland"),
    ("cockroachdb", "standard-2vcpu-eu", "price compute", ("0.099", 2), "Ireland"),
    ("cockroachdb", "standard-2vcpu-eu", "price storage", ("0.35", PER_GIB), "Ireland"),
    ("cockroachdb", "", "feature session_locks", False, "on every Continuum Cloud cluster"),
    ("cockroachdb", "", "feature listen_notify", False, "on every Continuum Cloud cluster"),
    ("cockroachdb", "", "feature pgvector", True, "on every Continuum Cloud cluster"),
    ("cockroachdb", "", "feature backups", True, "default 1 hour"),
    ("cockroachdb", "", "limit transfer_gb", 0, "billed per GiB on traffic leaving"),
    ("cockroachdb", "", "past transfer_gb", "pay_as_you_go", "billed per GiB on traffic leaving"),
    ("cockroachdb", "", "ceiling transfer_gb", 10240 * GIB, "First 10 TiB"),
    ("cockroachdb", "", "limit vcpu", 2, "2 vCPU"),
    ("cockroachdb", "standard-2vcpu", "price storage", ("0.32", PER_GIB), "$/GiB-month"),
    ("cockroachdb", "", "price transfer", ("0.09216", PER_GIB), "internet, per GiB"),
    ("digitalocean-postgres", "", "feature us_region", True, "| NYC1 |"),
    ("digitalocean-postgres", "", "feature eu_region", True, "| AMS3 |"),
    ("digitalocean-postgres", "", "price storage", ("0.215", 10), GIB_PRICE),
    ("digitalocean-postgres", "", "sold_in storage", 10 * GIB, "10 GiB increments"),
    ("digitalocean-postgres", "basic-1gb", "limit storage_gb", 10 * GIB, "10 GiB - 30 GiB"),
    ("digitalocean-postgres", "basic-4gb", "limit storage_gb", 60 * GIB, "60 GiB - 120 GiB"),
    ("neon", "", "feature postgres", True, "Services include"),
    ("neon", LAUNCH, "feature always_on", True, "maintain an always-active compute"),
    ("planetscale-postgres", "ps-5", "feature eu_region", True, "Dublin"),
    ("planetscale-postgres", "ps-10 ps-20 ps-40", "feature eu_region", False, "us-east-1"),
    ("planetscale-postgres", "ps-10-eu", "feature eu_region", True, "Dublin"),
    ("planetscale-postgres", "ps-10-eu", "feature us_region", False, "Dublin"),
    ("planetscale-postgres", "ps-10-eu", "price base", ("13", 1), "PS-10 | arm64"),
    ("planetscale-postgres", "ps-20-eu", "price base", ("19", 1), "PS-20 | arm64"),
    ("planetscale-postgres", "ps-40-eu", "price base", ("31", 1), "PS-40 | arm64"),
    ("planetscale-postgres", "ps-10-eu", "price storage", ("0.138", 1), '"rate"'),
    ("planetscale-postgres", "ps-10-eu", "price transfer", ("0.06", 1), '"rate"'),
    ("planetscale-postgres", "ps-10-azure-eu", "price base", ("12", 1), "PS-10 | x86-64"),
    ("planetscale-postgres", "ps-10-azure-eu", "price storage", ("0.148", 1), '"rate"'),
    ("planetscale-postgres", "ps-10-azure-eu", "price transfer", ("0.06", 1), '"rate"'),
    ("planetscale-postgres", "ps-10-azure-eu", "feature eu_region", True, "Netherlands"),
    ("planetscale-postgres", "ps-10-azure-eu", "feature us_region", False, "Netherlands"),
    ("planetscale-postgres", "", "feature always_on", True, "don't scale to zero, though Postgres"),
    ("render-postgres", PAID, "feature always_on", True, "No idle spin-down"),
    ("render-postgres", "free", "feature always_on", False, "expire 30 days after creation"),
    ("render-postgres", "free", "feature always_on", False, "Render deletes the database"),
    ("render-postgres", "free 0.1c-256mb", "limit vcpu", Decimal("0.1"), "0.1 CPU"),
    ("render-postgres", "0.1c-256mb 1c-4g", "sold_in storage", 5, "1 GB or any multiple of 5"),
    ("render-postgres", "0.1c-256mb 1c-4g", "price storage", ("0.30", 5), "$0.30/GB"),
    ("supabase", "", "feature pgvector", True, "enable the extension"),
    ("supabase", "pro-micro pro-small", "feature always_on", True, "cannot be paused"),
    ("supabase", "free", "past transfer_gb", "cutoff", "402 status code"),
    # App hosting
    ("digitalocean-app-platform", "s-1vcpu-0.5gb", "limit transfer_gb", 50 * GIB, "50 GiB"),
    ("digitalocean-app-platform", "s-1vcpu-1gb-fixed", "limit transfer_gb", 100 * GIB, "100 GiB"),
    ("digitalocean-app-platform", "s-1vcpu-2gb", "limit transfer_gb", 200 * GIB, "200 GiB"),
    ("digitalocean-app-platform", "s-2vcpu-4gb", "limit transfer_gb", 250 * GIB, "250 GiB"),
    ("digitalocean-app-platform", "", "price transfer", ("0.02", PER_GIB), GIB_PRICE),
    ("digitalocean-app-platform", "", "feature always_on", True, "To request access"),
    ("digitalocean-app-platform", "", "feature websockets", True, "handles websocket connections"),
    ("fly-io", "", "feature always_on", True, "will never stop Machines"),
    ("fly-io", "", "feature always_on", True, "what `fly launch` writes by default"),
    ("fly-io", "free-256mb free-512mb", "feature eu_region", True, "Frankfurt"),
    ("fly-io", "shared-1x-256mb shared-2x-2gb", "feature eu_region", False, "Ashburn"),
    ("fly-io", "shared-1x-256mb-eu", "feature eu_region", True, "Frankfurt"),
    ("fly-io", "shared-1x-256mb-eu", "feature us_region", False, "Frankfurt"),
    ("fly-io", "shared-1x-256mb-eu", "price machine", ("2.53", 1), "Frankfurt"),
    ("fly-io", "shared-1x-512mb-eu", "price machine", ("3.69", Decimal("1.154")), "| 1.154 |"),
    ("fly-io", "shared-1x-1gb-eu", "price machine", ("7.73", 1), "Frankfurt"),
    ("fly-io", "shared-2x-512mb", "price machine", ("4.39", 1), "shared-cpu-2x"),
    ("fly-io", "shared-2x-512mb-eu", "price machine", ("4.39", Decimal("1.154")), "| 1.154 |"),
    ("fly-io", "shared-2x-2gb-eu", "price machine", ("13.39", Decimal("1.154")), "| 1.154 |"),
    ("fly-io", "", "feature websockets", True, "WebSockets work"),
    ("fly-io", "shared-1x-256mb", "limit vcpu", 1, "single shared vCPU"),
    ("fly-io", "shared-2x-2gb", "limit vcpu", 2, "CPU Cores: 2"),
    ("fly-io", "free-256mb free-512mb", "free_up_to", 5, "$5 of usage every month"),
    ("fly-io", "free-256mb free-512mb", "free_up_to", 5, "billed at standard rates from the first"),
    ("heroku", "", "feature websockets", True, "WebSocket protocol"),
    ("heroku", "", "feature persistent_disk", False, "Volume mounting is not supported"),
    ("heroku", "eco", "feature background_workers", False, "it also sleeps"),
    ("heroku", "performance-m", "feature always_on", True, "Always on"),
    ("northflank", "", "feature always_on", True, "a container that stays up"),
    ("northflank", "", "feature background_workers", True, "a service for a continuous worker"),
    ("northflank", "compute-10", "price base", ("2.7", 1), "nf-compute-10"),
    ("northflank", "compute-10", "limit memory_gb", Decimal("0.25"), '"ramResource":256'),
    ("northflank", "compute-10", "limit vcpu", Decimal("0.1"), '"cpuResource":0.1'),
    ("northflank", "compute-20", "price base", ("5.4", 1), "nf-compute-20"),
    ("northflank", "compute-20", "limit memory_gb", Decimal("0.5"), '"ramResource":512'),
    ("northflank", "compute-20", "limit vcpu", Decimal("0.2"), '"cpuResource":0.2'),
    ("render", "0.5c-512mb 1c-2g 2c-4g", "feature always_on", True, "do not spin down"),
    ("render", "free", "feature background_workers", False, "don't support Free instances"),
    ("render", "free", "limit vcpu", Decimal("0.1"), "0.1 CPU"),
    ("render", "0.5c-512mb", "limit vcpu", Decimal("0.5"), "0.5 CPU"),
    # Servers
    ("digitalocean-droplets", "", "feature always_on", True, "always-on workloads"),
    ("digitalocean-droplets", "", "feature docker", True, "Docker"),
    ("digitalocean-droplets", "", "feature public_ipv4", True, "public IPv4 is included"),
    ("digitalocean-droplets", "", "past storage_gb", "cutoff", "disk is full"),
    ("digitalocean-droplets", "", "price transfer", ("0.01", PER_GIB), GIB_PRICE),
    ("digitalocean-droplets", "basic-1gb", "limit storage_gb", 25 * GIB, "25 GiB"),
    ("digitalocean-droplets", "basic-1gb", "limit transfer_gb", 1000 * GIB, "1,000 GiB"),
    ("hetzner-cloud", "", "feature docker", True, "Docker installation"),
    ("hetzner-cloud", "", "feature us_region", False, "eu-central HEL1"),
    ("hetzner-cloud", "", "past storage_gb", "cutoff", "have to `Rescale`"),
    ("lightsail", "", "feature backups", True, "daily backups"),
    ("lightsail", "", "feature docker", True, "install Docker"),
    ("lightsail", "", "past storage_gb", "cutoff", "device is full"),
    ("linode", "", "feature docker", True, "Deploy Docker"),
    ("linode", "", "past storage_gb", "cutoff", "only be increased by upgrading"),
    ("linode", "", "price transfer", ("0.005", PER_GIB), '"hourly": 0.005'),
    ("linode", "", "past transfer_gb", "pay_as_you_go", "adds to your transfer pool, in GB"),
    ("linode", "", "past transfer_gb", "pay_as_you_go", "in GB, past your monthly quota"),
    ("linode", "", "past transfer_gb", "pay_as_you_go", "gibibytes (GiB)"),
    ("vultr", "vc2-1c-0.5gb", "price base", ("3.5", 1), "vc2-1c-0.5gb"),
    ("vultr", "vc2-1c-0.5gb", "limit transfer_gb", 2560, '"free_bandwidth_credits": 2048'),
    ("vultr", "vc2-1c-1gb", "limit transfer_gb", 3072, "2 TB allotment of free"),
    ("vultr", "vc2-1c-2gb", "limit transfer_gb", 4096, "2 TB allotment of free"),
    ("vultr", "vc2-2c-4gb", "limit transfer_gb", 5120, "total of your free bandwidth"),
    ("vultr", "vc2-1c-0.5gb", "feature eu_region", False, '["ewr"]'),
    ("vultr", "", "feature docker", True, "Docker Community Edition"),
    ("vultr", "", "past storage_gb", "cutoff", "disk space is full"),
]


def fact_at(plan: Plan, where: str) -> tuple[Slot, AnyFact]:
    """ "limit storage_gb" is the first limit on storage, what is included. "ceiling" is last."""
    part, _, key = where.partition(" ")
    if part in ("limit", "past", "ceiling"):
        found = [str(i) for i, x in enumerate(plan.limits) if x.metric == key]
        part, key = ("limit", found[-1]) if part == "ceiling" else (part, found[0])
    return Slot(part, key), dict(facts(plan))[Slot(part, key)]


@pytest.mark.parametrize(("product", "plans", "where", "value", "words"), CASES)
def test_audited_facts_are_right_and_proven(
    product: str, plans: str, where: str, value: object, words: str
) -> None:
    listing = listings()[product]
    chosen = [f"{product}/{p}" for p in plans.split()] or [p.id for p in listing.product.plans]
    by_id = {p.id: p for p in listing.product.plans}
    for plan_id in chosen:
        plan = by_id[plan_id]
        slot, fact = fact_at(plan, where)
        ours: object = fact.value
        if isinstance(ours, Money):
            assert ours.currency == "USD"
            ours = ours.amount
        if isinstance(value, tuple):
            amount, units = value
            assert ours == Decimal(amount)
            assert next(p.units for p in plan.prices if p.id == slot.key) == units
        else:
            assert ours == value
        assert any(words in e.quote for e in fact.evidence)
        assert {e.url for e in fact.evidence} <= PAGES.keys()
        assert read.still_there(fact, PAGES, listing.under[plan_id, slot])


def test_a_smaller_first_step_is_kept() -> None:
    plans = [p for p in listings()["render-postgres"].product.plans if not p.is_free]
    assert [p.smallest_step for x in plans for p in x.prices if p.sold_in] == [1] * len(plans)
