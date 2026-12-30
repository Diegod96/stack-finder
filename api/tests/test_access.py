"""What gets in, whose data it is about, and how much may be asked. Every request goes through
gate.py, and nothing in the app is replaced."""

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Callable
from typing import Any
from unittest.mock import AsyncMock
from urllib.parse import unquote

import httpx
import psycopg
import pytest
from fastapi.routing import APIRoute
from psycopg.types.json import Jsonb

from stack_finder import auth, hints, projects, stories, workflow
from stack_finder.app import app
from stack_finder.auth import internal
from stack_finder.db import Conn
from stack_finder.sample import sample_report
from stack_finder.shapes import METRICS, Project, ProjectSource
from stack_finder.workflow import runs, steps

from .conftest import save_project, start
from .people import A_ID, INTERNAL_TOKEN, ORIGIN, A, B, only, our_worker, the_page
from .workflow.conftest import World, body, finished, request, two_days_ago, world
from .workflow.test_run import everything

__all__ = ["world"]  # a fixture

SIZES = [size.model_dump(mode="json") for size in sample_report().sizes]
SIZE = SIZES[0]
HINTS = {"size": SIZE, "tab": "tab-one-0001", "turn": 1, "hints": {"sizes": SIZES}}
DESCRIPTION = {"kind": "description", "text": "A Postgres app"}
type Call = tuple[str, str, dict[str, Any] | None]


class Clock:
    """Starts now, and only moves when told."""

    def __init__(self) -> None:
        self.now = time.time()

    def time(self) -> float:
        return self.now

    monotonic = time


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr(auth, "time", clock)
    return clock


@pytest.fixture(autouse=True)
def database(db_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", db_url)


def calls(project_id: str = "p1", run_id: str = "r") -> list[Call]:
    """One good call to every route for the page."""
    return [
        ("GET", "/api/categories", None),
        ("GET", "/api/products", None),
        ("GET", "/api/reports", None),
        ("GET", f"/api/projects/{project_id}", None),
        ("GET", f"/api/sizes?project_id={project_id}&category=database", None),
        ("GET", f"/api/runs/{run_id}", None),
        ("GET", f"/api/reports/{run_id}", None),
        ("GET", "/api/reports/demo", None),
        ("GET", "/api/reports/sample", None),
        ("POST", "/api/decide", {"report_id": run_id, "size": SIZE}),
        ("POST", "/api/decide", {"report_id": "sample", "size": SIZE}),
        ("POST", "/api/decide", {"report_id": run_id} | HINTS),
        ("POST", "/api/decide", {"report_id": "sample"} | HINTS),
        ("POST", "/api/projects", DESCRIPTION),
        ("POST", "/api/run-preflight", body(request()) | {"project_id": project_id}),
        ("POST", "/api/runs", body(request()) | {"project_id": project_id}),
    ]


INSIDE: list[Call] = [("GET", "/api/health", None), ("GET", "/api/unfinished-runs", None)]


async def statuses(client: httpx.AsyncClient, calls: list[Call]) -> list[int]:
    return [(await client.request(how, url, json=sent)).status_code for how, url, sent in calls]


async def until(done: Callable[[], object]) -> None:
    async with asyncio.timeout(20):
        while True:
            if done():
                return
            await asyncio.sleep(0.005)


async def until_it_has_a_session(db: Conn) -> None:
    async with asyncio.timeout(20):
        while not (await db.execute("select from runs where session_id is not null")).rowcount:
            await db.commit()
            await asyncio.sleep(0.005)


async def written(db: Conn) -> int:
    """Rows that a request could have added."""
    tables = ("projects", "runs", "imports", "ai_calls", "run_events", "page_cache")
    each = " + ".join(f"(select count(*) from {name})" for name in tables)
    row = await (await db.execute(f"select {each}".encode())).fetchone()
    await db.commit()
    assert row
    return row[0]


# --- Every route --------------------------------------------------------------


def test_every_route_is_for_the_page_or_for_our_worker_and_is_called_below() -> None:
    def needs(dependant: Any) -> set[Any]:
        return {dependant.call}.union(*(needs(d) for d in dependant.dependencies))

    routes = [r for r in app.routes if isinstance(r, APIRoute)]
    assert len(routes) == len(app.routes)  # so no /docs
    for inside, tried in ((False, calls()), (True, INSIDE)):
        theirs = [r for r in routes if (internal in needs(r.dependant)) is inside]
        guarded = {(how, r.path) for r in theirs for how in r.methods or ()}
        reached = {
            (how, next(r.path for r in routes if r.path_regex.match(url.split("?")[0])))
            for how, url, _ in tried
        }
        assert guarded == reached


async def test_whose_data_it_is(db: Conn, db_url: str, world: World) -> None:
    run = await finished(db, (await start(db, request(), db_url=db_url)).id)
    mine = calls(run_id=run.id)
    before = await written(db)
    async with the_page() as client:
        # Without the Worker's own proof, or with something else in its place, nobody gets in.
        for proof in (None, "", INTERNAL_TOKEN, "Bearer ", "Bearer x", f"bearer {INTERNAL_TOKEN}"):
            client.headers["authorization"] = proof or ""
            if proof is None:
                del client.headers["authorization"]
            assert await statuses(client, [*mine, *INSIDE]) == [401] * (len(mine) + 2)
        client.headers["authorization"] = f"Bearer {INTERNAL_TOKEN}"
        # No owner, as when the only one is disabled, and two.
        for active in ((), (A, B)):
            only(db_url, *active)
            assert await statuses(client, mine) == [503] * len(mine)
        assert await written(db) == before

        only(db_url, B)
        theirs = await statuses(client, mine)
        # A start is refused as one that was checked for A, once the project is not found.
        fixed = [200 if "p1" not in str(c) and run.id not in str(c) else 404 for c in mine]
        assert theirs == fixed and fixed.count(404) == 8
        assert (await client.get("/api/reports")).json() == []
        only(db_url, A)
        recent = (await client.get("/api/reports")).json()
        assert [item["id"] for item in recent] == [run.id]
        assert set(recent[0]) == {"id", "name", "category", "created_at"}
        assert await statuses(client, mine) == [202 if c[1] == "/api/runs" else 200 for c in mine]


async def test_a_database_where_nobody_ever_was(monkeypatch: pytest.MonkeyPatch, db: Conn) -> None:
    await db.execute("delete from members")
    await db.commit()
    async with the_page() as client, our_worker() as ours:
        assert await statuses(client, calls()) == [503] * len(calls())
        assert await statuses(ours, INSIDE) == [200, 200]
    assert await written(db) == 0


async def test_our_workers_own_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    async with our_worker() as client:
        ours = await client.get("/api/health")
        assert ours.status_code == 200 and ours.json() == {"build": "build-1", "ownership": 1}
        assert (await client.get("/api/unfinished-runs")).json() == []
        monkeypatch.delenv("STACK_FINDER_BUILD_ID")
        assert (await client.get("/api/health")).status_code == 503
        client.headers["authorization"] = "Bearer x"
        assert await statuses(client, INSIDE) == [401, 401]


async def test_an_internal_route_needs_the_gates_own_mark() -> None:
    """The gate saw a page address, so the route is not for it, even when the router reads its path
    as an internal one."""
    said: list[Any] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: Any) -> None:
        said.append(message)

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/health",
        "raw_path": b"/api/categories",
        "query_string": b"",
        "headers": [(b"authorization", f"Bearer {INTERNAL_TOKEN}".encode())],
    }
    await app(scope, receive, send)
    assert said[0]["status"] == 401 and said[1]["body"] == b'{"detail":"Not allowed"}'


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Everything that Postgres is asked, also what psycopg adds, and each new connection."""
    said: list[str] = []
    real = psycopg.AsyncConnection.connect
    add, run = psycopg.AsyncConnection._exec_command, psycopg.AsyncCursor.execute  # pyright: ignore[reportPrivateUsage, reportUnknownMemberType, reportUnknownVariableType]

    async def connect(*args: Any, **more: Any) -> Any:
        said.append("connect")
        return await real(*args, **more)

    def command(self: Any, query: Any, *args: Any) -> Any:
        said.append(query.decode().lower())
        return add(self, query, *args)

    async def execute(self: Any, query: Any, *args: Any, **more: Any) -> Any:
        text = " ".join(str(query).split())
        said.append("member" if "select m.id from members m where" in text else text)
        return await run(self, query, *args, **more)

    monkeypatch.setattr(psycopg.AsyncConnection, "connect", connect)
    monkeypatch.setattr(psycopg.AsyncConnection, "_exec_command", command)
    monkeypatch.setattr(psycopg.AsyncCursor, "execute", execute)
    return said


async def test_what_each_request_asks_the_database(
    db: Conn, db_url: str, world: World, asked: list[str]
) -> None:
    run = await finished(db, (await start(db, request(), db_url=db_url)).id)
    once, twice = ["connect", "member"], ["connect", "member", ..., "member"]
    write = ["connect", "member", ..., "begin", "member", "commit", "member"]  # begins when used
    async with the_page() as client, our_worker() as cloud:
        for how, url, sent, wanted in (
            ("GET", "/api/categories", None, once),
            ("GET", "/api/sizes", None, once),
            ("GET", "/api/reports/sample", None, once),
            ("POST", "/api/decide", {"report_id": "sample", "size": SIZE}, once),
            ("GET", "/api/sizes?project_id=p1&category=database", None, twice),
            ("GET", f"/api/runs/{run.id}", None, twice),
            ("GET", f"/api/reports/{run.id}", None, twice),
            ("POST", "/api/decide", {"report_id": run.id, "size": SIZE}, twice),
            ("POST", "/api/projects", DESCRIPTION, [*write, *write]),
        ):
            asked.clear()
            assert (await client.request(how, url, json=sent)).status_code == 200
            steps = [q if q in ("connect", "member", "begin", "commit") else ... for q in asked]
            short = [q for n, q in enumerate(steps) if q is not ... or steps[n - 1] is not ...]
            assert short == wanted, (url, asked)
        asked.clear()
        assert (await cloud.get("/api/unfinished-runs")).json() == []
        # Whether this database may be used comes first.
        assert len(asked) == 4 and "for update of r skip locked" in asked[2]


async def test_the_question_every_thirty_seconds_does_not_read_all_runs(
    db: Conn, db_url: str, asked: list[str]
) -> None:
    await save_project(db, request().project)
    await db.execute(
        "insert into runs (id, request, status, owner_id, project_id, session_id) select "
        "n, '{\"project\": {\"id\": \"p1\"}}', 'done', %s, 'p1', 's' "
        "from generate_series(1, 5000) n",
        [A_ID],
    )
    await db.execute("analyze runs")
    await db.commit()
    asked.clear()
    assert await workflow.resume_unfinished_runs(db_url) == []
    for query, given in ((asked[2], [[], None, "why"]), (asked[3], [[]])):
        text = str(await (await db.execute(f"explain {query}".encode(), given)).fetchall())
        assert text.count("runs_running") == 1 and "Seq Scan on runs" not in text, text


async def test_saying_who_you_are_changes_nothing() -> None:
    """A token of a person may still come from an older Worker. Nobody reads it."""
    stray = ("x-stack-user-token", "canary")
    said = [
        [stray],
        [stray, stray],
        [("x-stack-user-token", "")],
        [("x-user-id", B.subject), ("x-owner-id", str(A_ID)), ("cookie", "__session=canary")],
    ]
    async with the_page() as client:
        for more in said:
            url = "/api/reports/sample?subject=user_b"
            assert (await client.get(url, headers=more)).status_code == 200
            assert (await client.get("/api/health", headers=more)).status_code == 200
        who = {"issuer": A.issuer, "subject": A.subject, "owner_id": str(A_ID)}
        for url, sent in (("runs", body(request())), ("projects", DESCRIPTION)):
            assert (await client.post(f"/api/{url}", json=sent | who)).status_code == 422
        del client.headers["authorization"]
        for more in said:
            assert (await client.get("/api/reports/sample", headers=more)).status_code == 401
        bearer = ("authorization", f"Bearer {INTERNAL_TOKEN}")
        for second in ("Bearer x", bearer[1]):
            sent = [bearer, ("authorization", second)]
            doubled = httpx.Request("GET", "http://test/api/health", headers=sent)
            assert (await client.send(doubled)).status_code == 401


@pytest.mark.parametrize(
    ("name", "value"),
    [
        *((name, value) for name in ("API_INTERNAL_TOKEN", "APP_ORIGIN") for value in ("", " ")),
        ("APP_ORIGIN", f"{ORIGIN}/"),
        ("APP_ORIGIN", "localhost:43210"),
        ("APP_ORIGIN", "*"),
        ("APP_ORIGIN", "http://[localhost"),
    ],
    ids=lambda value: value[:12],
)
async def test_nobody_gets_in_until_everything_is_set_up(
    name: str, value: str, db: Conn, db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    await save_project(db, request().project)
    await db.execute(
        "insert into runs (id, request, status, owner_id, project_id, session_id) "
        "values ('r', '{\"project\": {\"id\": \"p1\"}}', 'running', %s, 'p1', 'sess_a')",
        [A_ID],
    )
    await db.commit()
    monkeypatch.setenv(name, value)
    async with app.router.lifespan_context(app), the_page() as client:
        assert (await client.get("/api/reports/sample")).status_code == 401
        del client.headers["origin"]
        client.headers.update({"authorization": "Bearer "} if not value else {})
        assert await statuses(client, INSIDE) == [401, 401]
        left = await db.execute("select from runs where status = 'running'")
        assert left.rowcount == 1  # not ended because of our mistake
    assert world.untouched()


# --- What a request may look like ---------------------------------------------


@pytest.mark.parametrize(
    "origin",
    [
        [],
        [""],
        ["null"],
        ["https://localhost:43210"],
        ["http://localhost"],
        ["http://localhost:43211"],
        [f"{ORIGIN}/"],
        [f"{ORIGIN}.example.com"],
        [ORIGIN, ORIGIN],
    ],
)
async def test_a_write_from_another_page(origin: list[str], db: Conn) -> None:
    async with the_page() as client:
        del client.headers["origin"]
        assert (await client.get("/api/categories")).status_code == 200
        for how, url, sent in calls():
            if how == "POST":
                sending = [("origin", value) for value in origin]
                answer = await client.post(url, json=sent, headers=sending)
                assert answer.status_code == 403
    assert await written(db) == 0


async def test_a_write_has_a_limit_however_it_is_sent(
    db: Conn, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = json.dumps(DESCRIPTION).encode()
    exact = text + b" " * (131_072 - len(text))
    sent = 0

    async def pieces(whole: bytes, size: int = 1000) -> AsyncIterator[bytes]:
        nonlocal sent
        for at in range(0, len(whole), size):
            sent += len(whole[at : at + size])
            yield whole[at : at + size]

    async with the_page() as client:
        client.headers["content-type"] = "application/json"
        for url in ("projects", "runs", "decide"):
            for whole in (exact + b" ", exact * 9):
                assert (await client.post(f"/api/{url}", content=whole)).status_code == 413
                sent = 0
                assert (await client.post(f"/api/{url}", content=pieces(whole))).status_code == 413
                assert sent <= 131_072 + 1000  # it stopped reading
        assert await written(db) == 0
        assert (await client.post("/api/projects", content=exact)).status_code == 200
        assert (await client.post("/api/projects", content=pieces(exact))).status_code == 200
        # The longest description there can be, in the widest letters there are.
        long = json.dumps(DESCRIPTION | {"text": "😀" * 20_000}, ensure_ascii=False).encode()
        assert (await client.post("/api/projects", content=long)).status_code == 200


async def test_the_largest_real_edit_fits(db: Conn) -> None:
    project = request().project
    needs = [project.needs[0].model_copy(update={"id": f"need-{n}"}) for n in range(200)]
    await save_project(db, project.model_copy(update={"needs": needs}))
    edits = [{"id": need.id, "level": "must", "max_usd_per_month": None} for need in needs]
    async with the_page() as client:
        sent = {"project_id": "p1", "category": "database", "size": SIZE, "needs": edits}
        try:
            assert (await client.post("/api/runs", json=sent)).status_code == 202
        finally:
            await workflow.stop_background_runs()


async def test_an_address_has_a_limit() -> None:
    async with the_page() as client:
        for length, status in ((8_192, 200), (8_193, 413)):
            url = f"/api/categories?{'x' * length}"
            assert (await client.get(url)).status_code == status


@pytest.mark.parametrize(
    ("content", "sent", "status"),
    [
        (b"\x1f\x8b", {"content-encoding": "gzip"}, 415),
        (b"{}", {"content-encoding": "identity"}, 415),
        (b"{}", {"content-type": "text/plain"}, 415),
        (b"{}", {"content-type": "application/x-www-form-urlencoded"}, 415),
        (b"{}", {"content-type": ""}, 415),
        (b"", {}, 422),
        (b"{", {}, 422),
        (b'"\xff"', {}, 400),
        (b"[" * 100_000, {}, 400),
        (b'{"kind": "description", "text": "canary\\u0000"}', {}, 422),
        (b'{"kind": "description", "text": "canary\\ud800"}', {}, 422),
        (b'{"kind": "canary", "text": ""}', {}, 422),
    ],
)
async def test_a_write_that_makes_no_sense(
    content: bytes, sent: dict[str, str], status: int, db: Conn
) -> None:
    async with the_page() as client:
        client.headers.update({"content-type": "application/json"} | sent)
        answer = await client.post("/api/projects", content=content)
        assert answer.status_code == status, answer.text
        assert answer.json()["detail"] and "canary" not in answer.text
        assert (await db.execute("select from projects")).rowcount == 0


@pytest.mark.parametrize(
    ("kinds", "status"),
    [
        (["application/json"], 200),
        (["Application/JSON; charset=utf-8"], 200),
        ([], 415),
        (["application/json", "application/json"], 415),
        (["application/json", "text/plain"], 415),
        (["text/plain", "application/json"], 415),
        (["application/json, application/json"], 415),
        (["application/json; charset=utf-8, text/plain"], 415),
        (["application/jsonp"], 415),
    ],
)
async def test_a_write_says_once_that_it_is_json(kinds: list[str], status: int, db: Conn) -> None:
    async with the_page() as client:
        sent = [("content-type", kind) for kind in kinds]
        content = json.dumps(DESCRIPTION).encode()
        answer = await client.post("/api/projects", content=content, headers=sent)
        assert answer.status_code == status, answer.text
        assert (await db.execute("select from projects")).rowcount == (status == 200)


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/docs",
        "/openapi.json",
        "/api",
        "/api/",
        "/api/categories/",
        "/api//categories",
        "//api/categories",
        "/api/./categories",
        "/api/x/../categories",
        "/api/%63ategories",
        "/api/reports/..%2fcategories",
        "/api/reports/%2e%2e",
        "/api/reports/sample%00",
        "/api/reports/sample;a=b",
        "/api/runs/r/progress-grant",
        "/API/categories",
        "/health",
        "/api/health/",
        "/api/%68ealth",
    ],
)
async def test_an_address_that_is_not_ours(path: str) -> None:
    """Sent to the app as it is, because httpx would tidy it up."""
    said: list[Any] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"{}"}

    async def send(message: Any) -> None:
        said.append(message)

    for how in ("GET", "POST"):
        sent = {"authorization": f"Bearer {INTERNAL_TOKEN}", "origin": ORIGIN}
        sent |= {"content-type": "application/json"}
        scope = {
            "type": "http",
            "method": how,
            "path": unquote(path),
            "raw_path": path.encode(),
            "query_string": b"",
            "headers": [(name.encode(), value.encode()) for name, value in sent.items()],
        }
        said.clear()
        await app(scope, receive, send)
        assert said[0]["status"] == 404 and said[1]["body"] == b'{"detail":"Not Found"}'
        assert (b"cache-control", b"no-store") in said[0]["headers"]


async def test_only_the_listed_methods() -> None:
    async with the_page() as client:
        for how in ("PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"):
            assert (await client.request(how, "/api/categories")).status_code == 404
        assert (await client.get("/api/decide")).status_code == 404
        assert (await client.post("/api/categories", json={})).status_code == 404
        # A letter that Postgres cannot keep is a wrong request, not a fault of ours.
        odd = await client.get("/api/sizes?project_id=%00&category=database")
        assert odd.status_code == 422


# --- When the owner changes meanwhile -----------------------------------------


async def test_an_owner_who_is_disabled_is_out_at_once(db_url: str) -> None:
    async with the_page() as client:
        assert (await client.get("/api/categories")).status_code == 200
        only(db_url)
        assert (await client.get("/api/categories")).status_code == 503
        only(db_url, A)
        assert (await client.get("/api/categories")).status_code == 200


# Who is active then. Each time the answer that was for A alone is no longer given.
OTHERS = {"nobody": (), "two": (A, B), "someone else": (B,)}


@pytest.mark.parametrize("then", OTHERS)
async def test_access_that_ends_during_a_long_read(
    then: str,
    db: Conn,
    db_url: str,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = await finished(db, (await start(db, request(), db_url=db_url)).id)
    reading, go_on = asyncio.Event(), asyncio.Event()
    real = workflow.get_report

    async def slow(*args: Any) -> Any:
        found = await real(*args)
        reading.set()
        await go_on.wait()
        return found

    async def slow_import(source: ProjectSource) -> Project:
        reading.set()
        await go_on.wait()
        return request().project.model_copy(update={"id": "new"})

    monkeypatch.setattr(workflow, "get_report", slow)
    monkeypatch.setattr(projects, "read_project", slow_import)
    sent = {"report_id": run.id, "size": SIZE}
    async with the_page() as client:
        asking = [
            asyncio.create_task(client.get(f"/api/reports/{run.id}")),
            asyncio.create_task(client.post("/api/decide", json=sent)),
            asyncio.create_task(client.post("/api/projects", json=DESCRIPTION)),
        ]
        await reading.wait()
        await asyncio.sleep(0.1)
        only(db_url, *OTHERS[then])
        go_on.set()
        answers = [await task for task in asking]
    # What was imported is not A's any more, and the next owner does not get it either.
    assert [a.status_code for a in answers] == [503, 503, 503]
    assert not any("beta" in a.text for a in answers)
    saved = await db.execute("select owner_id from projects where id = 'new'")
    assert await saved.fetchall() == []


async def test_hints_for_a_private_report_are_not_given_to_another_owner(
    db: Conn,
    db_url: str,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = await finished(db, (await start(db, request(), db_url=db_url)).id)
    reached, go_on = asyncio.Event(), asyncio.Event()
    real = hints.let_others_first

    async def slow() -> None:
        reached.set()
        await go_on.wait()
        await real()

    monkeypatch.setattr(hints, "let_others_first", slow)
    sent = {"report_id": run.id, "size": SIZE} | HINTS
    async with the_page() as client:
        asking = asyncio.create_task(client.post("/api/decide", json=sent))
        await reached.wait()
        only(db_url, B)
        go_on.set()
        answer = await asking
    assert answer.status_code == 503
    assert list(answer.json()) == ["detail"] and "hints" not in answer.text
    assert "beta" not in answer.text


# --- How much one person may ask ----------------------------------------------


async def test_the_121st_request_in_a_minute(clock: Clock, asked: list[str]) -> None:
    async with the_page() as client, the_page() as other_tab:
        for n in range(120):
            clock.now += 0.25
            url = "/api/categories" if n % 2 else "/api/reports/nope"
            assert (await client.get(url)).status_code == (200 if n % 2 else 404)
        asked.clear()
        assert await statuses(other_tab, calls()) == [429] * len(calls())
        assert not asked  # refused before any work
        assert (await other_tab.get("/api/health")).status_code == 200  # which counts apart
        clock.now += 30.3  # only the first is now over a minute old
        assert (await client.get("/api/categories")).status_code == 200
        assert (await client.get("/api/categories")).status_code == 429


async def test_ten_imports_a_day(db: Conn, db_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    read = AsyncMock(side_effect=projects.ProjectNotReadable("It is empty"))
    monkeypatch.setattr(projects, "read_project", read)
    async with the_page() as client:
        # Together, so that counting them cannot be raced. Not readable still counts.
        answers = [client.post("/api/projects", json=DESCRIPTION) for _ in range(13)]
        got = sorted(a.status_code for a in await asyncio.gather(*answers))
        assert got == [422] * 10 + [429] * 3 and read.await_count == 10
        only(db_url, B)  # who has their own ten
        assert (await client.post("/api/projects", json=DESCRIPTION)).status_code == 422
        only(db_url, A)
        await db.execute("update imports set day = day - 1")
        await db.commit()
        assert (await client.post("/api/projects", json=DESCRIPTION)).status_code == 422
        assert (await client.post("/api/projects", json={"kind": "site"})).status_code == 422
    used = await db.execute("select used from imports where owner_id = %s order by day", [A_ID])
    assert await used.fetchall() == [(10,), (1,)]  # a request that makes no sense is not one


@pytest.mark.parametrize(("meanwhile", "then"), [("nothing", 200), ("disabled", 503)])
async def test_a_call_that_waited_for_its_turn_is_checked_after_it(
    meanwhile: str, then: int, db_url: str
) -> None:
    turns = auth._turns  # pyright: ignore[reportPrivateUsage]
    async with the_page() as client, our_worker() as ours:
        for _ in range(auth.CALLS_AT_ONCE):
            await turns.acquire()
        paths = ("sizes", "categories", "products", "reports/sample")
        asked = [asyncio.create_task(client.get(f"/api/{path}")) for path in paths]
        await until(lambda: len(turns._waiters or ()) == len(paths))
        gone = asyncio.create_task(client.get("/api/products"))
        await until(lambda: len(turns._waiters or ()) == len(paths) + 1)
        gone.cancel()
        assert (await ours.get("/api/unfinished-runs")).status_code == 200  # never waits here
        if meanwhile == "disabled":
            only(db_url)
        for _ in range(auth.CALLS_AT_ONCE):
            turns.release()
        assert [r.status_code for r in await asyncio.gather(*asked)] == [then] * len(paths)


async def test_nobody_waits_for_ever(db: Conn, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auth, "A_TURN_MAY_TAKE_S", 0.05)
    monkeypatch.setattr(auth, "_turns", asyncio.Semaphore(0))
    before = await written(db)
    async with the_page() as client:
        assert await statuses(client, calls()) == [503] * len(calls())
    assert await written(db) == before


# --- Runs, which go on without the person -------------------------------------


@pytest.mark.parametrize("then", ["nobody", "someone else"])
async def test_a_run_that_waited_for_its_turn_is_checked_after_it(
    then: str,
    db: Conn,
    db_url: str,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(runs, "_turns", asyncio.Semaphore(1))
    await save_project(db, request().project)
    world.slow_pages = {"alpha": asyncio.Event()}
    async with the_page() as client:
        started = [await client.post("/api/runs", json=body(request())) for _ in range(2)]
        assert [answer.status_code for answer in started] == [202, 202]
        first, second = (answer.json()["id"] for answer in started)
        await until(lambda: world.pages_read == 1)
        async with our_worker() as ours:  # both are still ours to finish
            assert (await ours.get("/api/unfinished-runs")).json() == [first, second]
        only(db_url, *OTHERS[then])
        world.slow_pages["alpha"].set()
        run = await finished(db, second)
    assert run.status == "failed" and run.error and "access" in run.error and not run.events
    assert world.pages_read == 1 and world.asked == {"alpha": 1}  # only for the first one
    assert not (await db.execute("select from ai_calls")).rowcount
    # Coming back does not bring it back, whoever asks and however late.
    only(db_url, A)
    await db.execute("update runs set created_at = created_at - interval '2 min'")
    await db.commit()
    before = await everything(db)
    assert await workflow.resume_unfinished_runs(db_url) == []
    assert await everything(db) == before and world.asked == {"alpha": 1}


@pytest.mark.parametrize("then", ["nobody", "someone else"])
async def test_a_run_pays_for_nothing_more_once_its_owner_is_out(
    then: str, db: Conn, db_url: str, world: World
) -> None:
    await save_project(db, request().project)
    world.slow_pages = {"beta": asyncio.Event(), "gamma": asyncio.Event()}
    async with the_page() as client:
        id = (await client.post("/api/runs", json=body(request()))).json()["id"]
    await until(lambda: world.pages_read == 3)  # one tool is paid for, two are being read
    only(db_url, *OTHERS[then])
    for ready in world.slow_pages.values():
        ready.set()
    run = await finished(db, id)
    assert run.status == "failed" and run.error and "access" in run.error and run.report is None
    costs = await (await db.execute("select purpose from ai_calls")).fetchall()
    assert costs == [("facts:alpha",)] and not world.explained and not world.stories_read
    await db.commit()

    only(db_url, A)  # which does not bring it back
    await workflow.stop_background_runs()
    assert await workflow.resume_unfinished_runs(db_url) == []


@pytest.mark.parametrize(
    ("moment", "done"),
    [
        ("Alpha: reading its pages", (0, 0, 0, 0)),
        ("Reading prices again", (3, 0, 0, 0)),
        ("Wrote the explanation", (3, 1, 1, 0)),
    ],
)
async def test_a_run_reads_nothing_more_once_its_owner_is_out(
    moment: str,
    done: tuple[int, ...],
    db: Conn,
    db_url: str,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for listed in world.products:
        listed.plans[0].prices_checked_at = two_days_ago()
    say = steps.add_event

    async def out_at_that_moment(conn: Conn, run_id: str, step: Any, message: str, *_: Any):
        await say(conn, run_id, step, message)
        if message.startswith(moment):
            only(db_url)

    monkeypatch.setattr(steps, "add_event", out_at_that_moment)
    run = await finished(db, (await start(db, request(), db_url=db_url)).id)
    assert run.status == "failed" and run.error and "access" in run.error
    assert run.report is None
    did = (world.pages_read, len(world.refreshed), world.explained, world.stories_read)
    assert did == done


async def test_no_report_is_saved_once_the_owner_is_out(
    db: Conn,
    db_url: str,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def out_meanwhile(*_: Any) -> stories.FoundStories:
        only(db_url)
        return stories.FoundStories([], [])

    monkeypatch.setattr(stories, "fetch_stories", out_meanwhile)
    run = await finished(db, (await start(db, request(), db_url=db_url)).id)
    assert run.status == "failed" and run.error and "access" in run.error
    assert (await db.execute("select from reports")).rowcount == 0


async def test_a_run_waits_while_there_are_two_owners_and_pays_once(
    db: Conn, db_url: str, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(workflow.runs, "ASK_AGAIN_S", 0.01)
    real, looks = runs._check_starter, 0  # pyright: ignore[reportPrivateUsage]

    async def look(*args: Any) -> None:
        nonlocal looks
        looks += 1
        await real(*args)

    monkeypatch.setattr(runs, "_check_starter", look)
    world.slow_pages = {"beta": asyncio.Event(), "gamma": asyncio.Event()}
    started = await start(db, request(), db_url=db_url)
    await until(lambda: world.pages_read == 3)
    only(db_url, A, B)
    before = looks
    for ready in world.slow_pages.values():
        ready.set()
    await until(lambda: looks > before + 5)
    paid = await (await db.execute("select purpose from ai_calls")).fetchall()
    assert paid == [("facts:alpha",)]
    await db.commit()
    only(db_url, A)
    run = await finished(db, started.id)
    assert run.status == "done" and world.explained == 1
    assert world.asked == {"alpha": 1, "beta": 1, "gamma": 1}


async def test_a_run_that_was_never_told_to_work_does_none(
    db: Conn, db_url: str, world: World
) -> None:
    await db.execute("select pg_advisory_lock(hashtextextended('checkpoint tables', 0))")
    started = await start(db, request(), db_url=db_url)
    await until_it_has_a_session(db)
    await db.execute("update runs set session_id = null")
    await db.execute("select pg_advisory_unlock_all()")
    await db.commit()
    assert (await finished(db, started.id)).status == "failed"
    assert world.untouched()


async def test_an_owner_who_is_disabled_just_before_a_run_starts(
    db: Conn, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def meanwhile(*_: Any) -> Project:
        await db.execute("update members set disabled_at = now() where id = %s", [A_ID])
        await db.commit()
        return request().project

    await save_project(db, request().project)
    monkeypatch.setattr("stack_finder.app._project", meanwhile)
    async with the_page() as client:
        assert (await client.post("/api/runs", json=body(request()))).status_code == 503
    assert (await db.execute("select from runs")).rowcount == 0 and world.untouched()


# --- What we write down -------------------------------------------------------


async def test_no_secret_is_logged_saved_or_sent_back(
    db: Conn,
    world: World,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caplog.set_level(logging.DEBUG)
    await save_project(db, request().project)
    said: list[str] = []
    async with app.router.lifespan_context(app), the_page() as client:
        client.headers["x-stack-user-token"] = "canary"
        created = await client.post("/api/runs", json=body(request()))
        run = await finished(db, created.json()["id"])
        for how, url, sent in calls(run_id=run.id)[:-1]:
            said.append((await client.request(how, url, json=sent)).text)
        monkeypatch.setattr(workflow, "get_report", AsyncMock(side_effect=OSError("canary")))
        crashed = await client.get(f"/api/reports/{run.id}")
        assert crashed.status_code == 500
        said.append(crashed.text)
    assert "a request failed: OSError" in caplog.text and "test_access.py" not in said[-1]
    names = await db.execute("select tablename from pg_tables where schemaname = 'public'")
    for (name,) in await names.fetchall():
        rows = await db.execute(f"select t::text from {name} t".encode())
        said += [row for (row,) in await rows.fetchall()]
    everywhere = "\n".join([caplog.text, *said])
    for secret in ("canary", INTERNAL_TOKEN):
        assert secret not in everywhere
    assert "/api/reports/" not in caplog.text


async def test_a_saved_report_with_sizes_of_another_kind_decides_nothing(
    db: Conn, db_url: str, world: World
) -> None:
    run = await finished(db, (await start(db, request(), db_url=db_url)).id)
    assert run.report
    usage = {name: {"low": 1, "value": 1, "high": 1} for name in METRICS["email"]}
    old = {"name": "launch", "label": "Launch", "usage": usage}
    async with the_page() as client:
        sent = {"report_id": run.id, "size": run.report.sizes[0].model_dump(mode="json")}
        assert (await client.post("/api/decide", json=sent)).status_code == 200
        await db.execute(
            "update reports set report = jsonb_set(report, '{sizes,2}', %s)", [Jsonb(old)]
        )
        await db.commit()
        assert (await client.get(f"/api/reports/{run.id}")).status_code == 200
        wrong = await client.post("/api/decide", json=sent)
        assert wrong.status_code == 422 and "another kind" in wrong.json()["detail"]
