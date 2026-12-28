import asyncio
import socket
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient
from psycopg.types.json import Jsonb
from pydantic import ValidationError

from stack_finder import workflow
from stack_finder.app import app
from stack_finder.auth import identity, internal, signed_in
from stack_finder.db import Conn, migrate
from stack_finder.prices import store, vendors
from stack_finder.sample import demo_report, sample_decisions, sample_report
from stack_finder.shapes import (
    METRICS,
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

from .conftest import A_ID, B_ID, A, ActAs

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
    await _seed(db)
    await db.execute(
        "insert into reports (id, run_id, report) values ('run a', 'run a', %s)",
        [Jsonb(report.model_dump(mode="json"))],
    )
    row = await (await db.execute("select report from reports")).fetchone()
    assert row and Report.model_validate(row[0]) == report


async def _seed(conn: Conn) -> None:
    """One project for A and one for B, and a run for A's."""
    project = sample_report().project.model_dump(mode="json")
    for id, owner in (("project a", A_ID), ("project b", B_ID)):
        await conn.execute(
            "insert into projects (id, project, owner_id) values (%s, %s, %s)",
            [id, Jsonb(project | {"id": id}), owner],
        )
    await conn.execute(
        "insert into runs (id, request, status, owner_id, project_id) "
        "values ('run a', %s, 'done', %s, 'project a')",
        [Jsonb({"project": {"id": "project a"}}), A_ID],
    )
    await conn.commit()


@pytest.mark.parametrize(
    ("write", "why"),
    [
        ("insert into projects (id, project) values ('p', '{}')", "has_an_owner"),
        (
            "insert into projects "
            "values ('project a', jsonb_build_object('id', 'project a'), now(), {b})",
            "projects_pkey",
        ),
        (
            "insert into projects values ('p', jsonb_build_object('id', 'q'), now(), {b})",
            "names_itself",
        ),
        ("insert into projects values ('p', '{}', now(), {b})", "names_itself"),
        ("insert into runs (id, request, status) values ('r', '{}', 'running')", "has_an_owner"),
        (
            "insert into runs (id, request, status, owner_id) values ('r', '{}', 'done', {a})",
            "foreign key",
        ),
        ("{run} values ('r', '{ab}', 'running', {b}, 'project a')", "foreign key"),
        ("{run} values ('r', '{ab}', 'running', {b}, 'nope')", "is_about_its_project"),
        ("{run} values ('r', '{ab}', 'running', {b}, 'project b')", "is_about_its_project"),
        ("insert into reports (id, report) values ('x', '{}')", "belongs_to_its_run"),
        ("insert into reports values ('x', 'run a', '{}')", "belongs_to_its_run"),
        ("update runs set owner_id = {b}, project_id = 'project b'", "never changes"),
        ("update projects set owner_id = {b} where id = 'project a'", "never changes"),
        ("update projects set owner_id = null where id = 'project a'", "never changes"),
        ("delete from runs", "belongs_to_its_run"),  # its report must go first
        ("delete from members", "foreign key"),
    ],
)
async def test_the_database_refuses_what_has_no_owner_or_another_one(
    db: Conn, write: str, why: str
) -> None:
    await _seed(db)
    await db.execute("insert into reports values ('run a', 'run a', '{}')")
    await db.commit()
    run = "insert into runs (id, request, status, owner_id, project_id)"
    for name, value in {
        "{run}": run,
        "{ab}": '{"project": {"id": "project a"}}',
        "{a}": f"'{A_ID}'",
        "{b}": f"'{B_ID}'",
    }.items():
        write = write.replace(name, value)
    with pytest.raises(psycopg.Error, match=why):
        await db.execute(write.encode())


async def test_old_rows_are_kept_as_they_were_and_need_proof_to_get_an_owner(old_url: str) -> None:
    async with await psycopg.AsyncConnection.connect(old_url) as conn:
        await conn.execute("""
            insert into projects (id, project) values ('p', '{"id": "p"}');
            insert into runs (id, request, status) values
                ('cut off', '{"project": {"id": "p"}}', 'running'),
                ('done', '{"project": {"id": "p"}}', 'done');
            insert into spend_limits values ('cut off', 0.5);
            insert into ai_calls (scope, purpose, model, estimate_usd) values
                ('cut off', 'facts', 'm', 0.1);
            insert into run_events values ('cut off', 1, '{}');
            insert into reports values ('done', 'done', '{"a": 1.50}'), ('detached', null, '{}');
        """)
        await conn.commit()

        async def rows() -> list[Any]:
            tables = ("projects", "runs", "spend_limits", "ai_calls", "run_events", "reports")
            found = [
                await (
                    await conn.execute(
                        "select to_jsonb(t) - 'owner_id' - 'project_id' "
                        f"from {name} t order by 1".encode()
                    )
                ).fetchall()
                for name in tables
            ]
            await conn.commit()
            return found

        before = await rows()
        assert await migrate(old_url) == ["0005_ownership.sql"]
        assert await migrate(old_url) == []
        assert await rows() == before
        owners = "select owner_id from projects union all select owner_id from runs"
        assert await (await conn.execute(owners)).fetchall() == [(None,)] * 3
        await conn.execute(
            "insert into members (id, issuer, subject) values (%s, 'i', 'a'), (%s, 'i', 'b')",
            [A_ID, B_ID],
        )
        await conn.commit()

        async def write(query: str, *values: object) -> None:
            async with conn.transaction():
                await conn.execute(query.encode(), values)

        async def refused(why: str, query: str, *values: object) -> None:
            with pytest.raises(psycopg.Error, match=why):
                await write(query, *values)

        own_project = "update projects set owner_id = %s where id = 'p'"
        own_run = "update runs set owner_id = %s, project_id = 'p' where id = %s"
        claim = (
            "insert into legacy_claims (item, id, owner_id, proof, spend_proof, approved_by) "
            "values (%s, %s, %s, 'where it is', %s, 'an operator')"
        )
        await refused("with a proof", own_project, A_ID)
        await refused("has_an_owner", "update runs set status = 'done' where id = 'cut off'")
        await write(claim, "projects", "p", A_ID, None)
        await refused("with a proof", own_project, B_ID)  # the proof was for someone else
        for repair in (
            'project = \'{"id": "p", "name": ""}\'',
            "id = 'q', project = '{\"id\": \"q\"}'",
        ):
            await refused("with a proof", own_project.replace(" where", f", {repair} where"), A_ID)
        await write(own_project, A_ID)
        await refused("with a proof", own_run, A_ID, "done")  # each run needs its own
        await write(claim, "runs", "done", A_ID, None)
        await write(own_run, A_ID, "done")
        await write(claim, "runs", "cut off", A_ID, None)
        await refused("with a proof", own_run, A_ID, "cut off")  # what did it cost?
        for blank in ("", " ", "\t", "\n", " \r\n\t\u00a0"):
            for column in ("proof", "spend_proof", "approved_by"):
                change = f"update legacy_claims set {column} = %s where id = 'cut off'"
                await refused(f"legacy_claims_{column}_check", change, blank)
        await refused("with a proof", own_run, A_ID, "cut off")
        assert await workflow.unfinished_runs(conn) == []
        await write("update legacy_claims set spend_proof = 'the bill' where id = 'cut off'")
        for change in ("status = 'done'", "id = 'r'", "request = request || '{\"size\": 1}'"):
            both = own_run.replace(" where", f", {change} where")
            await refused("with a proof", both, A_ID, "cut off")
        await write(own_run, A_ID, "cut off")
        assert await rows() == before
        assert await workflow.unfinished_runs(conn) == ["cut off"]
        await refused(
            "belongs_to_its_run", "update reports set run_id = 'done' where run_id is null"
        )


def test_every_route_is_closed_unless_it_is_listed_here() -> None:
    def needs(dependant: Any) -> set[Any]:
        return {dependant.call}.union(*(needs(d) for d in dependant.dependencies))

    assert all(isinstance(route, APIRoute) for route in app.routes)  # so no /docs
    routes = {
        f"{method} {route.path}": needs(route.dependant) & {signed_in, internal, identity}
        for route in app.routes
        if isinstance(route, APIRoute)
        for method in route.methods or ()
    }
    open_for_fixed_reports = {"GET /api/reports/{report_id}", "POST /api/decide"}
    assert all(routes.values())
    assert {n for n, guards in routes.items() if guards == {identity}} == open_for_fixed_reports
    assert {n for n, guards in routes.items() if internal in guards} == {"GET /api/unfinished-runs"}


async def test_saying_who_you_are_proves_nothing(
    db: Conn, db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The app as it is deployed: nothing in it is replaced here."""
    assert not app.dependency_overrides
    monkeypatch.setenv("DATABASE_URL", db_url)
    await _seed(db)
    forged = {
        "authorization": f"Bearer {A.subject}",
        "x-stack-user-token": A.subject,
        "x-user-id": A.subject,
        "x-owner-id": str(A_ID),
        "cookie": f"__session={A.subject}",
    }
    who = {"issuer": A.issuer, "subject": A.subject, "owner_id": str(A_ID)}
    size = sample_report().sizes[0].model_dump(mode="json")
    start = {"project_id": "project a", "category": "database", "size": size}
    calls: list[tuple[str, str, dict[str, Any] | None]] = [
        ("GET", "/api/categories", None),
        ("GET", "/api/products", None),
        ("GET", "/api/sizes", None),
        ("GET", "/api/sizes?project_id=project a&category=database", None),
        ("GET", "/api/runs/run a", None),
        ("GET", "/api/reports/run a", None),
        ("GET", "/api/unfinished-runs", None),
        ("POST", "/api/projects", {"kind": "description", "text": "An app"}),
        ("POST", "/api/runs", start),
        ("POST", "/api/runs", start | who),
        ("POST", "/api/decide", {"report_id": "run a", "size": size}),
    ]
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as client:
        for how, url, sent in calls:
            url += ("&" if "?" in url else "?") + "subject=user_a"
            answer = await client.request(how, url, json=sent, headers=forged)
            assert answer.status_code == 401, (how, url, answer.text)
        for id in ("demo", "sample"):
            assert (await client.get(f"/api/reports/{id}", headers=forged)).status_code == 200


async def test_the_demo_needs_no_database_no_ai_and_never_goes_stale(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("DATABASE_URL", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as client:
        report = (await client.get("/api/reports/demo")).json()
        saved, picks = report["decision"], set[str]()
        for size in report["sizes"]:
            body = {"report_id": "demo", "size": size}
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


async def test_api_serves_the_sample(
    db_url: str, monkeypatch: pytest.MonkeyPatch, act_as: ActAs
) -> None:
    monkeypatch.setenv("DATABASE_URL", db_url)
    act_as(A)
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as client:
        report = (await client.get("/api/reports/sample")).json()
        body = {"report_id": "sample", "size": report["sizes"][2]}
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
            "project_id": created.json()["id"],
            "category": "database",
            "size": report["sizes"][0],
        }
        try:
            assert (await client.post("/api/runs", json=run_req)).status_code == 202
        finally:
            await workflow.stop_background_runs()


async def test_a_category_with_no_tools_is_not_offered_and_breaks_nothing(
    db: Conn, db_url: str, monkeypatch: pytest.MonkeyPatch, act_as: ActAs
) -> None:
    monkeypatch.setenv("DATABASE_URL", db_url)
    act_as(A)
    await _seed(db)
    listed = {i: x for i, x in vendors.listings().items() if x.product.category == "database"}
    for module in (vendors, store):
        monkeypatch.setattr(module, "listings", lambda: listed)
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as client:
        assert (await client.get("/api/categories")).json() == ["database"]
        for category in METRICS:
            products = await client.get("/api/products", params={"category": category})
            assert products.status_code == 200
            assert bool(products.json()) == (category == "database")
        size = (await client.get("/api/sizes")).json()[0]
        # The saved report is about databases, so amounts for payments decide nothing.
        usage = {m: size["usage"][m] for m in METRICS["payments"]}
        body = {"report_id": "sample", "size": size | {"usage": usage}}
        assert (await client.post("/api/decide", json=body)).status_code == 422
        run = {"project_id": "project a", "category": "payments", "size": size}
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


def test_tests_are_offline() -> None:
    with pytest.raises(OSError, match="offline"):
        socket.create_connection(("example.com", 443))
