"""The kill points: a process that dies at any one of them never pays twice after a restart.

Each case runs the real code in a process of its own, which dies with `os._exit` at a named cut.
Then two new processes resume at once. The fake provider writes each request it gets to its own
file, before it answers. All cuts are made here, by patching inside the child.
"""

import asyncio
import json
import os
import subprocess
import sys
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx2
import psycopg
import pytest
from anthropic import DefaultAsyncHttpxClient

from stack_finder import ai, auth, prices, reader, stories, workflow
from stack_finder.ai import claude, spending
from stack_finder.ai.claude import CHEAP, STRONG
from stack_finder.db import connect
from stack_finder.prices import job, store, vendors
from stack_finder.shapes import Page, PageRequest, Section, Source
from stack_finder.workflow import runs, steps

from ..ai.conftest import message
from ..conftest import save_project, save_run
from ..people import A, Clerk, settings
from ..prices.conftest import PRICES, PRICING, VENDORS, Web
from .conftest import World, request

DIED = 77
TEXT = "The Small plan supports Postgres."
QUOTE = "Every plan now costs $22 per month"
LOST = "Research stopped. A charge may have occurred. No retry was sent."


# --- In the child -----------------------------------------------------------------------------


def die() -> None:
    os._exit(DIED)


def is_target(kind: str, purpose: str, model: str) -> bool:
    if kind == "explain":
        return purpose == "explain" and model == CHEAP
    return purpose.startswith("facts:") and model == (STRONG if kind == "strong" else CHEAP)


def provider(kind: str, cut: str, receipts: Path) -> Callable[[httpx2.Request], Any]:
    async def handle(sent: httpx2.Request) -> httpx2.Response:
        body = json.loads(sent.content)
        schema = body["output_config"]["format"]["schema"]["properties"]
        purpose = "explain" if "why" in schema else "facts:x"
        target = is_target(kind, purpose, body["model"])
        if target and cut == "during_send":
            die()
        if target and cut == "refused":
            raise httpx2.ConnectError("refused", request=sent)
        (receipts / uuid4().hex).write_text(json.dumps([purpose[:5], body["model"]]))
        if target and cut == "timeout":
            raise httpx2.ReadTimeout("gone", request=sent)
        if target and cut == "http500":
            error = {"type": "error", "error": {"type": "api_error", "message": "no"}}
            return httpx2.Response(500, json=error)
        if target and cut == "accepted":
            die()
        if purpose == "explain":
            reply: dict[str, Any] = {"why": "Beta fits what you need.", "setup_tip": "Use a pool."}
            reply["setup_tip_url"] = None
        else:
            asked = json.loads(body["messages"][0]["content"][-1]["text"].split("Questions: ")[1])
            money = asked[0]["answer"] == "money"
            found = {
                "page": 1,
                "quote": QUOTE if money else TEXT,
                "value": "22" if money else "yes",
                "currency": "USD" if money else None,
            }
            left_out = kind == "strong" and body["model"] == CHEAP
            answers = [] if left_out else [{"id": a["id"], **found} for a in asked]
            reply = {"answers": answers, "not_stated": []}
        return httpx2.Response(200, json=message(reply))

    return handle


def after(real: Callable[..., Awaitable[Any]], then: Callable[[Any], None]) -> Any:
    async def wrapped(*args: Any, **kwargs: Any) -> Any:
        result = await real(*args, **kwargs)
        then(result)
        return result

    return wrapped


def lose_the_answer(_: Any) -> None:
    raise psycopg.OperationalError("the commit was saved, but its answer was lost")


def make_cuts(patch: pytest.MonkeyPatch, kind: str, cut: str) -> None:
    armed = False  # the call of this kind is under way
    real_reserve, real_claim, real_settle = claude.reserve, claude.claim, claude.settle
    real_inner, real_say = spending._reserve, steps.Steps._say  # pyright: ignore[reportPrivateUsage]

    async def reserve(conn: Any, scope: str, purpose: str, model: str, *a: Any, **k: Any) -> Any:
        nonlocal armed
        armed = is_target(kind, purpose, model)
        result = await real_reserve(conn, scope, purpose, model, *a, **k)
        if armed and cut == "reserved":
            die()
        if armed and cut == "lost_reserve":
            lose_the_answer(None)
        return result

    async def inner(*args: Any) -> Any:
        result = await real_inner(*args)
        if armed and cut == "before_reserve":
            die()  # inside the transaction, which is never committed
        return result

    async def claim(*args: Any) -> None:
        await real_claim(*args)
        if armed and cut == "claimed":
            die()
        if armed and cut == "lost_claim":
            lose_the_answer(None)

    async def settle(*args: Any, **kwargs: Any) -> None:
        if armed and cut == "replied":
            die()
        await real_settle(*args, **kwargs)
        if armed and cut == "saved":
            die()
        if armed and cut == "lost_reply":
            lose_the_answer(None)

    patch.setattr(claude, "reserve", reserve)
    patch.setattr(spending, "_reserve", inner)
    patch.setattr(claude, "claim", claim)
    patch.setattr(claude, "settle", settle)

    said = "Wrote the explanation" if kind == "explain" else "found proof"

    async def say(self: Any, conn: Any, step: Any, text: str, *args: Any) -> None:
        if cut == "before_event" and said in text:
            die()
        await real_say(self, conn, step, text, *args)
        if cut == "before_checkpoint" and said in text:
            die()

    patch.setattr(steps.Steps, "_say", say)
    real_save, real_finish = runs._save, runs._finish  # pyright: ignore[reportPrivateUsage]

    async def save(*args: Any) -> None:
        if cut == "checkpointed":
            die()
        await real_save(*args)
        if cut == "reported":
            die()

    async def finish(conn: Any, run_id: str, status: str, error: str | None = None) -> None:
        if cut == "before_report" and status == "done":
            die()  # the report is inserted, and nothing of it is committed
        await real_finish(conn, run_id, status, error)

    patch.setattr(runs, "_save", save)
    patch.setattr(runs, "_finish", finish)
    if cut == "before_commit":
        patch.setattr(ai, "close_price_calls", after(ai.close_price_calls, lambda _: die()))
    if cut == "committed":
        patch.setattr(job, "_check", after(job._check, lambda _: die()))  # pyright: ignore[reportPrivateUsage]


async def child(mode: str, url: str, kind: str, cut: str, receipts: Path) -> None:
    patch = pytest.MonkeyPatch()
    for name, value in settings().items():
        patch.setenv(name, value)
    patch.setenv("ANTHROPIC_API_KEY", "made-up")
    patch.setattr(auth, "transport", Clerk().transport)
    fake = provider(kind, cut, receipts)
    real = claude._client  # pyright: ignore[reportPrivateUsage]
    patch.setattr(
        claude,
        "_client",
        lambda key: real(key).with_options(
            http_client=DefaultAsyncHttpxClient(transport=httpx2.MockTransport(fake))
        ),
    )
    if kind == "price":
        await price_check(patch, mode, url, cut)
        return

    world = World()

    async def read_pages(conn: Any, requests: list[PageRequest]) -> list[Page]:
        with (receipts.parent / "pages_read").open("a") as log:
            log.write("x")
        return [
            Page(
                url=r.url,
                settings=r.settings,
                status="ok",
                # After a restart the page is another, and must not be what is read or checked.
                sections=[Section(heading=None, text=TEXT if mode == "start" else "Changed.")],
                fetched_at=datetime.now(UTC),
            )
            for r in requests
        ]

    world.products[1].sources = [
        Source(url="https://beta.example.com/docs", kind="page", covers="docs")
    ]
    patch.setattr(prices, "list_products", world.list_products)
    patch.setattr(prices, "refresh", world.refresh)
    patch.setattr(reader, "read_pages", read_pages)
    patch.setattr(stories, "fetch_stories", world.fetch_stories)
    make_cuts(patch, kind, cut)
    if mode == "start":
        async with connect(url) as conn:
            asked = request(product_ids=["beta"])
            await save_project(conn, asked.project)
            run = await save_run(conn, asked)
        await workflow.start_run(run.id, url, A)
    else:
        await workflow.resume_unfinished_runs(url)
    await asyncio.gather(*runs._tasks.values())  # pyright: ignore[reportPrivateUsage]


async def price_check(patch: pytest.MonkeyPatch, mode: str, url: str, cut: str) -> None:
    """The real daily job about an invented vendor. `start` first reads its pages as listed."""
    listed = vendors.parse(VENDORS)
    web = Web(
        pages={
            PRICES: PRICING,
            "https://acme.example.com/docs": "# Connecting\nDirect connections keep session locks.",
            job.RATES_URL: "<Cube time='2026-12-02'><Cube currency='USD' rate='1.20'/></Cube>",
        }
    )
    for module in (job, store):
        patch.setattr(module, "listings", lambda: listed)
    patch.setattr(job, "read_pages", web.read_pages)
    async with connect(url) as conn:
        if mode == "start":
            await job.run(conn)
        web.edit("$20 / month", QUOTE)
        web.now = web.now.replace(day=3 if mode == "start" else 4)
        if mode == "start":
            make_cuts(patch, "price", cut)
        for line in await job.run(conn):
            print(line)


# --- In the test ------------------------------------------------------------------------------


class Case:
    def __init__(self, url: str, kind: str, cut: str, folder: Path) -> None:
        self.url, self.kind, self.cut, self.folder = url, kind, cut, folder
        self.receipts = folder / "receipts"
        self.receipts.mkdir()

    def process(self, mode: str, cut: str) -> subprocess.Popen[str]:
        args = [mode, self.url, self.kind, cut, str(self.receipts)]
        return subprocess.Popen(
            [sys.executable, "-m", "tests.workflow.test_paid_crash", *args],
            cwd=Path(__file__).parents[2],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )

    def run(self, mode: str, cut: str, ends: int = 0) -> str:
        process = self.process(mode, cut)
        said = process.communicate(timeout=60)[0]
        assert process.returncode == ends, said
        return said

    def resume_twice_at_once(self) -> str:
        both = [self.process("resume", "none") for _ in range(2)]
        said = [p.communicate(timeout=60)[0] for p in both]
        assert [p.returncode for p in both] == [0, 0], said
        return "".join(said)

    def sent(self) -> int:
        """Requests of the kind that was cut."""
        purpose = "expla" if self.kind == "explain" else "facts"
        model = STRONG if self.kind == "strong" else CHEAP
        return [json.loads(f.read_text()) for f in self.receipts.iterdir()].count([purpose, model])

    def sql(self, query: str) -> list[tuple[Any, ...]]:
        with psycopg.connect(self.url) as conn:
            return conn.execute(query.encode()).fetchall()


# What the cut leaves behind: what is sent in the end, and how the run ends.
SENT_ONCE = ["before_reserve", "reserved", "saved", "before_event", "before_checkpoint"]
AFTER_ALL = ["checkpointed", "before_report", "reported"]
UNSURE = {"claimed": 0, "during_send": 0, "accepted": 1, "replied": 1}
# The process lives on, and the run ends there and then.
LOST_ANSWER = {"lost_reserve": 0, "lost_claim": 0, "lost_reply": 1}


@pytest.mark.parametrize("kind", ["facts", "strong", "explain"])
@pytest.mark.parametrize("cut", [*SENT_ONCE, *AFTER_ALL, *UNSURE, "timeout", *LOST_ANSWER])
def test_a_run_cut_off(db_url: str, tmp_path: Path, kind: str, cut: str) -> None:
    case = Case(db_url, kind, cut, tmp_path)
    case.run("start", cut, 0 if cut in [*LOST_ANSWER, "timeout"] else DIED)
    case.resume_twice_at_once()
    sent = UNSURE.get(cut, LOST_ANSWER.get(cut, 1))
    assert case.sent() == sent

    [(status, error)] = case.sql("select status, error from runs")
    calls = case.sql("select state, estimate_usd, actual_usd, reply::text, purpose from ai_calls")
    reports = case.sql("select report from reports")
    events = case.sql("select event->>'step', event->>'message' from run_events")
    assert len(events) == len(set(events))
    assert not case.sql("select 1 from run_inputs")
    assert {state for state, *_ in calls} <= {"closed", "unsure"}
    assert all(reply is None for *_, reply, _ in calls)
    # One row and one charge for each request, and none for what was never sent.
    unsure = [estimate for state, estimate, *_ in calls if state == "unsure"]
    maybe = cut in UNSURE or cut == "lost_claim"  # a row whose request may have gone out
    if cut == "timeout":  # the run goes on to its end, and sends nothing more
        maybe = True
        later = {"facts": 0, "strong": 0, "explain": 0}[kind]
        assert len([*case.receipts.iterdir()]) == 1 + (kind != "facts") + later
    assert len(calls) == len([*case.receipts.iterdir()]) + (maybe and not sent)

    if maybe:
        assert (status, error, reports) == ("failed", LOST, [])
        assert len(unsure) == 1 and unsure[0] > 0
        assert asyncio.run(reconciliation(case.url)) == unsure[0]
    else:
        assert not unsure and asyncio.run(reconciliation(case.url)) is None
        if cut in LOST_ANSWER:
            assert status == "failed" and not reports
        else:
            assert (status, error) == ("done", None)
            [(report,)] = reports
            postgres = report["products"][0]["plans"][0]["features"]["postgres"]
            assert postgres["status"] == "verified"
            assert report["explanation"]
            # The pages of the first try, not read again.
            assert (tmp_path / "pages_read").read_text() == "x"


async def reconciliation(url: str) -> Decimal | None:
    async with connect(url) as conn:
        [(run_id, owner)] = await (await conn.execute("select id, owner_id from runs")).fetchall()
        run = await workflow.get_run(conn, run_id, owner)
        assert run
        if run.reconciliation_estimate_usd is not None:
            assert run.cost_usd >= run.reconciliation_estimate_usd  # part of it, not on top
        return run.reconciliation_estimate_usd


@pytest.mark.parametrize("cut", ["http500", "refused"])
@pytest.mark.parametrize("kind", ["facts", "strong", "explain"])
def test_a_definite_failure_leaves_it_unknown_and_the_run_goes_on(
    db_url: str, tmp_path: Path, kind: str, cut: str
) -> None:
    case = Case(db_url, kind, cut, tmp_path)
    case.run("start", cut)
    assert case.sql("select status, error from runs") == [("done", None)]
    [(report,)] = case.sql("select report from reports")
    if kind == "explain":
        assert report["explanation"] is None
    else:
        # A fact nobody proved is left out, and so stays unknown.
        assert "postgres" not in report["products"][0]["plans"][0]["features"]
    assert case.sql("select distinct state from ai_calls") == [("closed",)]


PRICE_SENT_ONCE = ["before_reserve", "reserved", "saved", "before_commit", "committed"]


@pytest.mark.parametrize("cut", [*PRICE_SENT_ONCE, *UNSURE, *LOST_ANSWER])
def test_a_price_check_cut_off(db_url: str, tmp_path: Path, cut: str) -> None:
    case = Case(db_url, "price", cut, tmp_path)
    case.run("start", cut, 0 if cut in LOST_ANSWER else DIED)
    # One after the other. At once, the second can ask after the first has saved and closed: an open
    # gap, which tests/ai/test_paid_attempts.py shows.
    said = case.run("resume", "none") + case.run("resume", "none")
    # A reservation whose answer was lost was never claimed, so it is made again and sent once.
    sent = UNSURE.get(cut, {"lost_claim": 0}.get(cut, 1))
    assert case.sent() == sent == len([*case.receipts.iterdir()])
    published = case.sql(
        "select plan #>> '{prices,0,price,value,amount}' from plan_versions "
        "where plan_id = 'acme-db/small' and state = 'published'"
    )
    calls = case.sql("select state, reply::text from ai_calls")
    assert len(calls) == 1
    if cut in UNSURE or cut == "lost_claim":
        assert published == [("20",)]
        assert calls[0][0] in ("dispatching", "unsure")
        assert "may have been charged, and it was not sent again" in said
    else:
        assert published == [("22",)], said
        assert calls == [("closed", None)]


if __name__ == "__main__":
    mode, url, kind, cut, receipts = sys.argv[1:]
    os.environ["DATABASE_URL"] = url
    asyncio.run(child(mode, url, kind, cut, Path(receipts)))
