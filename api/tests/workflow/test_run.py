import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock, patch

import psycopg
import pytest
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.types.json import Jsonb

from stack_finder import prices, projects, workflow
from stack_finder.ai import AIError
from stack_finder.app import app
from stack_finder.db import Conn, migrate
from stack_finder.sample import sample_report
from stack_finder.shapes import (
    BudgetTest,
    CodeRef,
    MemoryAsk,
    MoneyFact,
    Need,
    NumberFact,
    PastLimitFact,
    Story,
    YesNoFact,
)
from stack_finder.workflow import runs, steps
from stack_finder.workflow.missing import Missing, with_found

from ..conftest import save_project, start
from ..people import A_ID, C_ID, STRANGER, A, B, C, acting_as, headers
from .conftest import (
    COST,
    World,
    body,
    finished,
    limit_error,
    product,
    proof,
    request,
    two_days_ago,
    yes,
)


@pytest.mark.parametrize("status", ["running", "failed", "stopped_at_limit", "done"])
async def test_only_done_runs_look_up_a_report(db: Conn, status: str) -> None:
    await save_project(db, request().project)
    await db.execute(
        "insert into runs (id, request, status, owner_id, project_id) "
        "values ('r', %s, %s, %s, 'p1')",
        [Jsonb(request().model_dump(mode="json")), status, A_ID],
    )
    await db.execute("insert into spend_limits (scope, limit_usd) values ('r', 0.50)")
    with patch.object(db, "execute", wraps=db.execute) as execute:
        run = await workflow.get_run(db, "r", A_ID)

    assert run and run.status == status and run.report is None
    reads = [call for call in execute.await_args_list if "from reports" in call.args[0].lower()]
    assert len(reads) == (1 if status == "done" else 0)


async def test_a_whole_run_over_http(
    db: Conn, db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", db_url)
    await save_project(db, request().project)
    async with acting_as(A) as client:
        created = await client.post("/api/runs", json=body(request()))
        assert created.status_code == 202
        first = created.json()
        assert first["status"] == "running" and first["limit_usd"] == 0.5
        run = await finished(db, first["id"])
        assert (await client.get(f"/api/runs/{run.id}")).json() == run.model_dump(mode="json")
        report = (await client.get(f"/api/reports/{run.id}")).json()

    assert run.status == "done" and run.error is None and run.report
    assert report == run.report.model_dump(mode="json")
    assert run.report.decision.pick == "beta/small"
    assert run.report.decision.runner_up == "gamma/small"
    assert run.report.explanation and not run.report.recorded
    assert all(p.plans[0].features["postgres"].value for p in run.report.products)
    # Three tools and the explanation.
    assert run.report.research_cost_usd == run.cost_usd == 4 * COST

    assert [e.seq for e in run.events] == [*range(1, len(run.events) + 1)]
    steps = list(dict.fromkeys(e.step for e in run.events))
    assert steps == ["first_tool", "other_tools", "rechecking", "deciding", "explaining"]
    costs = [e.cost_usd for e in run.events]
    assert costs == sorted(costs) and costs[-1] == run.cost_usd
    assert [e for e in run.events if e.step == "first_tool"][-1].cost_usd == COST
    assert {a.question for a in world.asks} == {"Does the Small plan support Postgres?"}


async def test_the_memory_a_project_asks_for_is_one_step_away(
    db: Conn, db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", db_url)
    line = CodeRef(path="chart/values.yaml", line=8, snippet="memory: 3Gi", url="https://a.com")
    project = request().project
    project.memory = [MemoryAsk(gb=Decimal(3), evidence=line)] * 2
    await save_project(db, project)
    for p in world.products:
        p.category = "server"
    async with acting_as(A) as client:
        asked = {"project_id": "p1", "category": "server"}
        sizes = (await client.get("/api/sizes", params=asked)).json()
        guesses = (await client.get("/api/sizes")).json()
        assert [s["usage"]["memory_gb"]["value"] for s in sizes] == [6, 6, 6]
        assert [s["usage"]["memory_gb"]["value"] for s in guesses] == [0.25, 0.5, 2]
        for wrong, status in (({"category": "server"}, 422), (asked | {"project_id": "x"}, 404)):
            assert (await client.get("/api/sizes", params=wrong)).status_code == status

        # The report starts from the same amounts, but what a person typed is what counts.
        typed = {"value": 1, "low": 1, "high": 1}
        size = sizes[1] | {"usage": sizes[1]["usage"] | {"memory_gb": typed}}
        sent = {"project_id": project.id, "category": "server", "size": size}
        run = await finished(db, (await client.post("/api/runs", json=sent)).json()["id"])
    assert run.report, run.error
    assert [s.usage["memory_gb"].value for s in run.report.sizes] == [6, 6, 6]
    assert run.report.decision.inputs.size.usage["memory_gb"].value == 1


async def test_known_facts_cost_nothing(db: Conn, db_url: str, world: World) -> None:
    for p in world.products:
        p.plans[0].features["postgres"] = yes()
    run = await start(db, request(), db_url=db_url)
    run = await finished(db, run.id)
    assert run.status == "done" and not world.asked
    assert run.events[0].step == "first_tool" and run.events[0].cost_usd == 0
    assert run.cost_usd == COST  # only the explanation


async def test_a_run_continues_where_it_stopped(db: Conn, db_url: str, world: World) -> None:
    world.hang_on = {"beta"}
    started = await start(db, request(), db_url=db_url)
    async with asyncio.timeout(20):
        await world.hanging.wait()
        await _saved(db, "gamma/small")
    await workflow.stop_background_runs()
    stopped = await workflow.get_run(db, started.id, A_ID)
    await db.commit()
    assert stopped and stopped.status == "running" and stopped.report is None

    world.hang_on = set()
    assert await workflow.resume_unfinished_runs(db_url) == [started.id]
    assert await workflow.resume_unfinished_runs(db_url) == [started.id]  # already on its way
    assert [t.get_name() for t in asyncio.all_tasks()].count(f"run {started.id}") == 1
    run = await finished(db, started.id)
    assert run.status == "done" and run.report
    assert run.report.decision.pick == "beta/small"
    # Tools that were done are not checked or paid for again, only the one that was cut off.
    assert world.asked == {"alpha": 1, "beta": 2, "gamma": 1}
    assert run.cost_usd == 4 * COST
    assert len({(e.step, e.message, e.product_id) for e in run.events}) == len(run.events)
    count = await (await db.execute("select count(*) from reports")).fetchone()
    assert count == (1,)
    assert await workflow.resume_unfinished_runs(db_url) == []


async def test_a_run_continues_when_a_step_is_saved_but_not_its_checkpoint(
    db: Conn, db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    real, cut_off = AsyncPostgresSaver.aput, asyncio.Event()

    async def aput(self: Any, config: Any, checkpoint: Any, *args: Any) -> Any:
        if "products" in checkpoint["channel_values"]:
            cut_off.set()
            await asyncio.Event().wait()
        return await real(self, config, checkpoint, *args)

    monkeypatch.setattr(AsyncPostgresSaver, "aput", aput)
    started = await start(db, request(), db_url=db_url)
    async with asyncio.timeout(20):
        await cut_off.wait()
        await _saved(db, "alpha/small")
    await workflow.stop_background_runs()
    monkeypatch.setattr(AsyncPostgresSaver, "aput", real)
    assert await workflow.resume_unfinished_runs(db_url) == [started.id]
    run = await finished(db, started.id)
    assert run.status == "done" and run.report
    assert world.asked == {"alpha": 1, "beta": 1, "gamma": 1}


async def test_a_stopped_run_spends_nothing_after_a_restart(
    db: Conn, db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cut off after saying that it stopped, but before that step was saved."""
    real, said = steps.add_event, asyncio.Event()

    async def add_event(conn: Conn, run_id: str, step: Any, message: str, *args: Any) -> None:
        await real(conn, run_id, step, message, *args)
        if message == steps.STOPPED:
            said.set()
            await asyncio.Event().wait()

    monkeypatch.setattr(steps, "add_event", add_event)
    world.over_limit = {"gamma"}
    world.hang_on = {"beta"}
    # Beta must already be in flight when Gamma hits the limit, or Beta correctly skips the call.
    world.slow_pages = {"gamma": world.hanging}
    started = await start(db, request(), db_url=db_url)
    async with asyncio.timeout(20):
        await said.wait()
        await world.hanging.wait()
    await workflow.stop_background_runs()
    world.hang_on = world.over_limit = set()
    assert await workflow.resume_unfinished_runs(db_url) == [started.id]
    run = await finished(db, started.id)
    assert run.status == "stopped_at_limit" and run.cost_usd == COST
    assert world.asked == {"alpha": 1, "beta": 1, "gamma": 1}


async def test_no_tool_starts_paying_after_the_stop(db: Conn, db_url: str, world: World) -> None:
    world.over_limit = {"beta"}
    world.slow_pages = {"gamma": asyncio.Event()}
    started = await start(db, request(), db_url=db_url)
    async with asyncio.timeout(20):
        while True:
            run = await workflow.get_run(db, started.id, A_ID)
            await db.commit()
            if run and any(e.message == steps.STOPPED for e in run.events):
                break
            await asyncio.sleep(0.02)
    world.slow_pages["gamma"].set()
    run = await finished(db, started.id)
    assert run.status == "stopped_at_limit" and run.cost_usd == COST
    assert "gamma" not in world.asked


async def _saved(db: Conn, plan_id: str) -> None:
    """Wait until what was found about this plan is saved."""
    while True:
        rows = await db.execute(
            "select 1 from checkpoint_writes "
            "where channel = 'found' and position(%s::bytea in blob) > 0",
            [plan_id.encode()],
        )
        found = await rows.fetchone()
        await db.commit()
        if found:
            return
        await asyncio.sleep(0.02)


async def test_the_spending_limit_stops_a_run(
    db: Conn, db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Enough for the first tool and one more.
    monkeypatch.setenv("STACK_FINDER_RUN_LIMIT_USD", str(2 * COST))
    run = await start(db, request(), db_url=db_url)
    run = await finished(db, run.id)
    assert run.status == "stopped_at_limit"
    assert run.error is None and run.report is None
    assert run.cost_usd == run.limit_usd == 2 * COST
    assert run.events[-1].step == "other_tools" or run.events[-2].step == "other_tools"
    assert any("spending limit" in e.message for e in run.events)
    assert not world.explained
    assert await workflow.resume_unfinished_runs(db_url) == []


async def test_the_limit_can_stop_the_first_tool(
    db: Conn, db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STACK_FINDER_RUN_LIMIT_USD", "0.001")
    run = await start(db, request(), db_url=db_url)
    run = await finished(db, run.id)
    assert run.status == "stopped_at_limit" and run.limit_usd == Decimal("0.001")
    assert run.cost_usd == 0 and world.asked == {"alpha": 1}


async def test_old_prices_of_the_top_two_are_read_again(
    db: Conn, db_url: str, world: World
) -> None:
    for p in world.products:
        p.plans[0].prices_checked_at = two_days_ago()
    run = await start(db, request(), db_url=db_url)
    run = await finished(db, run.id)
    assert world.refreshed == [["beta", "gamma"]]
    assert run.status == "done" and run.report
    # What the AI found is still there after the prices were loaded again.
    assert run.report.decision.pick == "beta/small"


async def test_new_prices_are_not_read_again(db: Conn, db_url: str, world: World) -> None:
    world.products[0].plans[0].prices_checked_at = two_days_ago()  # not in the top two
    run = await start(db, request(), db_url=db_url)
    assert (await finished(db, run.id)).status == "done"
    assert world.refreshed == []


@pytest.mark.parametrize("checked", [None, datetime(2020, 1, 1, tzinfo=UTC)])
async def test_prices_that_cannot_be_trusted_get_a_second_chance(
    db: Conn, db_url: str, world: World, checked: datetime | None
) -> None:
    for p in world.products:
        p.plans[0].prices_checked_at = checked
    run = await start(db, request(), db_url=db_url)
    run = await finished(db, run.id)
    assert world.refreshed == [["beta", "gamma"]]
    assert run.report and run.report.decision.pick == "beta/small"


async def test_a_failed_recheck_keeps_the_last_prices(db: Conn, db_url: str, world: World) -> None:
    world.products[1].plans[0].prices_checked_at = two_days_ago()
    world.refresh_error = RuntimeError("no page reader")
    run = await start(db, request(), db_url=db_url)
    run = await finished(db, run.id)
    assert run.status == "done" and run.report
    assert run.report.decision.pick == "beta/small"
    assert any("kept the last good ones: Beta" in e.message for e in run.events)


@pytest.mark.parametrize("error", [AIError("no key"), limit_error()])
async def test_a_decision_stands_without_an_explanation(
    db: Conn, db_url: str, world: World, error: Exception
) -> None:
    world.explain_error = error
    run = await start(db, request(), db_url=db_url)
    run = await finished(db, run.id)
    assert run.status == "done" and run.report
    assert run.report.decision.pick == "beta/small"
    assert run.report.explanation is None
    assert "No written explanation" in run.events[-1].message


async def test_a_tie_asks_for_no_explanation(db: Conn, db_url: str, world: World) -> None:
    beta, gamma = world.products[1].plans[0], world.products[2].plans[0]
    gamma.prices = [p.model_copy(deep=True) for p in beta.prices]
    run = await start(db, request(), db_url=db_url)
    run = await finished(db, run.id)
    assert run.status == "done" and run.report
    assert run.report.decision.outcome == "tie"
    assert run.report.explanation is None and not world.explained


async def test_without_the_ai_missing_facts_stay_unknown(
    db: Conn, db_url: str, world: World
) -> None:
    world.facts_error = AIError("no key")
    world.products[2].plans[0].features["postgres"] = yes()
    run = await start(db, request(), db_url=db_url)
    run = await finished(db, run.id)
    assert run.status == "done" and run.report
    assert run.report.decision.pick == "gamma/small"


@pytest.mark.parametrize(
    ("ids", "error"), [(["alpha", "nope"], "nope"), ([], "Choose at least one")]
)
async def test_a_run_without_real_tools_fails_plainly(
    db: Conn, db_url: str, world: World, ids: list[str], error: str
) -> None:
    run = await start(db, request(product_ids=ids), db_url=db_url)
    run = await finished(db, run.id)
    assert run.status == "failed" and run.error and error in run.error


async def test_an_unexpected_error_fails_the_run(db: Conn, db_url: str, world: World) -> None:
    world.facts_error = KeyError("secret detail")
    run = await start(db, request(product_ids=["alpha"]), db_url=db_url)
    run = await finished(db, run.id)
    assert run.status == "failed" and run.error and "secret" not in run.error


async def test_a_run_that_takes_too_long_is_ended(db: Conn, db_url: str, world: World) -> None:
    world.hang_on = {"beta"}
    started = await start(db, request(), db_url=db_url)
    async with asyncio.timeout(20):
        await world.hanging.wait()
    await workflow.stop_background_runs()
    # Only looks. Going on with it here could read the time before it is changed, and hang on beta.
    stopped = await workflow.get_run(db, started.id, A_ID)
    assert stopped and stopped.status == "running"

    await db.execute("update runs set created_at = now() - interval '61 minutes'")
    await db.commit()
    asked = dict(world.asked)
    assert await workflow.resume_unfinished_runs(db_url) == [started.id]
    run = await finished(db, started.id)
    assert run.status == "failed" and run.error and "too long" in run.error
    assert world.asked == asked  # nothing more was paid for
    assert await workflow.resume_unfinished_runs(db_url) == []


async def test_asking_what_is_unfinished_goes_on_with_it(
    db: Conn, db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.hang_on = {"beta"}
    started = await start(db, request(), db_url=db_url)
    async with asyncio.timeout(20):
        await world.hanging.wait()
    await workflow.stop_background_runs()  # nothing works on it now, but it is still `running`
    world.hang_on = set()
    monkeypatch.setenv("DATABASE_URL", db_url)
    async with acting_as(None) as http:
        assert (await http.get("/api/unfinished-runs")).json() == [started.id]
        assert (await finished(db, started.id)).status == "done"
        assert (await http.get("/api/unfinished-runs")).json() == []


async def test_waiting_for_another_process_does_not_end_its_run(
    db: Conn, db_url: str, world: World
) -> None:
    world.hang_on = {"beta"}
    started = await start(db, request(), db_url=db_url)
    async with asyncio.timeout(20):
        await world.hanging.wait()
    await workflow.stop_background_runs()
    await db.execute("update runs set created_at = now() - interval '61 minutes'")
    await db.execute("select pg_advisory_lock(hashtextextended(%s, 0))", [started.id])
    await db.commit()
    await workflow.resume_unfinished_runs(db_url)
    await asyncio.sleep(1)
    assert await workflow.resume_unfinished_runs(db_url) == [started.id]
    await db.execute("select pg_advisory_unlock_all()")
    await db.commit()
    assert (await finished(db, started.id)).status == "failed"


async def test_runs_can_start_together(db: Conn, db_url: str, world: World) -> None:
    runs = [await start(db, request(), db_url=db_url) for _ in range(4)]
    assert {(await finished(db, r.id)).status for r in runs} == {"done"}


async def test_an_unknown_run_is_none(db: Conn) -> None:
    assert await workflow.get_run(db, "nope", A_ID) is None


def test_only_missing_facts_are_asked_and_filled() -> None:
    p = product("alpha", 20)
    plan = p.plans[0]
    plan.prices[0].price = MoneyFact(status="unknown")
    plan.limits[0].value = NumberFact(status="unknown")
    plan.features["postgres"] = YesNoFact(status="conflict", evidence=proof() * 2)
    missing = Missing(p, request())
    # Two pages that disagree are not asked about again, but what the bill needs is.
    assert [(a.plan_name, a.question, a.answer) for a in missing.asks] == [
        ("Small", "What is the price of: Small? Per month.", "money"),
        ("Small", "Storage in GB?", "number"),
    ]
    storage = NumberFact(status="verified", value=Decimal(5), evidence=proof())
    failed = MoneyFact(status="failed", failure="blocked")
    filled = with_found(p, missing.found({"q0": failed, "q1": storage}))
    assert filled.plans[0].limits[0].value == storage
    price = filled.plans[0].prices[0].price
    assert price and price.status == "unknown"
    assert plan.limits[0].value.status == "unknown"  # the original is untouched


@pytest.mark.parametrize(
    ("listed", "found", "shown"),
    [
        # PayPal: the pages were read again, still did not say, and our reason was gone.
        ("Not at this rate", YesNoFact(status="unknown", note="Not said"), "Not at this rate"),
        ("Not at this rate", YesNoFact(status="failed", failure="blocked"), "Not at this rate"),
        ("Not at this rate", yes(), None),
        (None, YesNoFact(status="unknown", note="Not said"), "Not said"),
    ],
)
def test_a_written_note_outlives_a_page_that_still_does_not_say(
    listed: str | None, found: YesNoFact, shown: str | None
) -> None:
    p = product("alpha", 20)
    p.plans[0].features["postgres"] = YesNoFact(status="unknown", note=listed)
    fact = with_found(p, Missing(p, request()).found({"q0": found})).plans[0].features["postgres"]
    assert fact.note == shown and fact.value == found.value


def test_sizes_that_share_a_name_are_not_mixed_up() -> None:
    p = product("alpha", 20)
    p.plans[0].prices[0].price = MoneyFact(status="unknown")
    p.plans.append(p.plans[0].model_copy(update={"id": "alpha/large"}, deep=True))
    missing = Missing(p, request())
    assert [a.answer for a in missing.asks] == ["yes_no"]  # one question fills both
    assert missing.found({"q0": yes()}).keys() == {"alpha/small", "alpha/large"}


def test_an_included_amount_and_a_ceiling_are_not_mixed_up() -> None:
    p = product("alpha", 20)
    storage = p.plans[0].limits[0]
    storage.value = NumberFact(status="unknown")
    extra = storage.model_copy(deep=True)
    extra.past_limit = PastLimitFact(status="verified", value="pay_as_you_go", evidence=proof())
    p.plans[0].limits.append(extra)
    # "1 GB included" could pass as proof of the ceiling, so neither is asked about.
    assert [a.answer for a in Missing(p, request()).asks] == ["yes_no"]


async def test_amounts_left_out_on_purpose_are_not_asked(db: Conn) -> None:
    """On the real list. Only Aiven's signed-in console gives the price of its extra storage."""
    listed = {p.id: p for p in await prices.list_products(db, category="database")}
    aiven = Missing(listed["aiven-postgres"], request())
    assert all(a.answer != "money" for a in aiven.asks)
    cockroach = Missing(listed["cockroachdb"], request())
    assert any(a.answer == "number" for a in cockroach.asks)  # "The page does not say"


async def test_stories_are_saved_on_the_report_without_changing_the_pick(
    db: Conn, db_url: str, world: World
) -> None:
    world.stories = [
        Story(
            product_id="alpha",
            source="hacker_news",
            title="Alpha review",
            url="https://example.com/alpha?ref=abc",
            published_at=datetime(2026, 12, 20, tzinfo=UTC),
            has_referral=True,
        )
    ]
    started = await start(db, request(), db_url=db_url)
    done = await finished(db, started.id)
    assert done.status == "done" and done.report is not None
    assert done.report.decision.pick == "beta/small"
    assert done.report.stories == world.stories
    assert done.report.stories_failed == ["gamma"]


async def test_a_run_says_when_no_story_could_be_loaded(
    db: Conn, db_url: str, world: World
) -> None:
    world.stories_error = RuntimeError("boom")
    started = await start(db, request(), db_url=db_url)
    done = await finished(db, started.id)
    assert done.status == "done" and done.report is not None
    assert done.report.stories == []
    assert done.report.stories_failed == ["alpha", "beta", "gamma"]


# --- Who owns a run -----------------------------------------------------------


async def everything(db: Conn) -> dict[str, list[Any]]:
    """Every row of every table, to see that nothing was written."""
    names = await db.execute("select tablename from pg_tables where schemaname = 'public'")
    found = {
        name: await (await db.execute(f"select to_jsonb(t) from {name} t".encode())).fetchall()
        for (name,) in await names.fetchall()
    }
    await db.commit()
    return {name: sorted(rows, key=str) for name, rows in found.items()}


async def test_nobody_else_gets_anything_even_with_every_id(
    db: Conn, db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", db_url)
    wanted = request()
    wanted.project.name = "Canary"
    run = await finished(db, (await start(db, wanted, db_url=db_url)).id)
    size = body(wanted)["size"]

    def calls(project_id: str, run_id: str) -> list[tuple[str, str, dict[str, Any]]]:
        return [
            ("GET", f"/api/sizes?project_id={project_id}&category=database", {}),
            ("GET", f"/api/runs/{run_id}", {}),
            ("GET", f"/api/reports/{run_id}", {}),
            ("POST", "/api/decide", {"report_id": run_id, "size": size}),
            ("POST", "/api/runs", body(wanted) | {"project_id": project_id}),
        ]

    read = AsyncMock(side_effect=AssertionError("a project was read"))
    before, asked = await everything(db), dict(world.asked)
    async with acting_as(A) as client:

        async def ask(calls: list[tuple[str, str, dict[str, Any]]]) -> list[tuple[int, str]]:
            answers = [
                await client.request(how, url, json=sent or None) for how, url, sent in calls
            ]
            assert not any("Canary" in a.text or "beta" in a.text for a in answers)
            return [(a.status_code, a.text) for a in answers]

        client.headers = headers(B)
        theirs = await ask(calls("p1", run.id))
        assert [status for status, _ in theirs] == [404] * 5
        assert theirs == await ask(calls("nope", "nope"))  # they cannot tell that it exists

        monkeypatch.setattr(projects, "read_project", read)
        new = ("POST", "/api/projects", {"kind": "description", "text": "An app"})
        lists = [("GET", f"/api/{name}", {}) for name in ("categories", "products", "sizes")]
        lists += [("GET", f"/api/{name}", {}) for name in ("session", "reports/sample")]
        for who, status in ((None, 401), (STRANGER, 403), (C, 403)):
            client.headers = headers(who)
            answers = await ask([*calls("p1", run.id), new, *lists])
            assert [status for status, _ in answers] == [status] * 11
        assert await everything(db) == before and world.asked == asked

        client.headers = headers(A)
        for how, url, sent in calls("p1", run.id)[:4]:
            assert (await client.request(how, url, json=sent or None)).status_code == 200
        await db.execute("update members set disabled_at = now() where id = %s", [A_ID])
        await db.commit()
        assert {status for status, _ in await ask(calls("p1", run.id))} == {403}


@pytest.mark.parametrize(
    ("row_id", "report_id", "project_id"),
    [("other", "r", "p1"), ("other", "other", "p1"), ("r", "other", "p1"), ("r", "r", "p2")],
)
async def test_an_old_report_about_something_else_stays_closed(
    old_url: str,
    monkeypatch: pytest.MonkeyPatch,
    row_id: str,
    report_id: str,
    project_id: str,
) -> None:
    """Even when its run was given to A with proof."""
    monkeypatch.setenv("DATABASE_URL", old_url)
    wanted = request()
    report = sample_report().model_dump(mode="json")
    report |= {"id": report_id, "project": report["project"] | {"id": project_id}}
    async with await psycopg.AsyncConnection.connect(old_url) as db:
        await db.execute(
            "insert into projects (id, project) values ('p1', %s)",
            [Jsonb(wanted.project.model_dump(mode="json"))],
        )
        await db.execute(
            "insert into runs (id, request, status) values ('r', %s, 'done')",
            [Jsonb(wanted.model_dump(mode="json"))],
        )
        await db.execute("insert into spend_limits values ('r', 1)")
        await db.execute("insert into reports values (%s, 'r', %s)", [row_id, Jsonb(report)])
        await db.commit()
        await migrate(old_url)
        await db.execute(
            "insert into members (id, issuer, subject) values (%s, %s, %s)",
            [A_ID, A.issuer, A.subject],
        )
        for item, id in (("projects", "p1"), ("runs", "r")):
            await db.execute(
                "insert into legacy_claims (item, id, owner_id, proof, approved_by) "
                "values (%s, %s, %s, 'where it is', 'an operator')",
                [item, id, A_ID],
            )
        await db.execute("update projects set owner_id = %s", [A_ID])
        await db.execute("update runs set owner_id = %s, project_id = 'p1'", [A_ID])
        await db.commit()
    async with acting_as(A) as client:
        run = await client.get("/api/runs/r")
        assert run.status_code == 200 and run.json()["report"] is None
        for id in ("r", row_id):
            sent = {"report_id": id, "size": body(wanted)["size"]}
            assert (await client.get(f"/api/reports/{id}")).status_code == 404
            assert (await client.post("/api/decide", json=sent)).status_code == 404


@pytest.mark.parametrize("inside", [{"id": "p4"}, {"id": None}, {}])
async def test_an_old_project_that_names_another_never_gets_an_owner(
    old_url: str,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    inside: dict[str, Any],
) -> None:
    """Even with proof for it and for its run that was cut off, which then never goes on."""
    monkeypatch.setenv("DATABASE_URL", old_url)
    wanted = request()
    wanted.project.id = "p3"
    saved = wanted.project.model_dump(mode="json", exclude={"id"}) | inside
    async with await psycopg.AsyncConnection.connect(old_url, autocommit=True) as db:
        await db.execute("insert into projects (id, project) values ('p3', %s)", [Jsonb(saved)])
        await db.execute(
            "insert into runs (id, request, status) values ('r', %s, 'running')",
            [Jsonb(wanted.model_dump(mode="json"))],
        )
        await db.execute("insert into spend_limits values ('r', 1)")
        await migrate(old_url)
        await db.execute(
            "insert into members (id, issuer, subject) values (%s, %s, %s)",
            [A_ID, A.issuer, A.subject],
        )
        for item, id in (("projects", "p3"), ("runs", "r")):
            await db.execute(
                "insert into legacy_claims (item, id, owner_id, proof, spend_proof, approved_by) "
                "values (%s, %s, %s, 'where it is', 'the bill', 'an operator')",
                [item, id, A_ID],
            )
        before = await everything(db)
        with pytest.raises(psycopg.errors.CheckViolation, match="names_itself"):
            await db.execute("update projects set owner_id = %s", [A_ID])
        with pytest.raises(psycopg.errors.RaiseException, match="on its own"):
            repaired = 'project = project || \'{"id": "p3"}\''
            await db.execute(f"update projects set owner_id = %s, {repaired}".encode(), [A_ID])
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            await db.execute("update runs set owner_id = %s, project_id = 'p3'", [A_ID])
        async with app.router.lifespan_context(app):
            assert await workflow.resume_unfinished_runs(old_url) == []
            async with acting_as(A) as client:
                for path in ("runs/r", "reports/r", "sizes?category=database&project_id=p3"):
                    assert (await client.get(f"/api/{path}")).status_code == 404
                assert (await client.post("/api/runs", json=body(wanted))).status_code == 404
        assert await everything(db) == before
        assert world.untouched()


@pytest.mark.parametrize(
    "change",
    ["status = 'running'", "request = request || '{\"product_ids\": []}'", "id = 'other'"],
)
async def test_a_claim_changes_nothing_but_the_owner(
    old_url: str, world: World, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    """Or a run that was done could be started again with no proof of what it spent."""
    monkeypatch.setenv("DATABASE_URL", old_url)
    wanted = request()
    async with await psycopg.AsyncConnection.connect(old_url, autocommit=True) as db:
        await db.execute(
            "insert into projects (id, project) values ('p1', %s)",
            [Jsonb(wanted.project.model_dump(mode="json"))],
        )
        await db.execute(
            "insert into runs (id, request, status) values ('r', %s, 'done')",
            [Jsonb(wanted.model_dump(mode="json"))],
        )
        await db.execute("insert into spend_limits values ('r', 1)")
        await migrate(old_url)
        await db.execute(
            "insert into members (id, issuer, subject) values (%s, %s, %s)",
            [A_ID, A.issuer, A.subject],
        )
        for item, id in (("projects", "p1"), ("runs", "r")):
            await db.execute(
                "insert into legacy_claims (item, id, owner_id, proof, approved_by) "
                "values (%s, %s, %s, 'where it is', 'an operator')",
                [item, id, A_ID],
            )
        await db.execute("update projects set owner_id = %s", [A_ID])
        before = await everything(db)
        claim = "update runs set owner_id = %s, project_id = 'p1'"
        for _ in range(2):
            with pytest.raises(psycopg.errors.RaiseException, match="on its own"):
                await db.execute(f"{claim}, {change}".encode(), [A_ID])
            async with app.router.lifespan_context(app):
                assert await workflow.resume_unfinished_runs(old_url) == []
        assert await everything(db) == before

        await db.execute(claim.encode(), [A_ID])
        assert await workflow.resume_unfinished_runs(old_url) == []
        run = await workflow.get_run(db, "r", A_ID)
        assert run and run.status == "done"
        assert world.untouched()


async def test_a_budget_that_nobody_gave_needs_an_amount(
    db: Conn, db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", db_url)
    project = request().project
    budget = Need(
        id="budget",
        label="Monthly budget",
        categories=["database"],
        test=BudgetTest(max_usd_per_month=Decimal(50)),  # only a placeholder
        level="unknown",
        source="guess",
        why="No monthly budget was given.",
    )
    project.needs = [*project.needs, budget]
    await save_project(db, project)
    sent = body(request())
    async with acting_as(A) as client:

        async def start_with(**edit: object) -> Any:
            needs = {"needs": [{"id": "budget", **edit}]}
            return await client.post("/api/runs", json=sent | needs)

        for level in ("must", "nice"):
            assert (await start_with(level=level)).status_code == 422
            assert (await start_with(level=level, max_usd_per_month=None)).status_code == 422
        assert not world.asked
        none = await db.execute("select from runs")
        assert await none.fetchall() == []
        await db.commit()

        # Left open or turned off, the placeholder is still only that when the report is edited.
        unset = await client.post("/api/runs", json=sent)
        off = await start_with(level="not_needed")
        zero = await start_with(level="must", max_usd_per_month=0)
        for created, saved in ((unset, "unknown"), (off, "not_needed"), (zero, "must")):
            run = await finished(db, created.json()["id"])
            assert run.report
            need = run.report.project.needs[-1]
            assert need.level == saved and need.test == BudgetTest(
                max_usd_per_month=Decimal(0 if created is zero else 50)
            )
            assert need.why == ("You set this budget." if created is zero else budget.why)

            async def decide(id: str = run.id, **edit: object) -> Any:
                needs = [{"id": "budget", **edit}]
                body = {"report_id": id, "size": sent["size"], "needs": needs}
                return await client.post("/api/decide", json=body)

            for level in ("must", "nice"):  # a budget that is in use keeps its own amount
                status = 200 if created is zero else 422
                assert (await decide(level=level)).status_code == status
                assert (await decide(level=level, max_usd_per_month=None)).status_code == status
            nothing = (await decide(level="must", max_usd_per_month=0)).json()
            assert nothing["outcome"] == "no_verified_fit"
            for level in ("must", "nice"):
                fifty = (await decide(level=level, max_usd_per_month=50)).json()
                assert fifty["pick"] == "beta/small"
                given = fifty["inputs"]["needs"][-1]
                assert given["why"] == "You set this budget." and given["source"] == "person"
                assert Decimal(given["test"]["max_usd_per_month"]) == 50
            turned_off = await decide(level="not_needed")
            assert turned_off.status_code == 200 and turned_off.json()["pick"] == "beta/small"
            assert turned_off.json()["inputs"]["needs"][-1]["why"] == need.why
            typed = await decide(level="not_needed", max_usd_per_month=0 if created is zero else 50)
            # An amount for an open budget was typed. One that was off already stays as it was.
            why = "You set this budget." if saved == "unknown" else need.why
            assert typed.json()["inputs"]["needs"][-1]["why"] == why


async def test_only_owned_runs_go_on_after_a_restart(
    old_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One from before there were owners, one of a former member and one of A, all cut off."""
    monkeypatch.setenv("DATABASE_URL", old_url)
    saved = Jsonb(request().model_dump(mode="json"))
    async with AsyncPostgresSaver.from_conn_string(old_url) as saver:
        await saver.setup()
    async with await psycopg.AsyncConnection.connect(old_url) as db:
        await db.execute(
            "insert into projects (id, project) values ('p1', %s)", [Jsonb({"id": "p1"})]
        )
        await db.execute("insert into runs values ('old', %s, 'running')", [saved])
        await db.execute(
            "insert into checkpoints (thread_id, checkpoint_id, checkpoint) "
            "values ('old', 'c', '{}')"
        )
        await db.commit()
        await migrate(old_url)
        for name, who, id in (("a", A, A_ID), ("c", C, C_ID)):
            await db.execute(
                "insert into members (id, issuer, subject, disabled_at) "
                "values (%s, %s, %s, case when %s then now() end)",
                [id, who.issuer, who.subject, who == C],
            )
            theirs = request()
            theirs.project.id = name
            await save_project(db, theirs.project, id)
            await db.execute(
                "insert into runs "
                "(id, request, status, owner_id, project_id, session_id, accepted_at) "
                "values (%s, %s, 'running', %s, %s, %s, now())",
                [name, Jsonb(theirs.model_dump(mode="json")), id, name, who.session],
            )
        await db.execute("insert into spend_limits values ('old', 1), ('a', 1), ('c', 1)")
        await db.commit()
        left_alone = "select to_jsonb(r) from runs r where id <> 'a' order by id"
        before = await (await db.execute(left_alone)).fetchall()
        await db.commit()

        async with app.router.lifespan_context(app), acting_as(None) as cloud:
            assert (await cloud.get("/api/health")).status_code == 200
            assert not [t for t in asyncio.all_tasks() if t.get_name().startswith("run ")]
            assert world.untouched()  # starting pays for nothing until we ask for it
            assert (await cloud.get("/api/unfinished-runs")).json() == ["a"]
            assert (await finished(db, "a")).status == "done"
            for id in ("old", "nobody's"):  # not even when asked to
                await runs._work(id, old_url)  # pyright: ignore[reportPrivateUsage]
        assert world.asked == {"alpha": 1, "beta": 1, "gamma": 1} and world.explained == 1
        assert world.pages_read == 3 and world.stories_read == 1
        rows = await everything(db)
        assert await (await db.execute(left_alone)).fetchall() == before
        for table, column in (("run_events", "run_id"), ("ai_calls", "scope"), ("reports", "id")):
            assert {row[column] for (row,) in rows[table]} == {"a"}

        for _ in range(2):  # and starting again changes nothing
            async with app.router.lifespan_context(app):
                assert await workflow.resume_unfinished_runs(old_url) == []
        assert await everything(db) == rows
        assert world.asked.total() == 3 and world.explained == 1
        assert world.pages_read == 3 and world.stories_read == 1


async def test_nothing_is_paid_for_a_member_who_left_before_the_work_began(
    db: Conn, db_url: str, world: World
) -> None:
    await db.execute("select pg_advisory_lock(hashtextextended('checkpoint tables', 0))")
    started = await start(db, request(), db_url=db_url)
    await db.execute("update members set disabled_at = now() where id = %s", [A_ID])
    await db.commit()
    working = [task for task in asyncio.all_tasks() if task.get_name() == f"run {started.id}"]
    await db.execute("select pg_advisory_unlock_all()")
    await db.commit()
    async with asyncio.timeout(20):
        await asyncio.gather(*working)
    assert working and world.untouched()
    run = await workflow.get_run(db, started.id, A_ID)
    assert run and run.status == "failed" and run.error and not run.events
    await db.execute("update members set disabled_at = null where id = %s", [A_ID])
    await db.execute("update runs set created_at = created_at - interval '2 min'")
    await db.commit()
    assert await workflow.resume_unfinished_runs(db_url) == [] and world.untouched()


async def test_edits_are_added_to_what_was_saved(
    db: Conn, db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", db_url)
    project = request().project
    line = CodeRef(path="a.py", line=1, snippet="pg", url="https://a.com")
    asked = {"source": "code", "evidence": [line], "level": "nice", "question": "Is it a must?"}
    postgres = project.needs[0].model_copy(update=asked)
    budget = Need(
        id="budget",
        label="Monthly budget",
        categories=["database"],
        test=BudgetTest(max_usd_per_month=Decimal(50)),
        level="unknown",
        source="guess",
        why="No monthly budget was given.",
    )
    project.needs = [postgres, budget]
    await save_project(db, project)
    edits = [
        {"id": "postgres", "level": "must"},
        {"id": "budget", "level": "must", "max_usd_per_month": 12},
    ]
    sent: dict[str, Any] = body(request()) | {"needs": edits}
    async with acting_as(A) as client:
        for wrong in (
            {"project": project.model_dump(mode="json")},
            {"owner_id": str(A_ID)},
            {"needs": [{"id": "nope", "level": "must"}]},
            {"needs": [edits[0], edits[0]]},
            {"needs": [edits[0] | {"max_usd_per_month": 5}]},
            {"needs": [edits[0] | {"evidence": []}]},
            {"size": sent["size"] | {"usage": {}}},
        ):
            assert (await client.post("/api/runs", json=sent | wrong)).status_code == 422
        run = await finished(db, (await client.post("/api/runs", json=sent)).json()["id"])
        assert run.report
        answered = {"level": "must", "source": "person", "question": None}
        test = BudgetTest(max_usd_per_month=Decimal(12))
        assert run.report.project.needs == [
            postgres.model_copy(update=answered),
            budget.model_copy(update=answered | {"test": test, "why": "You set this budget."}),
        ]
        paid = dict(world.asked), world.explained
        again = {"report_id": run.id, "size": sent["size"]}
        same = (await client.post("/api/decide", json=again)).json()
        assert same == run.report.model_dump(mode="json")["decision"] and same["pick"]
        lower = {"needs": [{"id": "budget", "level": "must", "max_usd_per_month": 5}]}
        less = (await client.post("/api/decide", json=again | lower)).json()
        assert less["outcome"] == "no_verified_fit"
        assert (dict(world.asked), world.explained) == paid
        saved = await (await db.execute("select project from projects")).fetchall()
        assert saved == [(project.model_dump(mode="json"),)]  # the project keeps what was found
