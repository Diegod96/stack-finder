"""What the audits of 24 December 2026 found wrong or missing in the price list (docs/accuracy/).

Each fact is checked again on `audit_pages.md`: the few lines we need of the vendors' own pages,
saved that day.
"""

from decimal import Decimal
from unittest.mock import ANY

import pytest

from stack_finder.prices.vendors import listings

from .proof import check_fact, check_note, saved_pages

PAGES = saved_pages("audit_pages.md")
GIB = Decimal("1.073741824")  # GB
PER_GIB = 1 / GIB
TIB = 1024 * GIB
GIB_PRICE = "per GiB"
LAUNCH = "launch-0.25cu launch-0.5cu launch-1cu"
PAID = "0.1c-256mb 0.5c-1g 1c-2g 1c-4g"

# product, its plans (all of them when empty), part of the plan, value, words the quote must hold
CASES: list[tuple[str, str, str, object, str]] = [
    # Databases
    ("aiven-postgres", "free developer hobbyist", "past storage_gb", "cutoff", "stops further"),
    ("aiven-postgres", "startup-4", "past storage_gb", "pay_as_you_go", "pay only for extra"),
    ("aiven-postgres", "developer", "good_to_know 0", True, "| Developer | 15 |"),
    ("aiven-postgres", "free", "good_to_know 0", True, "| Free | 20 |"),
    ("aiven-postgres", "hobbyist", "good_to_know 0", True, "| Hobbyist | 25 |"),
    ("aiven-postgres", "free developer hobbyist", "good_to_know 0", True, "reserves three"),
    ("aiven-postgres", "free developer hobbyist", "good_to_know 0", True, "subtract six"),
    ("aiven-postgres", "free", "feature always_on", False, "Power off free services"),
    ("aiven-postgres", "developer", "feature always_on", True, "not automatically powered off"),
    ("aiven-postgres", "startup-4", "feature always_on", True, "of at least 99.99%"),
    ("aiven-postgres", "startup-4", "feature always_on", True, "Startup, Business and Premium"),
    ("aiven-postgres", "startup-4", "feature always_on", True, "Power off free services"),
    ("aiven-postgres", "hobbyist", "feature backups", True, "Single backup only"),
    ("aiven-postgres", "developer", "feature backups", True, "recovery | Single backup only"),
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
    ("cockroachdb", "standard-2vcpu", "price compute", ("0.092", 2), "$0.092 per vCPU-hour"),
    ("cockroachdb", "", "limit vcpu", 2, '"provisioned_virtual_cpus":"2"'),
    ("cockroachdb", "standard-2vcpu", "price storage", ("0.32", PER_GIB), "$/GiB-month"),
    ("cockroachdb", "", "price transfer", ("0.09216", PER_GIB), "internet, per GiB"),
    ("cockroachdb", "", "up_to transfer", 10 * TIB, "First 10 TiB"),
    ("cockroachdb", "", "price transfer-10t", ("0.08704", PER_GIB), "Next 40 TiB"),
    ("cockroachdb", "", "above transfer-10t", 10 * TIB, "First 10 TiB"),
    ("cockroachdb", "", "up_to transfer-10t", 50 * TIB, "Next 40 TiB"),
    ("cockroachdb", "", "price transfer-50t", ("0.07168", PER_GIB), "Next 100 TiB"),
    ("cockroachdb", "", "up_to transfer-50t", 150 * TIB, "Next 100 TiB"),
    ("cockroachdb", "", "price transfer-150t", ("0.0512", PER_GIB), "Over 150 TiB"),
    ("cockroachdb", "", "above transfer-150t", 150 * TIB, "Over 150 TiB"),
    ("digitalocean-postgres", "basic-1gb", "feature us_region", True, "a single 1 GB node"),
    ("digitalocean-postgres", "basic-1gb", "feature us_region", True, "--region nyc1 --size"),
    ("digitalocean-postgres", "basic-2gb", "feature us_region", True, '"db-s-1vcpu-2gb" region'),
    ("digitalocean-postgres", "basic-4gb", "feature us_region", True, '"db-s-2vcpu-4gb"'),
    ("digitalocean-postgres", "", "price storage", ("0.215", 10), GIB_PRICE),
    ("digitalocean-postgres", "", "sold_in storage", 10 * GIB, "10 GiB increments"),
    ("digitalocean-postgres", "basic-1gb", "limit storage_gb", 10 * GIB, "10 GiB - 30 GiB"),
    ("digitalocean-postgres", "basic-4gb", "limit storage_gb", 60 * GIB, "60 GiB - 120 GiB"),
    ("neon", "", "feature postgres", True, "Services include"),
    ("neon", LAUNCH, "feature always_on", True, "maintain an always-active compute"),
    ("planetscale-postgres", "ps-5", "feature eu_region", True, "Dublin"),
    ("planetscale-postgres", "ps-10 ps-20 ps-40", "feature eu_region", False, "us-east-1"),
    ("planetscale-postgres", "ps-5-eu", "feature eu_region", True, "Dublin"),
    ("planetscale-postgres", "ps-5-eu", "price base", ("5", 1), "PS-5 | arm64"),
    ("planetscale-postgres", "ps-5-eu", "price storage", ("0.138", 1), '"rate"'),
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
    ("fly-io", "free-256mb-eu free-512mb-eu", "feature us_region", False, "Frankfurt"),
    ("fly-io", "free-256mb-eu", "price machine", ("2.53", 1), "Frankfurt"),
    ("fly-io", "free-512mb-eu", "price machine", ("3.69", Decimal("1.154")), "| 1.154 |"),
    ("fly-io", "free-256mb-eu free-512mb-eu", "free_up_to", 5, "you get $5 of usage"),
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
    ("linode", "", "price transfer", ("0.005", PER_GIB), "Egress overage costs = US$0.005 per GB"),
    ("linode", "", "price transfer", ("0.005", PER_GIB), "Linode 192 GB"),  # the shared plans
    ("linode", "", "past transfer_gb", "pay_as_you_go", "adds to your transfer pool, in GB"),
    ("linode", "", "past transfer_gb", "pay_as_you_go", "in GB, past your monthly quota"),
    ("linode", "", "past transfer_gb", "pay_as_you_go", "gibibytes (GiB)"),
    ("vultr", "vc2-1c-0.5gb", "price base", ("3.5", 1), "vc2-1c-0.5gb"),
    ("vultr", "vc2-1c-0.5gb", "limit transfer_gb", 2560, '"free_bandwidth_credits": 2048'),
    ("vultr", "vc2-1c-1gb", "limit transfer_gb", 3072, "2 TB allotment of free"),
    ("vultr", "vc2-1c-2gb", "limit transfer_gb", 4096, "2 TB allotment of free"),
    ("vultr", "vc2-2c-4gb", "limit transfer_gb", 5120, "total of your free bandwidth"),
    ("vultr", "vc2-1c-0.5gb", "feature eu_region", False, '["ewr"]'),
    ("vultr", "vc2-1c-0.5gb", "good_to_know 0", True, "early development and testing"),
    ("vultr", "vc2-1c-0.5gb", "good_to_know 1", True, "New Jersey"),
    ("vultr", "", "feature docker", True, "Docker Community Edition"),
    ("vultr", "", "past storage_gb", "cutoff", "disk space is full"),
    # A quote must say it by itself: what happens past a limit, and where this plan is sold
    ("aiven-postgres", "", "feature session_locks", True, "until explicitly released"),
    ("aiven-postgres", "", "feature session_locks", True, "runs unmodified open source"),
    ("aiven-postgres", "", "feature session_locks", True, "requires a startup plan or higher"),
    ("aiven-postgres", "", "feature listen_notify", True, "registers the current session"),
    ("aiven-postgres", "", "feature listen_notify", True, "one process per connection"),
    ("aiven-postgres", "developer", "good_to_know 0", True, "limit set to `20`"),
    ("cockroachdb", "standard-2vcpu", "feature eu_region", False, "Ireland (eu-west-1) | $0.168"),
    ("neon", "", "feature eu_region", True, "in any region listed above"),
    ("planetscale-postgres", "", "past transfer_gb", "pay_as_you_go", "is charged based on"),
    ("planetscale-postgres", "ps-5", "feature us_region", True, "| PS-5 |"),
    ("planetscale-postgres", "ps-40", "feature us_region", True, "| PS-40 |"),
    ("planetscale-postgres", "ps-40", "feature eu_region", False, "| $31 |"),
    ("planetscale-postgres", "ps-40-eu", "feature eu_region", True, "| PS-40 |"),
    ("render-postgres", "free", "past storage_gb", "pause", "automatically suspends"),
    ("render-postgres", "", "feature eu_region", True, "any of the following regions"),
    ("supabase", "pro-micro", "past storage_gb", "pay_as_you_go", "Spend caps are on by default"),
    ("supabase", "", "feature eu_region", True, "deployed to one primary region"),
    ("fly-io", "shared-2x-512mb", "feature eu_region", False, "fra | 1.154"),
    ("heroku", "basic", "feature background_workers", True, "one dyno running per process type"),
    ("heroku", "standard-2x", "feature always_on", True, "Always on"),
    ("heroku", "performance-m", "feature background_workers", True, "Unlimited background"),
    ("heroku", "performance-m", "good_to_know 0", True, "established payment history"),
    ("heroku", "", "feature eu_region", True, "US and EU"),
    ("northflank", "", "feature eu_region", True, "to a specific region"),
    ("railway", "hobby", "feature eu_region", True, "Global regions Deploy with Hobby"),
    ("railway", "pro", "feature eu_region", True, "global regions Deploy with Pro"),
    ("render", "0.5c-512mb", "feature background_workers", True, "`0.5c-512mb`"),
    ("hetzner-cloud", "", "feature eu_region", True, "eu-central HEL1"),
    ("lightsail", "", "feature eu_region", True, "available in the following Regions"),
    ("linode", "nanode-1gb", "feature eu_region", True, '"plan": "g6-nanode-1"'),
    ("linode", "linode-4gb", "feature us_region", True, '"plan": "g6-standard-2"'),
    ("vultr", "vc2-1c-0.5gb", "feature us_region", True, '"id":"vc2-1c-0.5gb"'),
    ("vultr", "vc2-1c-1gb", "feature eu_region", True, '"id":"vc2-1c-1gb"'),
    ("vultr", "vc2-2c-4gb", "feature eu_region", True, '"id":"vc2-2c-4gb"'),
]


@pytest.mark.parametrize(("product", "plans", "where", "value", "words"), CASES)
def test_audited_facts_are_right_and_proven(
    product: str, plans: str, where: str, value: object, words: str
) -> None:
    check_fact(PAGES, product, plans, where, value, words)


@pytest.mark.parametrize(("plan", "usable"), [("free", 14), ("developer", 9), ("hobbyist", 19)])
def test_aiven_says_how_many_connections_an_app_can_use(plan: str, usable: int) -> None:
    """What the plan allows, less the six that Aiven may keep for itself. It is no promise."""
    for note, words in (
        (f"Plan for at most {usable} connections", "for a total of six"),
        ("may use more", "can also use non-reserved connections"),
        ("an upper limit, not a guarantee", "an upper limit, not a guarantee"),
    ):
        check_note(PAGES, "aiven-postgres", plan, "good_to_know 0", note, words)


@pytest.mark.parametrize(
    ("plans", "where", "note", "words"),
    [
        ("", "feature session_locks", "name neither", "runs unmodified open source"),
        ("", "feature listen_notify", "name neither", "runs unmodified open source"),
        ("startup-4", "feature always_on", "planned maintenance", "Periodic Maintenance Updates"),
        ("startup-4", "feature always_on", "urgent fixes", "Critical Bug fixes"),
    ],
)
def test_aiven_notes_say_what_we_worked_out(plans: str, where: str, note: str, words: str) -> None:
    for said in ("We worked it out", note):
        check_note(PAGES, "aiven-postgres", plans, where, said, words)


def test_what_the_pages_do_not_say_of_one_plan_is_unknown() -> None:
    """DigitalOcean's page gives regions for a group of sizes, and says not all are everywhere."""
    unknown = {
        (plan.id, name)
        for tool in ("digitalocean-postgres", "aiven-postgres")
        for plan in listings()[tool].product.plans
        for name, fact in plan.features.items()
        if name in ("us_region", "eu_region", "always_on") and fact.value is None and fact.note
    }
    assert unknown == {
        ("digitalocean-postgres/basic-1gb", "eu_region"),
        ("digitalocean-postgres/basic-2gb", "eu_region"),
        ("digitalocean-postgres/basic-4gb", "eu_region"),
        ("aiven-postgres/hobbyist", "always_on"),
        ("aiven-postgres/free", "us_region"),  # "Europe or North America"
        ("aiven-postgres/developer", "us_region"),
    }


def test_a_smaller_first_step_is_kept() -> None:
    plans = [p for p in listings()["render-postgres"].product.plans if not p.is_free]
    assert [p.smallest_step for x in plans for p in x.prices if p.sold_in] == [1] * len(plans)
