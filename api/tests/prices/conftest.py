"""An invented vendor, and stand-ins for the page reader and the AI. Nothing goes online."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from stack_finder.db import Conn
from stack_finder.prices import cli, job, read, store, vendors
from stack_finder.shapes import (
    AnyFact,
    FactAsk,
    FailureReason,
    MoneyFact,
    NumberFact,
    Page,
    PageRequest,
    PastLimitFact,
    Product,
    QuoteCheck,
    Section,
    YesNoFact,
)

PRICES = "https://acme.example.com/pricing"
DOCS = "https://acme.example.com/docs"

VENDORS = f"""
[rates.EUR]
usd = 1.10
date = 2026-12-01

[[product]]
id = "acme-db"
name = "Acme DB"
vendor = "Acme"
category = "database"
url = "https://acme.example.com"
checked = 2026-12-01T00:00:00Z

[product.sources]
pricing = {{ url = "{PRICES}", covers = "prices" }}
docs = {{ url = "{DOCS}", covers = "docs" }}

[product.features]
session_locks = {{ value = true, from = "docs", quote = "Direct connections keep session locks." }}

[[product.plans]]
id = "small"
name = "Small"
prices = [{{ id = "base", label = "Small", value = 20, from = "pricing", quote = "$20 / month" }}]
limits = [
  {{ metric = "memory_gb", value = 1, from = "pricing", quote = "1 GB of memory" }},
  {{ metric = "storage_gb", value = 10, from = "pricing", quote = "10 GB of storage" }},
]

[[product.plans]]
id = "big"
name = "Big"
[[product.plans.prices]]
id = "base"
label = "Big"
value = 50
currency = "EUR"
from = "pricing"
quote = "€50 / month"
[[product.plans.limits]]
metric = "memory_gb"
value = 4
from = "pricing"
quote = "4 GB of memory"
"""

PRICING = """# Small
$20 / month
1 GB of memory
10 GB of storage
# Big
€50 / month
4 GB of memory
"""


def _squash(text: str) -> str:
    return " ".join(text.split())


def check_quote(quote: str, page: Page, plan_name: str | None) -> QuoteCheck:
    """A simple version of the reader's: the quote is under the plan's own heading."""
    there = [s for s in page.sections if _squash(quote) in _squash(s.text)]
    for section in there:
        if plan_name in (None, section.heading):
            return QuoteCheck(ok=True, section=section.heading)
    return QuoteCheck(ok=False, problem="wrong_plan" if there else "not_on_page")


@dataclass
class Web:
    """What the next run will find online, and what it did."""

    pages: dict[str, str]
    failing: dict[str, FailureReason] = field(default_factory=dict[str, FailureReason])
    answers: dict[str, AnyFact] = field(default_factory=dict[str, AnyFact])
    ai_error: Exception | None = None
    now: datetime = datetime(2026, 12, 2, tzinfo=UTC)
    read: list[str] = field(default_factory=list[str])
    asked: list[FactAsk] = field(default_factory=list[FactAsk])

    def edit(self, old: str, new: str) -> None:
        assert old in self.pages[PRICES]
        self.pages[PRICES] = self.pages[PRICES].replace(old, new)

    async def read_pages(
        self, conn: Conn, requests: list[PageRequest], *, max_age_hours: float = 24
    ) -> list[Page]:
        self.read = [r.url for r in requests]
        return [self._page(r) for r in requests]

    def _page(self, request: PageRequest) -> Page:
        failure = self.failing.get(request.url)
        sections: list[Section] = []
        for part in [] if failure else ("\n" + self.pages[request.url]).split("\n# "):
            heading = part.split("\n")[0] or None
            if part.strip():
                sections.append(Section(heading=heading, text=part))
        return Page(
            url=request.url,
            settings=request.settings,
            status="failed" if failure else "ok",
            failure=failure,
            sections=sections,
            fetched_at=self.now,
        )

    async def set_limit(self, conn: Conn, scope: str, limit_usd: Decimal) -> None:
        assert scope.startswith("prices:") and limit_usd > 0

    async def find_facts(
        self, conn: Conn, scope: str, product: Product, pages: list[Page], asks: list[FactAsk]
    ) -> dict[str, AnyFact]:
        self.asked += asks
        if self.ai_error:
            raise self.ai_error
        kinds = {
            "money": MoneyFact,
            "number": NumberFact,
            "yes_no": YesNoFact,
            "past_limit": PastLimitFact,
        }
        return {
            a.id: self.answers.get(f"{a.plan_name} {a.answer}") or kinds[a.answer](status="unknown")
            for a in asks
        }

    def tomorrow(self) -> None:
        self.now += timedelta(days=1)


@pytest.fixture
def web(monkeypatch: pytest.MonkeyPatch) -> Web:
    rates = "<Cube time='2026-12-02'><Cube currency='USD' rate='1.20'/></Cube>"
    web = Web(
        pages={
            PRICES: PRICING,
            DOCS: "# Connecting\nDirect connections keep session locks.",
            job.RATES_URL: rates,
            cli.JS_PAGE.url: cli.JS_TEXT,
        }
    )
    list_ = vendors.parse(VENDORS)
    for module in (job, store, cli):
        monkeypatch.setattr(module, "listings", lambda: list_)
    for module in (job, cli):
        monkeypatch.setattr(module, "read_pages", web.read_pages)
    for module in (job, read, cli):
        monkeypatch.setattr(module, "check_quote", check_quote)
    monkeypatch.setattr(job.ai, "find_facts", web.find_facts)
    monkeypatch.setattr(job.ai, "set_limit", web.set_limit)
    return web
