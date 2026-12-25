import asyncio
import socket
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from psycopg.types.json import Jsonb
from pydantic import ValidationError

from stack_finder import workflow
from stack_finder.app import app
from stack_finder.db import Conn, migrate
from stack_finder.prices import store, vendors
from stack_finder.sample import demo_report, sample_decisions, sample_report
from stack_finder.shapes import (
    METRICS,
    DecisionInputs,
    Estimate,
    Evidence,
    Fact,
    Flip,
    Metric,
    Money,
    MoneyFact,
    NumberFact,
    Page,
    Plan,
    Price,
    Product,
    ReaderSettings,
    Report,
    Section,
    Size,
)

SAMPLE_PROJECT = Path(__file__).parent / "fixtures" / "sample-project"
QUOTE = Evidence(
    quote="$5", url="https://a.example.com", section="Pro", checked_at=datetime.now(UTC)
)


@pytest.mark.parametrize(
    "bad",
    [
        {"status": "verified", "value": 5},
        {"status": "verified", "evidence": [QUOTE]},
        {"status": "unknown", "value": 0},
        {"status": "failed", "value": 0, "failure": "blocked"},
        {"status": "failed"},
        {"status": "conflict", "evidence": [QUOTE]},
    ],
)
def test_a_fact_cannot_be_a_guess(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Fact[int](**bad)


def test_other_currencies_keep_an_exact_rate() -> None:
    small, rate, today = Decimal("0.004"), Decimal("1.17"), datetime.now(UTC).date()
    Money(amount=small, currency="EUR", usd=None)
    Money(amount=small, currency="EUR", usd=small * rate, usd_rate=rate, usd_rate_date=today)
    with pytest.raises(ValidationError):
        Money(amount=small, currency="EUR", usd=Decimal(0), usd_rate=rate, usd_rate_date=today)
    with pytest.raises(ValidationError):
        Money(amount=small, currency="EUR", usd=small * rate)


@pytest.mark.parametrize(
    ("step", "smallest", "good"),
    [("5", "1", True), ("5", None, True), (None, "1", True), ("0", None, False), ("5", "5", False)],
)
def test_storage_sold_in_steps(step: str | None, smallest: str | None, good: bool) -> None:
    sold_in = (
        NumberFact(status="verified", value=Decimal(step), evidence=[QUOTE])
        if step
        else NumberFact(status="unknown")
    )
    values: dict[str, Any] = {
        "id": "disk",
        "label": "Disk",
        "kind": "usage",
        "metric": "storage_gb",
        "price": MoneyFact(status="unknown"),
        "sold_in": sold_in,
        "smallest_step": smallest,
    }
    if good:
        Price(**values)
    else:
        with pytest.raises(ValidationError):
            Price(**values)


def test_a_plan_has_a_real_price() -> None:
    plan = sample_report().products[0].plans[1].model_dump()
    credit = plan["prices"][0] | {"id": "credit", "kind": "credit"}
    for prices in (
        [],
        [credit],
        [*plan["prices"], credit | {"offsets": "nope"}],
        [*plan["prices"], credit | {"id": "base"}],
    ):
        with pytest.raises(ValidationError):
            Plan.model_validate(plan | {"prices": prices})
    Plan.model_validate(plan | {"prices": [*plan["prices"], credit | {"offsets": "base"}]})


def test_flip_supports_tie_and_rejects_inconsistent_tie() -> None:
    Flip(
        metric="storage_gb",
        from_value=Decimal("8"),
        to_value=Decimal("12.01"),
        new_pick=None,
        tied=["birch/pro", "cedar/pro"],
        sentence="At 12.01 GB of storage, Birch Pro and Cedar Pro tie for first.",
    )
    with pytest.raises(ValidationError):
        Flip(
            metric="storage_gb",
            from_value=Decimal("8"),
            to_value=Decimal("12.01"),
            new_pick="birch/pro",
            tied=["birch/pro", "cedar/pro"],
            sentence="bad",
        )
    with pytest.raises(ValidationError):
        Flip(
            metric="storage_gb",
            from_value=Decimal("8"),
            to_value=Decimal("12.01"),
            new_pick=None,
            tied=["birch/pro"],
            sentence="bad",
        )


def test_an_empty_page_did_not_load() -> None:
    with pytest.raises(ValidationError):
        Page(
            url="https://a.example.com",
            settings=ReaderSettings(),
            status="ok",
            sections=[Section(heading=None, text=" ")],
            fetched_at=datetime.now(UTC),
        )


def test_sample_survives_json_exactly() -> None:
    report = sample_report()
    assert Report.model_validate_json(report.model_dump_json()) == report


def test_product_logos_are_optional_local_assets() -> None:
    product = sample_report().products[0]
    assert product.logo_url is None
    data = product.model_dump(exclude={"logo_url"})
    assert Product.model_validate(data) == product
    logo = f"/logos/{product.id}.png"
    assert Product.model_validate(data | {"logo_url": logo}).logo_url == logo
    for url in ("https://example.com/logo.png", "//example.com/logo.png", "/logos/../x.png"):
        with pytest.raises(ValidationError):
            Product.model_validate(data | {"logo_url": url})


def test_sample_is_consistent() -> None:
    report = sample_report()
    plan_ids = {plan.id for product in report.products for plan in product.plans}
    need_ids = {n.id for n in report.project.needs if "database" in n.categories}
    for decision in sample_decisions().values():
        assert {r.plan_id for r in decision.results} == plan_ids
        for result in decision.results:
            assert {c.need_id for c in result.checks} == need_ids
    for need in report.project.needs:
        for ref in need.evidence:
            line = (SAMPLE_PROJECT / ref.path).read_text().splitlines()[ref.line - 1]
            assert line.strip() == ref.snippet


async def test_database_holds_shapes(db: Conn, db_url: str) -> None:
    assert await migrate(db_url) == []
    report = sample_report()
    await db.execute(
        "insert into reports (id, report) values (%s, %s)",
        [report.id, Jsonb(report.model_dump(mode="json"))],
    )
    row = await (await db.execute("select report from reports")).fetchone()
    assert row and Report.model_validate(row[0]) == report


async def test_the_demo_needs_no_database_no_ai_and_never_goes_stale(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("DATABASE_URL", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as client:
        report = (await client.get("/api/reports/demo")).json()
        saved, picks = report["decision"], set[str]()
        for size in report["sizes"]:
            body = {"report_id": "demo", "inputs": saved["inputs"] | {"size": size}}
            decision = (await client.post("/api/decide", json=body)).json()
            picks.add(decision["pick"])
            assert not any(r["price_warning"] for r in decision["results"])
            if size == saved["inputs"]["size"]:
                assert decision == saved
    assert report["recorded"] and report["research_cost_usd"] > 0
    assert len(picks) > 1


def test_the_demo_shows_a_plan_ruled_out_by_the_lock_with_both_proofs() -> None:
    report = demo_report()
    decision = report.decision
    lock = next(n for n in decision.inputs.needs if n.id == "session-locks")
    assert lock.level == "must" and lock.evidence
    failed = [
        c for r in decision.results for c in r.checks if c.need_id == lock.id and c.status == "fail"
    ]
    assert failed and all(c.evidence for c in failed)


async def test_api_serves_the_sample(db_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", db_url)
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as client:
        report = (await client.get("/api/reports/sample")).json()
        inputs = report["decision"]["inputs"] | {"size": report["sizes"][2]}
        body = {"report_id": "sample", "inputs": inputs}
        decision = await client.post("/api/decide", json=body)
        assert decision.status_code == 200
        assert decision.json()["pick"] == "juniper-postgres/pro-2gb"
        assert (await client.get("/api/reports/nope")).status_code == 404

        products = await client.get("/api/products")
        assert products.status_code == 200
        assert len(products.json()) >= 15
        dbs = await client.get("/api/products", params={"category": "database"})
        assert dbs.status_code == 200 and all(p["category"] == "database" for p in dbs.json())

        created = await client.post(
            "/api/projects",
            json={"kind": "description", "text": "A Postgres app with pg_advisory_lock"},
        )
        assert created.status_code == 200 and created.json()["needs"]
        bad = await client.post(
            "/api/projects",
            json={"kind": "site", "text": "http://127.0.0.1/secret"},
        )
        assert bad.status_code == 422

        run_req = {
            "project": report["project"],
            "category": "database",
            "size": report["sizes"][0],
        }
        try:
            assert (await client.post("/api/runs", json=run_req)).status_code == 202
        finally:
            await workflow.stop_background_runs()


async def test_a_category_with_no_tools_is_not_offered_and_breaks_nothing(
    db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", db_url)
    listed = {i: x for i, x in vendors.listings().items() if x.product.category == "database"}
    for module in (vendors, store):
        monkeypatch.setattr(module, "listings", lambda: listed)
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as client:
        assert (await client.get("/api/categories")).json() == ["database"]
        report = (await client.get("/api/reports/sample")).json()
        for category in METRICS:
            products = await client.get("/api/products", params={"category": category})
            assert products.status_code == 200
            assert bool(products.json()) == (category == "database")
        size = (await client.get("/api/sizes")).json()[0]
        # The saved report has no amounts for payments, so there is nothing to decide with.
        body = {
            "report_id": "sample",
            "inputs": {"category": "payments", "needs": [], "size": size},
        }
        assert (await client.post("/api/decide", json=body)).status_code == 422
        run = {"project": report["project"], "category": "payments", "size": size}
        got: dict[str, Any] = {}
        try:
            created = await client.post("/api/runs", json=run)
            assert created.status_code == 202
            for _ in range(200):
                got = (await client.get(f"/api/runs/{created.json()['id']}")).json()
                if got["status"] != "running":
                    break
                await asyncio.sleep(0.05)
        finally:
            await workflow.stop_background_runs()
        assert got["status"] == "failed" and "no" in got["error"].lower() and got["cost_usd"] == 0


def test_a_size_needs_the_amounts_of_one_category() -> None:
    old: dict[Metric, Estimate] = {
        m: Estimate(low=Decimal(1), value=Decimal(1), high=Decimal(1)) for m in METRICS["database"]
    }
    size = Size(name="demo", label="Demo", usage=old)
    assert [c for c in METRICS if size.covers(c)] == ["database", "app_hosting", "server"]
    with pytest.raises(ValidationError):
        Size(name="demo", label="Demo", usage={"memory_gb": size.usage["memory_gb"]})
    with pytest.raises(ValidationError):
        DecisionInputs(category="email", needs=[], size=size)


def test_tests_are_offline() -> None:
    with pytest.raises(OSError, match="offline"):
        socket.create_connection(("example.com", 443))
