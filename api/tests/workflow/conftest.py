"""Three invented databases, and stand-ins for the page reader, the price job and the AI."""

import asyncio
from collections import Counter
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

from stack_finder import ai, prices, reader, stories, workflow
from stack_finder.ai import spending
from stack_finder.db import Conn
from stack_finder.shapes import (
    AnyFact,
    Category,
    Decision,
    Evidence,
    Explanation,
    FactAsk,
    FeatureTest,
    Limit,
    Money,
    MoneyFact,
    Need,
    NumberFact,
    Page,
    PageRequest,
    PastLimitFact,
    Plan,
    Price,
    Product,
    Project,
    ProjectSource,
    Run,
    RunRequest,
    Section,
    Source,
    SpendLimitReached,
    Story,
    YesNoFact,
)
from stack_finder.sizes import SIZES

from ..people import A_ID

COST = Decimal("0.01")
# Its own id, the id and the project inside it. Each names the run "r" of the project "p1", but the
# three do not agree.
OLD_REPORTS = [
    ("other", "r", "p1"),
    ("other", "other", "p1"),
    ("r", "other", "p1"),
    ("r", "r", "p2"),
]


def proof(url: str = "https://example.com") -> list[Evidence]:
    return [Evidence(quote="a quote", url=url, section=None, checked_at=datetime.now(UTC))]


def yes() -> YesNoFact:
    return YesNoFact(status="verified", value=True, evidence=proof())


def product(id: str, usd: int) -> Product:
    """One plan with a known bill. Whether it is Postgres is not on the price list."""
    amount = Decimal(usd)
    limits = [
        Limit(
            metric=metric,
            value=NumberFact(status="verified", value=Decimal(1000), evidence=proof()),
            past_limit=PastLimitFact(status="verified", value="cutoff", evidence=proof()),
        )
        for metric in ("storage_gb", "transfer_gb")
    ]
    price = MoneyFact(
        status="verified",
        value=Money(amount=amount, currency="USD", usd=amount),
        evidence=proof(),
    )
    return Product(
        id=id,
        name=id.title(),
        vendor=id.title(),
        category="database",
        url=f"https://{id}.example.com",
        sources=[Source(url=f"https://{id}.example.com/docs", kind="page", covers="docs")],
        plans=[
            Plan(
                id=f"{id}/small",
                name="Small",
                prices=[Price(id="base", label="Small", kind="fixed", price=price)],
                limits=limits,
                prices_checked_at=datetime.now(UTC),
            )
        ],
    )


def request(*, product_ids: list[str] | None = None) -> RunRequest:
    need = Need(
        id="postgres",
        label="Postgres",
        categories=["database"],
        test=FeatureTest(feature="postgres"),
        level="must",
        source="person",
        why="You said so.",
    )
    project = Project(
        id="p1",
        source=ProjectSource(kind="description", text="An app"),
        name="App",
        summary="An app",
        needs=[need],
        read_at=datetime.now(UTC),
    )
    return RunRequest(project=project, category="database", size=SIZES[1], product_ids=product_ids)


def body(request: RunRequest) -> dict[str, Any]:
    """What the page sends to start this run."""
    sent = request.model_dump(mode="json", exclude={"project"})
    return sent | {"project_id": request.project.id}


class World:
    """What the run will find, and what it did."""

    def __init__(self) -> None:
        self.products = [product("alpha", 20), product("beta", 10), product("gamma", 15)]
        self.asked: Counter[str] = Counter()
        self.asks: list[FactAsk] = []
        self.refreshed: list[list[str]] = []
        self.refresh_error: Exception | None = None
        self.explain_error: Exception | None = None
        self.explained = 0
        self.facts_error: Exception | None = None
        self.hang_on: set[str] = set()
        self.over_limit: set[str] = set()
        self.slow_pages: dict[str, asyncio.Event] = {}  # by product id, read when it is set
        self.stories: list[Story] = []
        self.stories_error: Exception | None = None
        self.hanging = asyncio.Event()
        self.pages_read = 0
        self.stories_read = 0

    def untouched(self) -> bool:
        """Nothing outside was read or paid for."""
        calls = (self.asked, self.explained, self.refreshed, self.pages_read, self.stories_read)
        return not any(calls)

    async def _spend(self, conn: Conn, scope: str, purpose: str) -> None:
        """The real spending code, so limits and costs are real."""
        call = await spending.set_aside(conn, scope, purpose, "fake", COST)
        await spending.record_cost(conn, call, COST)

    async def list_products(self, conn: Conn, category: Category | None = None) -> list[Product]:
        return [p.model_copy(deep=True) for p in self.products if category in (None, p.category)]

    async def refresh(self, conn: Conn, product_ids: list[str] | None = None) -> None:
        self.refreshed.append(sorted(product_ids or []))
        if self.refresh_error:
            raise self.refresh_error
        for p in self.products:
            if p.id in (product_ids or []):
                p.plans[0].prices_checked_at = datetime.now(UTC)

    async def read_pages(
        self, conn: Conn, requests: list[PageRequest], *, max_age_hours: float = 24
    ) -> list[Page]:
        self.pages_read += 1
        for id, ready in self.slow_pages.items():
            if any(f"//{id}." in r.url for r in requests):
                await ready.wait()
        return [
            Page(
                url=r.url,
                settings=r.settings,
                status="ok",
                sections=[Section(heading=None, text="a quote")],
                fetched_at=datetime.now(UTC),
            )
            for r in requests
        ]

    async def find_facts(
        self, conn: Conn, scope: str, product: Product, pages: list[Page], asks: list[FactAsk]
    ) -> dict[str, AnyFact]:
        self.asked[product.id] += 1
        self.asks += asks
        if product.id in self.hang_on:
            self.hanging.set()
            await asyncio.Event().wait()
        if product.id in self.over_limit:
            raise limit_error()
        if self.facts_error:
            raise self.facts_error
        await self._spend(conn, scope, f"facts:{product.id}")
        return {a.id: yes() for a in asks}

    async def explain(
        self, conn: Conn, scope: str, project: Project, products: list[Product], decision: Decision
    ) -> Explanation:
        self.explained += 1
        if self.explain_error:
            raise self.explain_error
        await self._spend(conn, scope, "explain")
        return Explanation(why="It is the cheapest.", setup_tip="Use a pool.")

    async def fetch_stories(self, conn: Conn, products: list[Product]) -> stories.FoundStories:
        self.stories_read += 1
        if self.stories_error:
            raise self.stories_error
        return stories.FoundStories(list(self.stories), ["gamma"])

    def replace(self, patch: pytest.MonkeyPatch) -> None:
        patch.setattr(prices, "list_products", self.list_products)
        patch.setattr(prices, "refresh", self.refresh)
        patch.setattr(reader, "read_pages", self.read_pages)
        patch.setattr(ai, "find_facts", self.find_facts)
        patch.setattr(ai, "explain", self.explain)
        patch.setattr(stories, "fetch_stories", self.fetch_stories)


@pytest.fixture
async def world(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[World]:
    world = World()
    world.replace(monkeypatch)
    yield world
    await workflow.stop_background_runs()


async def finished(conn: Conn, run_id: str) -> Run:
    async with asyncio.timeout(20):
        while True:
            run = await workflow.get_run(conn, run_id, A_ID)
            await conn.commit()
            assert run
            if run.status != "running":
                return run
            await asyncio.sleep(0.02)


def two_days_ago() -> datetime:
    return datetime.now(UTC) - timedelta(days=2)


def limit_error() -> SpendLimitReached:
    return SpendLimitReached("no money left")
