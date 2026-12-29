"""One batch must say exactly what the page was told when it asked each question by itself."""

import asyncio
import re
from collections.abc import Awaitable, Callable
from decimal import Decimal
from pathlib import Path
from typing import Any, get_args

import httpx
import psycopg
import pytest

from stack_finder import app as api
from stack_finder import auth, hints
from stack_finder.auth import Principal
from stack_finder.categories import SLIDERS
from stack_finder.prices.vendors import listings
from stack_finder.sample import demo_report, sample_report
from stack_finder.shapes import (
    BudgetTest,
    Category,
    Decision,
    DecisionInputs,
    Estimate,
    Report,
)
from stack_finder.sizes import sizes_for

from .people import ISSUER, A, B, acting_as, headers
from .test_access import Clock, until

TAB = "tab-one-0001"
type Json = dict[str, Any]
type Ask = Callable[[Json], Awaitable[Json]]


@pytest.fixture(autouse=True)
def database(db_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", db_url)


@pytest.fixture
def worked_out(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The size's name for each time the rules ran."""
    done: list[str] = []
    real = api.rules.decide

    def decide(*args: Any) -> Decision:
        done.append(args[1].size.name)
        return real(*args)

    monkeypatch.setattr(api.rules, "decide", decide)
    return done


def dumped(shape: Any) -> Any:
    return shape.model_dump(mode="json")


def edits(needs: list[Json]) -> list[Json]:
    """As in web/src/api.ts: only what the person said."""
    return [
        {
            "id": n["id"],
            "level": n["level"],
            "max_usd_per_month": n["test"].get("max_usd_per_month"),
        }
        for n in needs
        if n["source"] == "person" and not n["question"] and n["level"] != "unknown"
    ]


def primary(inputs: Json, report_id: str = "sample", tab: str | None = TAB, turn: int = 1) -> Json:
    said = {"needs": edits(inputs["needs"]), "size": inputs["size"]}
    return {
        "report_id": report_id,
        "tab": tab,
        "turn": turn if tab else None,
        "preferred_plan_id": inputs["preferred_plan_id"],
    } | said


async def one_by_one(report: Json, decision: Json, sizes: list[Json], ask: Ask) -> list[Json]:
    """What the page did before there were batches: a call of its own for each hint."""
    inputs = decision["inputs"]
    now = inputs["size"]
    start = next(s for s in report["sizes"] if s["name"] == now["name"])
    found: list[Json] = []

    async def add(kind: str, about: str, change: Json) -> None:
        said = await ask(primary(inputs | change, report["id"], tab=None))
        flip = kind in ("below", "above")
        found.append({"kind": kind, "about": about, "flip": None, "decision": None})
        found[-1] |= {"flip": said["flip"]} if flip else {"decision": said}

    def level(needs: list[Json], id: str, new: str) -> list[Json]:
        change = {"level": new, "source": "person", "question": None}
        return [n | change if n["id"] == id else n for n in needs]

    web = Path(__file__).parents[2] / "web/src/categories"
    lists = " ".join(p.read_text() for p in web.glob("*.ts"))
    metrics = next(
        m for m in re.findall(r"sliders: \[(.*?)\]", lists) if SLIDERS[inputs["category"]][0] in m
    )
    for metric in re.findall(r"\w+", metrics):
        value = now["usage"][metric]["value"]
        begun = start["usage"][metric]
        exact = {
            m: {"value": e["value"], "low": e["value"], "high": e["value"]}
            for m, e in now["usage"].items()
        }
        for kind, side in (
            ("below", {"low": min(begun["low"], value)}),
            ("above", {"high": max(begun["high"], value)}),
        ):
            if value not in side.values():
                usage = exact | {metric: exact[metric] | side}
                await add(kind, metric, {"size": now | {"usage": usage}})
    matters = [n for n in inputs["needs"] if inputs["category"] in n["categories"]]
    for need in matters:
        if need["question"] and need["test"]["type"] == "feature":
            await add("yes", need["id"], {"needs": level(inputs["needs"], need["id"], "must")})
            await add("no", need["id"], {"needs": level(inputs["needs"], need["id"], "not_needed")})
    for size in sizes:
        if size["name"] != now["name"]:
            await add("size", size["name"], {"size": size})
    budgets = [n for n in matters if n["test"]["type"] == "budget" and n["level"] == "must"]
    if decision["outcome"] == "no_verified_fit" and budgets:
        needs = inputs["needs"]
        for budget in budgets:
            needs = level(needs, budget["id"], "not_needed")
        await add("no_budget", "", {"needs": needs})
    return found


def with_two_budgets(report: Report) -> Report:
    needs = report.decision.inputs.needs
    budget = next(n for n in needs if isinstance(n.test, BudgetTest))
    needs.append(budget.model_copy(update={"id": "budget-2"}))
    return report


def with_questions(report: Report, count: int) -> Report:
    """So many open yes-or-no questions, each about the same thing."""
    needs = report.decision.inputs.needs
    asked = next(n for n in needs if n.id == "backups")
    needs.remove(asked)
    needs += [asked.model_copy(update={"id": f"backups-{n}"}) for n in range(count)]
    return report


def change(inputs: Json, how: str) -> None:
    """What a person did before these hints."""
    usage = inputs["size"]["usage"]
    needs = {n["id"]: n for n in inputs["needs"]}
    said = {"source": "person", "question": None}
    match how:
        case "one amount":
            usage["transfer_gb"] = {"value": 13.37, "low": 13.37, "high": 13.37}
        case "nothing below":
            for metric in ("memory_gb", "storage_gb", "transfer_gb"):
                usage[metric] = dict.fromkeys(("value", "low", "high"), usage[metric]["low"])
        case "past the range":
            usage["transfer_gb"] = {"value": 400, "low": 400, "high": 400}
        case "under the range":
            usage["transfer_gb"] = {"value": 0.001, "low": 0.001, "high": 0.001}
        case "budgets that fit":
            for id in needs:
                if id.startswith("budget"):
                    test = {"type": "budget", "max_usd_per_month": 9999}
                    needs[id] |= said | {"level": "must", "test": test}
        case "settled":
            needs["backups"] |= said | {"level": "nice"}
        case "nothing fits":
            for id in needs:
                if id.startswith("budget"):
                    test = {"type": "budget", "max_usd_per_month": 0.01}
                    needs[id] |= said | {"level": "must", "test": test}
            needs["backups"] |= said | {"level": "must"}
        case _:
            assert how == "as it was"


@pytest.mark.parametrize(
    "how",
    [
        "as it was",
        "one amount",
        "nothing below",
        "past the range",
        "under the range",
        "budgets that fit",
        "settled",
        "chose a plan",
        "nothing fits",
    ],
)
async def test_a_batch_says_the_same_as_each_question_by_itself(
    how: str, monkeypatch: pytest.MonkeyPatch, worked_out: list[str]
) -> None:
    saved = with_two_budgets(sample_report())
    monkeypatch.setitem(api.FIXED, "sample", lambda: saved)
    report = dumped(saved)
    inputs = report["decision"]["inputs"]
    if how == "chose a plan":
        inputs["preferred_plan_id"] = saved.decision.pick
    else:
        change(inputs, how)
    # Another size was edited too, and then left. Switching to it must count that edit.
    sizes = [inputs["size"] if s["name"] == inputs["size"]["name"] else s for s in report["sizes"]]
    sizes[-1]["usage"]["memory_gb"] = {"value": 5, "low": 5, "high": 5}
    async with acting_as(A) as client:

        async def ask(sent: Json) -> Json:
            answer = await client.post("/api/decide", json=sent)
            assert answer.status_code == 200, answer.text
            return answer.json()

        decision = await ask(primary(inputs))
        assert (decision["outcome"] == "no_verified_fit") == (how == "nothing fits")
        wanted = await one_by_one(report, decision, sizes, ask)
        worked_out.clear()
        # The other tab's edits do not matter here, and the order of the sizes neither.
        got = await ask(primary(decision["inputs"]) | {"hints": {"sizes": sizes[::-1]}})
        assert sorted(map(str, got["hints"])) == sorted(map(str, wanted))
        assert got["next_page"] is None
        assert len(worked_out) == len(wanted)  # not the decision itself again
        kinds = [h["kind"] for h in got["hints"]]
        assert ("no_budget" in kinds) == (how == "nothing fits")
        assert ("yes" in kinds) == (how not in ("settled", "nothing fits"))
        assert ("below" in kinds) == (how != "nothing below")

        # Without that decision, as after a restart, it is worked out once more, if it matters.
        for tab in ("tab-two-0002", TAB):
            worked_out.clear()
            sent = primary(decision["inputs"], tab=tab) | {"hints": {"sizes": sizes}}
            hints._tabs.clear()  # pyright: ignore[reportPrivateUsage]
            again = await ask(sent)
            assert sorted(map(str, again["hints"])) == sorted(map(str, wanted))
            assert len(worked_out) == len(wanted) + (how in ("nothing fits", "budgets that fit"))


@pytest.mark.parametrize("fits", [True, False])
@pytest.mark.parametrize("category", get_args(Category))
async def test_each_kind_of_tool_says_the_same_in_a_batch(
    category: Category, fits: bool, monkeypatch: pytest.MonkeyPatch, worked_out: list[str]
) -> None:
    """With the real tools in the lists, a real project's needs, and every size edited."""
    demo = demo_report()
    products = [x.product for x in listings().values() if x.product.category == category]
    sizes = [
        size.model_copy(
            update={
                "usage": {
                    m: Estimate(low=e.value * by, value=e.value * by, high=e.value * by)
                    if m in SLIDERS[category]
                    else e
                    for m, e in size.usage.items()
                }
            }
        )
        for size, by in zip(
            sizes_for(category), (Decimal("1.5"), Decimal("0.7"), Decimal("1.3")), strict=True
        )
    ]
    needs = demo.decision.inputs.needs
    if not fits:
        test = BudgetTest(max_usd_per_month=Decimal("0"))
        must = {"level": "must", "source": "person", "question": None, "test": test}
        needs = [n.model_copy(update=must) if isinstance(n.test, BudgetTest) else n for n in needs]
    inputs = DecisionInputs(category=category, needs=needs, size=sizes[1])
    saved = demo.model_copy(
        update={
            "products": products,
            "sizes": sizes_for(category),
            "decision": api.rules.decide(products, inputs, sizes_for(category), demo.created_at),
        }
    )
    monkeypatch.setitem(api.FIXED, "demo", lambda: saved)
    report = dumped(saved)
    async with acting_as(A) as client:

        async def ask(sent: Json) -> Json:
            answer = await client.post("/api/decide", json=sent)
            assert answer.status_code == 200, answer.text
            return answer.json()

        decision = await ask(primary(report["decision"]["inputs"], "demo"))
        # A login service can cost nothing at this size.
        assert (decision["outcome"] == "pick") == (fits or category == "logins")
        edited = [dumped(size) for size in sizes]
        wanted = await one_by_one(report, decision, edited, ask)
        worked_out.clear()
        got, page = list[Json](), 0
        while page is not None:
            asks = {"hints": {"sizes": edited, "page": page}}
            said = await ask(primary(decision["inputs"], "demo") | asks)
            got, page = got + said["hints"], said["next_page"]
        assert sorted(map(str, got)) == sorted(map(str, wanted))
        assert len(worked_out) == len(wanted)


def test_the_sliders_are_those_of_the_page() -> None:
    web = Path(__file__).parents[2] / "web/src/categories"
    found = " ".join(p.read_text() for p in sorted(web.glob("*.ts")))
    lists = {tuple(re.findall(r"\w+", m)) for m in re.findall(r"sliders: \[(.*?)\]", found)}
    assert lists == set(SLIDERS.values())


async def test_more_than_24_come_in_pages(
    monkeypatch: pytest.MonkeyPatch, worked_out: list[str]
) -> None:
    report = with_questions(sample_report(), 20)  # 40 answers, 2 sizes and 5 sides of a slider
    monkeypatch.setitem(api.FIXED, "sample", lambda: report)
    sent = primary(dumped(report.decision.inputs))
    wanted = {"sizes": dumped(report)["sizes"]}
    async with acting_as(A) as client:
        pages: list[Json] = []
        for page in (0, 1, 0):
            worked_out.clear()
            answer = await client.post(
                "/api/decide", json=sent | {"hints": wanted | {"page": page}}
            )
            assert answer.status_code == 200
            pages.append(answer.json())
            assert len(worked_out) == len(pages[-1]["hints"]) <= 24
        assert [p["next_page"] for p in pages] == [1, None, 1]
        assert pages[2] == pages[0]
        about = [(h["kind"], h["about"]) for p in pages[:2] for h in p["hints"]]
        assert len(about) == len(set(about)) == 47
        worked_out.clear()
        answer = await client.post("/api/decide", json=sent | {"hints": wanted | {"page": 2}})
        assert answer.status_code == 422 and not worked_out


async def test_a_page_that_cannot_be_there_costs_no_work(
    monkeypatch: pytest.MonkeyPatch, worked_out: list[str]
) -> None:
    """Whether the last hint counts, the one without a budget, depends on the answer itself."""
    # 24 without it: 2 sizes, 18 answers and 4 sides, as one amount is at the end of its range.
    report = with_questions(sample_report(), 9)
    monkeypatch.setitem(api.FIXED, "sample", lambda: report)
    inputs = dumped(report.decision.inputs)
    inputs["size"]["usage"]["transfer_gb"] = {"value": 2, "low": 2, "high": 2}
    sizes = dumped(report)["sizes"]
    for fits in (True, False):
        need = {"id": "budget", "level": "must", "max_usd_per_month": 9999 if fits else 0.01}
        sent = primary(inputs) | {"needs": [need]}

        async def ask(page: int, body: Json = sent) -> httpx.Response:
            hints._tabs.clear()  # pyright: ignore[reportPrivateUsage]
            worked_out.clear()
            wanted = {"hints": {"sizes": sizes, "page": page}}
            return await client.post("/api/decide", json=body | wanted)

        async with acting_as(A) as client:
            for page in (2, 3, 100):
                assert (await ask(page)).status_code == 422
                assert not worked_out
            first = await ask(0)
            assert len(first.json()["hints"]) == 24 and len(worked_out) == 25
            assert first.json()["next_page"] == (None if fits else 1)
            last = await ask(1)
            assert last.status_code == (422 if fits else 200)
            assert len(worked_out) == (1 if fits else 2)
            if not fits:
                assert [h["kind"] for h in last.json()["hints"]] == ["no_budget"]


async def test_an_answer_that_a_newer_edit_passed_is_not_what_its_hints_go_by(
    monkeypatch: pytest.MonkeyPatch, worked_out: list[str]
) -> None:
    """Two budgets, and the first of them is answered last."""
    report = dumped(sample_report())
    inputs = report["decision"]["inputs"]

    def budget(usd: float, turn: int) -> Json:
        need = {"id": "budget", "level": "must", "max_usd_per_month": usd}
        return primary(inputs, turn=turn) | {"needs": [need]}

    real, held, go = api.check_member, asyncio.Event(), asyncio.Event()

    async def check_member(who: Principal) -> None:
        await real(who)
        if not held.is_set():
            held.set()
            await go.wait()

    monkeypatch.setattr(api, "check_member", check_member)
    async with acting_as(A) as client:
        old = asyncio.create_task(client.post("/api/decide", json=budget(0.01, turn=1)))
        await held.wait()
        new = await client.post("/api/decide", json=budget(9999, turn=2))
        go.set()
        outcomes = [answer.json()["outcome"] for answer in (await old, new)]
        assert outcomes[0] == "no_verified_fit" != outcomes[1]
        worked_out.clear()
        wanted = {"hints": {"sizes": report["sizes"]}}
        hinted = await client.post("/api/decide", json=budget(9999, turn=3) | wanted)
        assert hinted.status_code == 200
        assert len(worked_out) == len(hinted.json()["hints"])  # not that answer once more


async def test_only_one_edit_and_its_three_sizes_can_be_sent(worked_out: list[str]) -> None:
    report = dumped(sample_report())
    sent, sizes = primary(report["decision"]["inputs"]), report["sizes"]
    no_usage = [*sizes[:2], sizes[2] | {"usage": {"emails": sizes[2]["usage"]["vcpu"]}}]
    async with acting_as(A) as client:
        for wrong in (
            {"hints": {"sizes": sizes[:2]}},
            {"hints": {"sizes": [*sizes, sizes[0]]}},
            {"hints": {"sizes": [sizes[0], sizes[0], sizes[1]]}},
            {"hints": {"sizes": no_usage}},
            {"hints": {"sizes": sizes, "page": -1}},
            {"hints": {"sizes": sizes, "page": 1}},
            {"hints": {"sizes": sizes, "variants": [sent]}},
            {"hints": [sent, sent]},
            {"hints": {"sizes": sizes}, "tab": None},
            {"hints": {"sizes": sizes}, "tab": None, "turn": None},
            {"hints": {"sizes": sizes}, "turn": None},
            {"hints": {"sizes": sizes}, "turn": -1},
            {"hints": {"sizes": sizes}, "tab": "x"},
            {"hints": {"sizes": sizes}, "needs": [{"id": "nobody", "level": "must"}]},
        ):
            assert (await client.post("/api/decide", json=sent | wrong)).status_code == 422, wrong
    assert not worked_out


def slow_down(monkeypatch: pytest.MonkeyPatch, at: int) -> tuple[asyncio.Event, list[str]]:
    """Tells when that many answers were worked out, and what each was about."""
    reached, done, real = asyncio.Event(), list[str](), api.decided

    def decided(report: Report, request: Any) -> Decision:
        done.append(f"{request.size.name} {request.size.usage['transfer_gb'].value}")
        if len(done) == at:
            reached.set()
        return real(report, request)

    monkeypatch.setattr(api, "decided", decided)
    return reached, done


async def test_a_newer_edit_stops_a_batch_of_24_halfway(monkeypatch: pytest.MonkeyPatch) -> None:
    """The browser gave up on it, but nothing told us."""
    report = with_questions(sample_report(), 20)
    monkeypatch.setitem(api.FIXED, "sample", lambda: report)
    inputs = dumped(report.decision.inputs)
    wanted = {"hints": {"sizes": dumped(report)["sizes"]}}
    edited = primary(inputs | {"size": inputs["size"] | {"usage": dict(inputs["size"]["usage"])}})
    edited["size"]["usage"]["transfer_gb"] = {"value": 11, "low": 11, "high": 11}
    reached, done = slow_down(monkeypatch, at=12)
    async with acting_as(A) as client:
        old = asyncio.create_task(client.post("/api/decide", json=primary(inputs) | wanted))
        await reached.wait()
        # Neither the same person's other tab nor someone else's edit stops it.
        other = await client.post("/api/decide", json=edited | {"tab": "tab-two-0002"})
        assert other.status_code == 200 and not old.done()
        before = len(done)
        new = await client.post("/api/decide", json=edited)
        assert new.status_code == 200
        assert done[-1] == "side_project 11"
        assert len(done) <= before + 2  # at most one hint was already on its way
        stopped = await old
        assert stopped.status_code == 409 and list(stopped.json()) == ["detail"]
        assert done[-1] == "side_project 11" and len(done) < 24
        # And its place is free at once, for the hints of the new edit.
        hinted = await client.post("/api/decide", json=edited | wanted)
        assert hinted.status_code == 200 and len(hinted.json()["hints"]) == 24


async def test_no_hint_is_worked_out_while_someone_waits_for_an_answer(
    worked_out: list[str],
) -> None:
    report = dumped(sample_report())
    sent = primary(report["decision"]["inputs"]) | {"hints": {"sizes": report["sizes"]}}
    async with acting_as(A) as client:
        with hints.first():
            batch = asyncio.create_task(client.post("/api/decide", json=sent))
            await until(lambda: bool(hints._working))  # pyright: ignore[reportPrivateUsage]
            await asyncio.sleep(0.2)
            assert not worked_out
        assert (await batch).status_code == 200 and worked_out


async def test_what_others_ask_does_not_stop_a_batch(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each tab of each person counts by itself, also when two chose the same name."""
    report = dumped(sample_report())
    sent = primary(report["decision"]["inputs"]) | {"hints": {"sizes": report["sizes"]}}
    reached, _ = slow_down(monkeypatch, at=3)
    async with acting_as(A) as client, acting_as(B) as other:
        mine = asyncio.create_task(client.post("/api/decide", json=sent))
        await reached.wait()
        plain = {k: v for k, v in sent.items() if k != "hints"}
        for asks, body in ((other, plain), (client, plain | {"report_id": "demo"})):
            assert (await asks.post("/api/decide", json=body)).status_code == 200
        assert (
            await client.post("/api/decide", json=plain | {"tab": None, "turn": None})
        ).status_code == 200
        assert (await mine).status_code == 200


async def test_hints_that_are_asked_too_late_do_no_work(worked_out: list[str]) -> None:
    """They were sent before the edit, and come after its answer, while its own are worked out.
    So does the older edit itself. Only the page knows the order in which it sent them."""
    report = dumped(sample_report())
    wanted = {"hints": {"sizes": report["sizes"]}}
    old = primary(report["decision"]["inputs"])
    new = old | {"needs": [{"id": "backups", "level": "must"}], "turn": 4}
    async with acting_as(A) as client:
        for edit in (old, new):
            assert (await client.post("/api/decide", json=edit)).status_code == 200
        worked_out.clear()
        mine = asyncio.create_task(client.post("/api/decide", json=new | wanted | {"turn": 5}))
        await until(lambda: worked_out)
        for late in (old | wanted | {"turn": 2}, old | {"turn": 3}):
            assert (await client.post("/api/decide", json=late)).status_code == 409
        hinted = await mine
        assert hinted.status_code == 200 and len(worked_out) == len(hinted.json()["hints"])
        # Going back to the old edit is an edit too.
        again = old | {"turn": 6}
        assert (await client.post("/api/decide", json=again)).status_code == 200
        answer = await client.post("/api/decide", json=again | wanted | {"turn": 7})
        assert answer.status_code == 200


async def test_one_batch_at_a_time_for_a_person(monkeypatch: pytest.MonkeyPatch) -> None:
    report = dumped(sample_report())
    sent = primary(report["decision"]["inputs"]) | {"hints": {"sizes": report["sizes"]}}
    order, real = list[str](), hints.let_others_first

    async def let() -> None:
        task = asyncio.current_task()
        assert task
        order.append(task.get_name())
        await real()

    monkeypatch.setattr(hints, "let_others_first", let)

    async def ask(client: httpx.AsyncClient, name: str) -> int:
        sent_ = sent | {"tab": f"tab-{name}-0001"}
        return (await client.post("/api/decide", json=sent_)).status_code

    async with acting_as(A) as a, acting_as(B) as b, acting_as(A) as again:
        again.headers = headers(Principal(ISSUER, "user_b", "sess_b_2"))  # B, signed in twice
        tasks = [
            asyncio.create_task(ask(c, name), name=name)
            for c, name in ((b, "b1"), (again, "b2"), (b, "b3"), (a, "a1"))
        ]
        assert await asyncio.gather(*tasks) == [200] * 4
    each = len(order) // 4
    of_b = [name for name in order if name[0] == "b"]
    assert [len(set(of_b[n : n + each])) for n in range(0, len(of_b), each)] == [1, 1, 1]
    assert order.index("a1") < order.index("b1") + 2 * each  # A does not wait for all of B's


async def test_waiting_for_another_batch_ends(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hints, "ANOTHER_MAY_TAKE_S", 0.01)
    report = dumped(sample_report())
    sent = primary(report["decision"]["inputs"]) | {"hints": {"sizes": report["sizes"]}}
    async with hints.batch(A), acting_as(A) as client:
        assert (await client.post("/api/decide", json=sent)).status_code == 503
        plain = {k: v for k, v in sent.items() if k != "hints"}
        assert (await client.post("/api/decide", json=plain)).status_code == 200
    async with acting_as(A) as client:
        assert (await client.post("/api/decide", json=sent)).status_code == 200


@pytest.fixture
def quick(clock: Clock, monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """The limits do not depend on what is said."""
    monkeypatch.setattr(hints, "time", clock)
    ready, asked = sample_report().decision, list[Any]()

    def decided(_: Report, request: Any) -> Decision:
        asked.append(request)
        return ready

    monkeypatch.setattr(api, "decided", decided)
    return asked


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr(auth, "time", clock)
    return clock


async def test_the_41st_batch_in_a_minute(clock: Clock, quick: list[Any]) -> None:
    report = dumped(sample_report())
    plain = primary(report["decision"]["inputs"])
    sent = plain | {"hints": {"sizes": report["sizes"]}}
    async with acting_as(A) as client, acting_as(B) as other:
        for n in range(40):
            clock.now += 0.5
            wrong = {"needs": [{"id": "nobody", "level": "must"}]} if n % 4 == 0 else {}
            got = await client.post("/api/decide", json=sent | wrong)  # these are not given back
            assert got.status_code == (422 if wrong else 200)
        quick.clear()
        for tab in (TAB, "tab-two-0002"):
            refused = await client.post("/api/decide", json=sent | {"tab": tab})
            assert refused.status_code == 429 and not quick
        assert (await client.post("/api/decide", json=plain)).status_code == 200
        assert (await other.post("/api/decide", json=sent)).status_code == 200
        client.headers = headers(A) | {"x-stack-user-token": later(clock, 40.6)}
        assert (await client.post("/api/decide", json=sent)).status_code == 200
        assert (await client.post("/api/decide", json=sent)).status_code == 429


async def test_the_121st_request_also_when_some_were_batches(
    clock: Clock, quick: list[Any]
) -> None:
    report = dumped(sample_report())
    plain = primary(report["decision"]["inputs"])
    sent = plain | {"hints": {"sizes": report["sizes"]}}
    async with acting_as(A) as client:
        for n in range(120):
            clock.now += 0.25
            body = sent if n % 4 == 0 else plain
            assert (await client.post("/api/decide", json=body)).status_code == 200
        quick.clear()
        for body in (sent, plain):
            assert (await client.post("/api/decide", json=body)).status_code == 429
        assert not quick


def later(clock: Clock, seconds: float) -> str:
    from .people import token

    clock.now += seconds
    return token(A, exp=int(clock.now) + 60)


@pytest.mark.parametrize("how", ["revoked", "not a member"])
async def test_nothing_is_said_when_access_ends_during_a_batch(
    how: str, clerk: Any, db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = dumped(sample_report())
    sent = primary(report["decision"]["inputs"]) | {"hints": {"sizes": report["sizes"]}}
    reached, _ = slow_down(monkeypatch, at=2)
    async with acting_as(A) as client:
        asking = asyncio.create_task(client.post("/api/decide", json=sent))
        await reached.wait()
        if how == "revoked":
            clerk.status[A.session] = "revoked"
            auth._yes.clear()  # pyright: ignore[reportPrivateUsage]
        else:
            with psycopg.connect(db_url) as conn:
                conn.execute("update members set disabled_at = now() where subject = 'user_a'")
        refused = await asking
        assert refused.status_code == (401 if how == "revoked" else 403)
        assert list(refused.json()) == ["detail"]


def test_tabs_that_were_closed_are_forgotten(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = Clock()
    monkeypatch.setattr(hints, "time", clock)
    tabs = hints._tabs  # pyright: ignore[reportPrivateUsage]
    size = demo_report().decision.inputs.size
    for n in range(3):
        hints.newest(
            A, api.DecideRequest(report_id="demo", size=size, tab=f"tab-{n}-00001", turn=1)
        )
        clock.now += 20
    assert len(tabs) == 3
    hints.forget_old()
    assert [tab for *_, tab in tabs] == ["tab-1-00001", "tab-2-00001"]
