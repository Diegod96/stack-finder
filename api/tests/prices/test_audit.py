"""What the audits of 24 December 2026 found wrong or missing in the price list (docs/accuracy/).

Each fact is checked again on `audit_pages.md`: the few lines we need of the vendors' own pages,
saved that day.
"""

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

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
PAID = "0.1c-256mb 0.5c-1g 1c-2g 1c-4g"

# product, its plans (all of them when empty), part of the plan, value, words the quote must hold
CASES: list[tuple[str, str, str, object, str]] = [
    # Databases
    ("aiven-postgres", "free developer hobbyist", "past storage_gb", "cutoff", "stops further"),
    ("aiven-postgres", "startup-4", "past storage_gb", "pay_as_you_go", "pay only for extra"),
    ("aiven-postgres", "hobbyist", "feature backups", True, "Single backup only"),
    ("aiven-postgres", "startup-4", "past storage_gb", "pay_as_you_go", "business needs | Not"),
    ("cockroachdb", "", "feature always_on", False, "autoscale down to zero nodes"),
    ("cockroachdb", "", "limit transfer_gb", 0, "billed per GiB on traffic leaving"),
    ("cockroachdb", "", "past transfer_gb", "pay_as_you_go", "billed per GiB on traffic leaving"),
    ("cockroachdb", "", "ceiling transfer_gb", 10240 * GIB, "First 10 TiB"),
    ("cockroachdb", "", "limit vcpu", 2, "2 vCPU"),
    ("cockroachdb", "", "price storage", ("0.32", PER_GIB), "$/GiB-month"),
    ("cockroachdb", "", "price transfer", ("0.09216", PER_GIB), "internet, per GiB"),
    ("digitalocean-postgres", "", "price storage", ("0.215", 10), GIB_PRICE),
    ("digitalocean-postgres", "", "sold_in storage", 10 * GIB, "10 GiB increments"),
    ("digitalocean-postgres", "basic-1gb", "limit storage_gb", 10 * GIB, "10 GiB - 30 GiB"),
    ("digitalocean-postgres", "basic-4gb", "limit storage_gb", 60 * GIB, "60 GiB - 120 GiB"),
    ("neon", "", "feature postgres", True, "Services include"),
    ("planetscale-postgres", "", "feature always_on", True, "don't scale to zero, though Postgres"),
    ("render-postgres", PAID, "feature always_on", True, "No idle spin-down"),
    ("render-postgres", "free", "feature always_on", False, "expire 30 days after creation"),
    ("render-postgres", "free", "feature always_on", False, "Render deletes the database"),
    ("render-postgres", "free 0.1c-256mb", "limit vcpu", Decimal("0.1"), "0.1 CPU"),
    ("render-postgres", "0.1c-256mb 1c-4g", "sold_in storage", 5, "1 GB or any multiple of 5"),
    ("render-postgres", "0.1c-256mb 1c-4g", "price storage", ("0.30", 5), "$0.30/GB"),
    ("supabase", "", "feature pgvector", True, "enable the extension"),
    ("supabase", "free", "past transfer_gb", "cutoff", "402 status code"),
    # App hosting
    ("digitalocean-app-platform", "s-1vcpu-0.5gb", "limit transfer_gb", 50 * GIB, "50 GiB"),
    ("digitalocean-app-platform", "s-1vcpu-1gb-fixed", "limit transfer_gb", 100 * GIB, "100 GiB"),
    ("digitalocean-app-platform", "s-1vcpu-2gb", "limit transfer_gb", 200 * GIB, "200 GiB"),
    ("digitalocean-app-platform", "s-2vcpu-4gb", "limit transfer_gb", 250 * GIB, "250 GiB"),
    ("digitalocean-app-platform", "", "price transfer", ("0.02", PER_GIB), GIB_PRICE),
    ("digitalocean-app-platform", "", "feature always_on", True, "To request access"),
    ("fly-io", "", "feature websockets", True, "WebSockets work"),
    ("fly-io", "shared-1x-256mb", "limit vcpu", 1, "single shared vCPU"),
    ("fly-io", "shared-2x-2gb", "limit vcpu", 2, "CPU Cores: 2"),
    ("fly-io", "free-256mb free-512mb", "free_up_to", 5, "$5 of usage every month"),
    ("fly-io", "free-256mb free-512mb", "free_up_to", 5, "billed at standard rates from the first"),
    ("heroku", "", "feature websockets", True, "WebSocket protocol"),
    ("heroku", "eco", "feature background_workers", False, "it also sleeps"),
    ("heroku", "performance-m", "feature always_on", True, "Always on"),
    ("northflank", "", "feature always_on", True, "a container that stays up"),
    ("render", "0.5c-512mb 1c-2g 2c-4g", "feature always_on", True, "any paid compute plan"),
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
