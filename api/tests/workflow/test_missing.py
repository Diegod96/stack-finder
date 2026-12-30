"""What a vendor's pages do not say is remembered, so the next run does not pay to ask again."""

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from typing import Any

import pytest

from stack_finder import ai, reader, workflow
from stack_finder.ai import AIError, claude, facts, spending
from stack_finder.ai.claude import CHEAP, STRONG
from stack_finder.db import Conn
from stack_finder.shapes import (
    FeatureTest,
    Page,
    PageRequest,
    Run,
    RunRequest,
    Section,
    Source,
)
from stack_finder.workflow import steps

from ..conftest import start
from .conftest import COST, World, finished, limit_error, request, yes

DOCS = "https://beta.example.com/docs"
MORE = "https://beta.example.com/more"
Reply = str | Exception


class Beta:
    """Beta's pages, and an AI that answers about them. The code that checks its answers is real.

    Beta is the cheapest, and nothing says whether it is Postgres. So the pick is Gamma.
    """

    def __init__(self, world: World) -> None:
        self.world = world
        self.text = {DOCS: "Beta is a database.", MORE: "Beta is fast."}
        self.replies: dict[str, Reply] = {CHEAP: "silent", STRONG: "silent"}
        self.models: list[str] = []
        self.questions: list[str] = []
        self.hang = False
        self.count_money = False  # set aside what the real call would
        self.hanging = asyncio.Event()
        for p in world.products:
            if p.id == "beta":
                p.sources = [
                    Source(url=DOCS, kind="page", covers="docs"),
                    Source(url=MORE, kind="page", covers="docs"),
                ]
            else:
                p.plans[0].features["postgres"] = yes()

    @property
    def sources(self) -> list[Source]:
        return self.world.products[1].sources

    async def read_pages(self, conn: Conn, requests: list[PageRequest]) -> list[Page]:
        return [self._page(r, self.text.get(r.url)) for r in requests]

    def _page(self, r: PageRequest, text: str | None) -> Page:
        return Page(
            url=r.url,
            settings=r.settings,
            status="ok" if text else "failed",
            failure=None if text else "blocked",
            sections=[Section(heading=None, text=text)] if text else [],
            fetched_at=datetime.now(UTC),
        )

    async def ask(
        self, conn: Conn, scope: str, *, purpose: str, model: str, content: list[Any], **_: Any
    ) -> dict[str, Any] | None:
        assert purpose == "facts:beta"
        self.models.append(model)
        asked = json.loads(content[-1]["text"].split("Questions: ")[1])
        self.questions += [a["question"] for a in asked]
        if self.hang:
            self.hanging.set()
            await asyncio.Event().wait()
        reply = self.replies[model]
        if isinstance(reply, Exception):
            raise reply
        if self.count_money:
            sent = claude._estimate(model, [content])  # pyright: ignore[reportPrivateUsage]
            call = await spending.set_aside(conn, scope, purpose, model, sent)
            await spending.record_cost(conn, call, COST)
        else:
            await self.world._spend(conn, scope, purpose)  # pyright: ignore[reportPrivateUsage]
        ids = [a["id"] for a in asked]
        wrong = {"page": 1, "quote": "Beta is Postgres", "value": "yes", "currency": None}
        return {
            "silent": {"answers": [], "not_stated": ids},
            "wrong quote": {"answers": [{"id": id, **wrong} for id in ids], "not_stated": []},
            "left out": {"answers": [], "not_stated": []},
            "broken": None,
        }[reply]


@pytest.fixture
async def beta(world: World, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Beta]:
    beta = Beta(world)
    monkeypatch.setattr(reader, "read_pages", beta.read_pages)
    monkeypatch.setattr(ai, "find_facts", facts.find_facts)
    monkeypatch.setattr(facts, "ask", beta.ask)
    yield beta


type Go = Callable[..., Any]


@pytest.fixture
def go(db: Conn, db_url: str) -> Go:
    async def go(asked: RunRequest | None = None) -> Run:
        run = await start(db, asked or request(), db_url=db_url)
        return await finished(db, run.id)

    return go


def needing(*features: Any) -> RunRequest:
    asked = request(product_ids=["beta"])
    need = asked.project.needs[0]
    asked.project.needs = [
        need.model_copy(update={"id": f, "test": FeatureTest(feature=f), "level": "nice"})
        for f in features
    ]
    return asked


@pytest.mark.parametrize(
    ("cheap", "strong", "first", "second"),
    [
        ("silent", "silent", [CHEAP], []),
        ("wrong quote", "wrong quote", [CHEAP, STRONG], []),
        ("left out", "silent", [CHEAP, STRONG], []),
        ("left out", "left out", [CHEAP, STRONG], []),
        ("broken", "wrong quote", [CHEAP, STRONG], []),
        # A reply we could not use says nothing about the pages.
        ("wrong quote", "broken", [CHEAP, STRONG], [CHEAP, STRONG]),
        ("broken", "broken", [CHEAP, STRONG], [CHEAP, STRONG]),
    ],
)
async def test_a_second_run_does_not_pay_for_what_the_pages_do_not_say(
    beta: Beta, go: Go, cheap: str, strong: str, first: list[str], second: list[str]
) -> None:
    beta.replies = {CHEAP: cheap, STRONG: strong}
    one = (await go()).report
    assert one and beta.models == first
    beta.models.clear()
    two = (await go()).report
    assert two and beta.models == second
    assert two.research_cost_usd == (len(second) + 1) * COST  # 1 is the explanation
    assert two.decision == one.decision and two.decision.pick == "gamma/small"
    fact = one.products[1].plans[0].features["postgres"]
    assert fact.status == "unknown" and fact.note
    assert two.products[1].plans[0].features["postgres"] == fact


def _changed(beta: Beta) -> None:
    beta.text[MORE] = "Beta is very fast."


def _added(beta: Beta) -> None:
    beta.text["https://beta.example.com/new"] = "New."
    beta.sources.append(Source(url="https://beta.example.com/new", kind="page", covers="docs"))


def _removed(beta: Beta) -> None:
    beta.sources.pop()


def _failed(beta: Beta) -> None:
    del beta.text[MORE]


def _nothing(beta: Beta) -> None:
    pass


@pytest.mark.parametrize(
    ("change", "days", "calls"),
    [
        (_nothing, 6, 0),
        (_nothing, 8, 1),
        (_changed, 0, 1),
        (_added, 0, 1),
        (_removed, 0, 1),
        (_failed, 0, 1),
    ],
)
async def test_what_makes_it_ask_again(
    db: Conn, beta: Beta, go: Go, change: Callable[[Beta], None], days: int, calls: int
) -> None:
    await go()
    beta.models.clear()
    change(beta)
    await db.execute("update not_stated set said_at = said_at - make_interval(days => %s)", [days])
    await db.commit()
    run = await go()
    assert run.status == "done" and len(beta.models) == calls
    await go()  # the new answer is remembered too, unless a page is missing
    assert len(beta.models) == (2 if change is _failed else calls)


async def test_a_page_that_failed_is_not_a_page_that_does_not_say(beta: Beta, go: Go) -> None:
    more = beta.text.pop(MORE)
    for _ in range(2):
        report = (await go()).report
        assert report.products[1].plans[0].features["postgres"].status == "failed"
    assert len(beta.models) == 2
    beta.text[MORE] = more
    report = (await go()).report
    assert report.products[1].plans[0].features["postgres"].status == "unknown"
    assert len(beta.models) == 3


@pytest.mark.parametrize("too_long", [[MORE], [DOCS, MORE]])
async def test_a_page_too_long_to_read_does_not_stop_a_run(
    beta: Beta, go: Go, too_long: list[str]
) -> None:
    """The real size check and estimate, for a tool with a page as long as an API reference."""
    beta.text |= dict.fromkeys(too_long, "Beta is fast. " * 90_000)
    beta.count_money = True
    for _ in range(2):  # what we did not read is never remembered as not said
        beta.models.clear()
        run = await go()
        assert run.status == "done" and run.report.decision.pick == "gamma/small"
        fact = run.report.products[1].plans[0].features["postgres"]
        assert fact.status == "unknown"
        assert (
            fact.note == f"No proof on the pages we read. Too long to read: {', '.join(too_long)}"
        )
        assert beta.models == ([CHEAP] if DOCS not in too_long else [])
        assert any(f"Too long to read: {too_long[0]}" in e.message for e in run.events)


async def test_only_open_questions_are_asked(beta: Beta, go: Go) -> None:
    await go(needing("postgres", "mysql"))
    known = set(beta.questions)
    beta.questions.clear()
    five = needing("postgres", "mysql", "pgvector", "backups", "always_on")
    report = (await go(five)).report
    assert len(known) == 2 and len(beta.questions) == 3 and not known & set(beta.questions)
    found = report.products[0].plans[0].features
    assert len(found) == 5 and {f.note for f in found.values()} == {"The pages do not say"}


@pytest.mark.parametrize("model", [CHEAP, STRONG])
@pytest.mark.parametrize("error", [AIError("no key"), limit_error()])
async def test_a_question_left_unanswered_is_asked_again(
    beta: Beta, go: Go, model: str, error: Exception
) -> None:
    beta.replies = {CHEAP: "wrong quote", STRONG: "silent", model: error}
    await go()
    beta.models.clear()
    beta.replies = {CHEAP: "silent", STRONG: "silent"}
    assert (await go()).status == "done" and beta.models == [CHEAP]


async def test_a_run_survives_when_nothing_can_be_remembered(db: Conn, beta: Beta, go: Go) -> None:
    await db.execute("drop table not_stated")
    await db.commit()
    for _ in range(2):
        run = await go()
        assert run.status == "done" and run.report.decision.pick == "gamma/small"
    assert len(beta.models) == 2


async def test_two_runs_at_once(beta: Beta, go: Go) -> None:
    runs = await asyncio.gather(*(go() for _ in range(4)))
    assert {run.status for run in runs} == {"done"}
    beta.models.clear()
    await go()
    assert not beta.models


@pytest.mark.parametrize("cut_off", ["while asking", "after remembering"])
async def test_a_replaced_container_goes_on(
    db: Conn, db_url: str, beta: Beta, monkeypatch: pytest.MonkeyPatch, cut_off: str
) -> None:
    real = steps.add_event

    async def add_event(conn: Conn, run_id: str, step: Any, message: str, *args: Any) -> None:
        if message.startswith("Beta: found proof"):
            beta.hanging.set()
            await asyncio.Event().wait()
        await real(conn, run_id, step, message, *args)

    if cut_off == "while asking":
        beta.hang = True
    else:
        monkeypatch.setattr(steps, "add_event", add_event)
    started = await start(db, request(), db_url=db_url)
    async with asyncio.timeout(20):
        await beta.hanging.wait()
    await workflow.stop_background_runs()
    beta.hang = False
    monkeypatch.setattr(steps, "add_event", real)
    await workflow.resume_unfinished_runs(db_url)
    run = await finished(db, started.id)
    assert run.status == "done" and run.report
    assert run.report.decision.pick == "gamma/small"
    # The same request both times, also once it is remembered. The real `ask` answers it from
    # the saved reply and sends nothing (test_paid_crash.py). This stand-in has none.
    assert len(beta.models) == 2


async def test_a_member_is_told_that_the_budget_is_switched_off_on_purpose(
    db: Conn, db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ai, "find_facts", facts.find_facts)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "made-up")
    await db.execute("update month_limits set limit_usd = 0")
    await db.commit()
    run = await finished(db, (await start(db, request(), db_url=db_url)).id)
    assert run.status == "failed" and run.cost_usd == 0 and run.report is None
    assert run.error and "switched off on purpose" in run.error and "Nothing is broken" in run.error
    said = [event.message for event in run.events]
    assert "Stopped: this month's AI budget is switched off on purpose" in said
    assert not any("spending limit" in message for message in said)


async def test_a_missing_explanation_says_that_the_budget_is_switched_off(
    db: Conn, db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def explain(conn: Conn, *args: Any) -> Any:
        await conn.execute("update month_limits set limit_usd = 0")  # since the facts were read
        await conn.commit()
        raise limit_error()

    monkeypatch.setattr(ai, "explain", explain)
    run = await finished(db, (await start(db, request(), db_url=db_url)).id)
    assert run.status == "done"
    assert "switched off on purpose" in run.events[-1].message
