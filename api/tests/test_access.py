"""Who gets in, for how long, and how much they may ask. Nothing in the app is replaced: requests
carry signed tokens through gate.py, and only the network between us and Clerk is a stand-in."""

import asyncio
import gc
import json
import logging
import time
from collections.abc import AsyncIterator, Callable
from importlib import import_module
from typing import Any
from unittest.mock import AsyncMock
from urllib.parse import unquote

import httpx
import jwt
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import HTTPException
from fastapi.routing import APIRoute
from psycopg.types.json import Jsonb

from stack_finder import auth, projects, stories, workflow
from stack_finder.app import app
from stack_finder.auth import Principal, internal, signed_in
from stack_finder.db import Conn
from stack_finder.sample import sample_report
from stack_finder.shapes import METRICS, Project, ProjectSource
from stack_finder.workflow import runs, steps

from .conftest import save_project, start
from .people import (
    A_ID,
    CLERK_SECRET,
    INTERNAL_TOKEN,
    ISSUER,
    KEY,
    ORIGIN,
    STRANGER,
    A,
    B,
    C,
    Clerk,
    acting_as,
    headers,
    public_pem,
    settings,
    token,
)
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
    """One good call to every route for members."""
    return [
        ("GET", "/api/session", None),
        ("GET", "/api/categories", None),
        ("GET", "/api/products", None),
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


def test_every_route_is_for_members_or_for_our_worker_and_is_called_below() -> None:
    def needs(dependant: Any) -> set[Any]:
        return {dependant.call}.union(*(needs(d) for d in dependant.dependencies))

    routes = [r for r in app.routes if isinstance(r, APIRoute)]
    assert len(routes) == len(app.routes)  # so no /docs
    for guard, tried in ((signed_in, calls()), (internal, INSIDE)):
        theirs = [r for r in routes if guard in needs(r.dependant)]
        guarded = {(how, r.path) for r in theirs for how in r.methods or ()}
        reached = {
            (how, next(r.path for r in routes if r.path_regex.match(url.split("?")[0])))
            for how, url, _ in tried
        }
        assert guarded == reached
    assert all(needs(r.dependant) & {signed_in, internal} for r in routes)


async def test_who_gets_in(db: Conn, db_url: str, world: World, clerk: Clerk) -> None:
    run = await finished(db, (await start(db, request(), db_url=db_url)).id)
    mine = calls(run_id=run.id)
    before = await written(db)
    async with acting_as(A) as client:
        for who, status in ((None, 401), (STRANGER, 403), (C, 403)):
            client.headers = headers(who)
            assert await statuses(client, mine) == [status] * len(mine)
        # Without the Worker's own proof, or with something else in its place, nobody gets in.
        for proof in (None, "", INTERNAL_TOKEN, "Bearer ", f"Bearer {token(A)}", "Bearer x"):
            client.headers = headers(A) | {"authorization": proof or ""}
            if proof is None:
                del client.headers["authorization"]
            assert await statuses(client, [*mine, *INSIDE]) == [401] * (len(mine) + 2)
        assert await written(db) == before

        client.headers = headers(B)
        theirs = await statuses(client, mine)
        fixed = [200 if "p1" not in str(c) and run.id not in str(c) else 404 for c in mine]
        assert theirs == fixed and fixed.count(404) == 7
        client.headers = headers(A)
        assert await statuses(client, mine) == [202 if c[1] == "/api/runs" else 200 for c in mine]


async def test_our_workers_own_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    async with acting_as(None) as client:
        ours = await client.get("/api/health")
        assert ours.status_code == 200 and ours.json() == {"build": "build-1", "ownership": 1}
        assert (await client.get("/api/unfinished-runs")).json() == []
        monkeypatch.delenv("STACK_FINDER_BUILD_ID")
        assert (await client.get("/api/health")).status_code == 503
        client.headers = headers(A)  # never for a person, even a member
        assert await statuses(client, INSIDE) == [404, 404]
        client.headers = headers(None) | {"x-stack-user-token": ""}
        assert await statuses(client, INSIDE) == [404, 404]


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
        said.append("member" if "disabled_at" in text and "issuer" in text else text)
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
    async with acting_as(A) as client, acting_as(None) as cloud:
        for how, url, sent, wanted in (
            ("GET", "/api/session", None, once),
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


# --- Tokens -------------------------------------------------------------------

LATER = int(time.time()) + 3600
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.mark.parametrize(
    "changes",
    [
        {"key": OTHER_KEY},
        {"key": None, "alg": "none"},
        {"key": b"a shared secret that is long enough", "alg": "HS256"},
        {"alg": "RS512"},
        {"exp": str(LATER)},
        {"nbf": "1700000000"},
        {"iat": True},
        {"token_use": "access"},
        {"header": {"crit": ["b64"], "b64": True}},
        {"header": {"typ": "at+jwt"}},
        {"header": {"typ": None}},
        {"header": {"cat": None}},
        {"header": {"cat": "cl_other"}},
        {"cat": "cl_B7d4PD111AAA", "header": {"cat": None}},  # signed, but in the wrong place
        {"iss": "https://other.test.invalid"},
        {"azp": "http://localhost:43211"},
        {"azp": f"{ORIGIN}/"},
        {"aud": "convex"},
        {"aud": ["stack-finder", "convex"]},
        {"exp": 1_700_000_000},
        {"nbf": LATER},
        {"iat": LATER},
        {"v": 1},
        {"token_type": "m2m_token"},
        {"typ": "oauth_token"},
        {"sub": "mch_a"},
        {"sub": "user_a@example.com"},
        {"sid": "sess_a/../sess_b"},
        {"sid": ["sess_a"]},
        {"sid": "sess_"},
        {"sid": "sess_a-b"},
        {"sub": "user_\u00e9"},
        {"sts": "pending"},
        {"sts": ""},
        {"more": "x" * 4096},
        *({name: None} for name in ("exp", "iat", "nbf", "iss", "sub", "sid", "azp", "aud", "v")),
    ],
    ids=lambda changes: "-".join(changes),
)
async def test_a_token_that_is_not_a_session_of_this_app(
    changes: dict[str, Any], clerk: Clerk, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(auth, "connect", AsyncMock(side_effect=AssertionError("looked it up")))
    async with acting_as(A) as client:
        client.headers["x-stack-user-token"] = token(A, **changes)
        assert (await client.get("/api/reports/sample")).status_code == 401
    assert not clerk.asked


@pytest.mark.parametrize("act", [{"sub": "user_b"}, {}, "user_b", "", False, 0, None])
async def test_a_token_of_someone_signed_in_as_another(act: object) -> None:
    claims = jwt.decode(token(A), options={"verify_signature": False})
    headers = {"cat": "cl_B7d4PD111AAA"}
    assert auth.verify(jwt.encode(claims, KEY, "RS256", headers))
    assert auth.verify(jwt.encode(claims | {"act": act}, KEY, "RS256", headers)) is None


async def test_a_token_is_good_from_the_second_it_was_made_until_the_second_it_ends() -> None:
    now = int(time.time())
    assert auth.verify(token(A)) and auth.verify(token(A, iat=now, nbf=now, sts="active"))
    for early_or_late in (
        token(A, exp=now),
        token(A, exp=now - 1),
        token(A, iat=now + 5),
        token(A, nbf=now + 5),
    ):
        assert auth.verify(early_or_late) is None


async def test_saying_who_you_are_proves_nothing(clerk: Clerk) -> None:
    good = token(A)
    forged = {
        "x-user-id": A.subject,
        "x-owner-id": str(A_ID),
        "cookie": f"__session={good}",
        "x-clerk-user-id": A.subject,
    }
    async with acting_as(None) as client:
        url = "/api/reports/sample?subject=user_a"
        assert (await client.get(url, headers=forged)).status_code == 401
        head, payload, signature = good.split(".")
        for wrong in (
            "",
            "a.b.c",
            A.subject,
            f"Bearer {good}",
            f"{head}.{payload}.",
            "é",
            good[:-9],
        ):
            sent = [(b"x-stack-user-token", wrong.encode())]
            assert (await client.get(url, headers=sent)).status_code == 401
        swapped = f"{head}.{token(B).split('.')[1]}.{signature}"
        assert (await client.get(url, headers={"x-stack-user-token": swapped})).status_code == 401
        two = [("x-stack-user-token", good), ("x-stack-user-token", token(B))]
        assert (await client.get(url, headers=two)).status_code == 401
        bearer = ("authorization", f"Bearer {INTERNAL_TOKEN}")
        doubled = httpx.Request(
            "GET", "http://test/api/health", headers=[bearer, ("authorization", "Bearer x")]
        )
        assert (await client.send(doubled)).status_code == 401
    assert not clerk.asked
    who = {"issuer": A.issuer, "subject": A.subject, "owner_id": str(A_ID)}
    async with acting_as(B) as client:
        for url, sent in (("runs", body(request())), ("projects", DESCRIPTION)):
            assert (await client.post(f"/api/{url}", json=sent | who)).status_code == 422


def _ec_pem() -> str:
    key = ec.generate_private_key(ec.SECP256R1()).public_key()
    return key.public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo).decode()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        *((name, value) for name in list(settings())[:6] for value in ("", " ")),
        ("CLERK_JWT_KEY", "not a key"),
        ("CLERK_JWT_KEY", _ec_pem()),
        ("APP_ORIGIN", f"{ORIGIN}/"),
        ("APP_ORIGIN", "localhost:43210"),
        ("APP_ORIGIN", "*"),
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
    async with app.router.lifespan_context(app), acting_as(A) as client:
        assert (await client.get("/api/reports/sample")).status_code == 401
        client.headers = headers(None) | ({"authorization": "Bearer "} if not value else {})
        assert await statuses(client, INSIDE) == [401, 401]
        left = await db.execute("select from runs where status = 'running'")
        assert left.rowcount == 1  # not ended because of our mistake
    assert world.untouched()


async def test_a_key_on_one_line_works(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLERK_JWT_KEY", public_pem().replace("\n", "\\n"))
    async with acting_as(A) as client:
        assert (await client.get("/api/categories")).status_code == 200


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
async def test_a_write_from_another_page(origin: list[str], db: Conn, clerk: Clerk) -> None:
    async with acting_as(A) as client:
        del client.headers["origin"]
        assert (await client.get("/api/categories")).status_code == 200
        clerk.asked.clear()
        for how, url, sent in calls():
            if how == "POST":
                sending = [("origin", value) for value in origin]
                answer = await client.post(url, json=sent, headers=sending)
                assert answer.status_code == 403
    assert not clerk.asked and await written(db) == 0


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

    async with acting_as(A) as client:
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
    async with acting_as(A) as client:
        sent = {"project_id": "p1", "category": "database", "size": SIZE, "needs": edits}
        try:
            assert (await client.post("/api/runs", json=sent)).status_code == 202
        finally:
            await workflow.stop_background_runs()


async def test_an_address_has_a_limit() -> None:
    async with acting_as(A) as client:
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
    async with acting_as(A) as client:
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
    async with acting_as(A) as client:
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
        sent = headers(A) | {"content-type": "application/json"}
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
    async with acting_as(A) as client:
        for how in ("PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"):
            assert (await client.request(how, "/api/categories")).status_code == 404
        assert (await client.get("/api/decide")).status_code == 404
        assert (await client.post("/api/categories", json={})).status_code == 404
        # A letter that Postgres cannot keep is a wrong request, not a fault of ours.
        odd = await client.get("/api/sizes?project_id=%00&category=database")
        assert odd.status_code == 422


# --- How long it lasts --------------------------------------------------------


async def test_one_question_to_clerk_answers_for_ten_seconds(clerk: Clerk, clock: Clock) -> None:
    async with acting_as(A) as client, acting_as(B) as other:
        for _ in range(3):
            assert (await client.get("/api/categories")).status_code == 200
        assert clerk.asked == {"sess_a": 1}
        clerk.status["sess_a"] = "revoked"  # just after the answer was kept
        clock.now += 9.9
        assert (await client.get("/api/categories")).status_code == 200
        clock.now += 0.1
        assert await statuses(client, calls()) == [401] * len(calls())
        assert (await other.get("/api/categories")).status_code == 200


async def test_the_ten_seconds_start_when_we_ask(clerk: Clerk, clock: Clock) -> None:
    clerk.answering.clear()
    async with acting_as(A) as client:
        asking = asyncio.create_task(client.get("/api/categories"))
        await until(lambda: clerk.asked)
        clock.now += 9
        clerk.answering.set()
        assert (await asking).status_code == 200
        clerk.status["sess_a"] = "ended"
        clock.now += 1
        assert (await client.get("/api/categories")).status_code == 401


async def test_requests_that_arrive_together_share_a_question(clerk: Clerk) -> None:
    clerk.answering.clear()
    async with acting_as(A) as client, acting_as(B) as other:
        first = asyncio.create_task(client.get("/api/session"))
        asking = [asyncio.create_task(client.get("/api/categories")) for _ in range(20)]
        asking.append(asyncio.create_task(other.get("/api/categories")))
        await until(lambda: clerk.asked.total() == 2)
        await asyncio.sleep(0.05)
        first.cancel()  # the one that asked first gives up, and the rest still get their answer
        clerk.answering.set()
        assert {(await task).status_code for task in asking} == {200}
    assert clerk.asked == {"sess_a": 1, "sess_b": 1}


async def test_the_page_can_ask_how_long_it_may_go_on(clerk: Clerk, clock: Clock) -> None:
    ends = int(clock.now) + 45
    async with acting_as(A) as client:
        client.headers["x-stack-user-token"] = token(A, exp=ends)
        assert (await client.get("/api/categories")).status_code == 200
        for asked in (2, 3):  # never the answer that was kept
            session = await client.get("/api/session")
            assert session.json() == {"expires_at": ends} and clerk.asked["sess_a"] == asked
        clerk.status["sess_a"] = "revoked"
        assert (await client.get("/api/session")).status_code == 401
        assert (await client.get("/api/categories")).status_code == 401  # and it is forgotten
        clerk.status["sess_a"] = "active"
        assert (await client.get("/api/session")).status_code == 200
        clock.now = ends  # the token is over, though the session is not
        assert (await client.get("/api/categories")).status_code == 401


@pytest.mark.parametrize(
    "broken",
    [
        httpx.ConnectError("canary"),
        httpx.ReadTimeout("canary"),
        *(httpx.Response(code, text="canary") for code in (302, 401, 429, 500)),
        httpx.Response(200, text="canary"),
        httpx.Response(200, json=[]),
        httpx.Response(200, json={"id": "sess_a", "status": "active"}),
    ],
    ids=lambda broken: type(broken).__name__,
)
async def test_nobody_gets_in_while_clerk_cannot_say(
    broken: Any, clerk: Clerk, clock: Clock, caplog: pytest.LogCaptureFixture, db: Conn
) -> None:
    async with acting_as(A) as client:
        assert (await client.get("/api/categories")).status_code == 200
        clerk.broken = broken
        assert (await client.get("/api/session")).status_code == 503
        asked = clerk.asked["sess_a"]
        assert await statuses(client, calls()) == [503] * len(calls())  # nothing was kept
        assert clerk.asked["sess_a"] == asked + len(calls())  # and no refusal is kept either
        clerk.broken = None
        assert (await client.get("/api/categories")).status_code == 200
    assert "canary" not in caplog.text and await written(db) == 0


async def test_one_connection_to_clerk_for_all_questions(
    clerk: Clerk, monkeypatch: pytest.MonkeyPatch
) -> None:
    made: list[dict[str, Any]] = []
    sent: list[httpx.Request] = []

    class Client(httpx.AsyncClient):
        def __init__(self, **how: Any) -> None:
            made.append(how)
            super().__init__(**how)

    async def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        found = await clerk.transport.handle_async_request(request)
        found.headers["set-cookie"] = "canary=1; Domain=clerk.com; Path=/"
        return found

    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    monkeypatch.setattr(auth, "transport", httpx.MockTransport(answer))
    monkeypatch.setattr(httpx, "AsyncClient", Client)
    for opened in (1, 2):
        async with app.router.lifespan_context(app), acting_as(A) as client, acting_as(B) as other:
            for page in (client, other, client):
                assert (await page.get("/api/session")).status_code == 200
            ours = auth._http  # pyright: ignore[reportPrivateUsage]
            assert ours and not ours.is_closed and not ours.follow_redirects
        assert ours.is_closed and len(made) == opened  # and a new one when it starts again
    assert not made[0]["trust_env"] and made[0]["limits"].keepalive_expiry > auth.YES_LASTS_S
    # What was for one person is not in the next question, whoever that is about.
    assert [r.url.path[-6:] for r in sent] == ["sess_a", "sess_b", "sess_a"] * 2
    for each in sent:
        assert each.url.host == "api.clerk.com" and "cookie" not in each.headers


async def test_a_refusal_that_nobody_waits_for_is_not_logged(clerk: Clerk) -> None:
    said: list[dict[str, Any]] = []
    asyncio.get_running_loop().set_exception_handler(lambda _, about: said.append(about))
    clerk.answering.clear()
    clerk.status["sess_a"] = "revoked"
    asking = [asyncio.create_task(auth.check_session(A)) for _ in range(2)]
    await until(lambda: clerk.asked)
    while asking:  # and forget them, as Python only complains once nothing points at the question
        asking[0].cancel()
        await asyncio.gather(asking.pop(0), return_exceptions=True)
    clerk.answering.set()
    await until(lambda: not auth._asking)  # pyright: ignore[reportPrivateUsage]
    gc.collect()
    await asyncio.sleep(0)
    assert not said and clerk.asked["sess_a"] == 1


async def test_clerk_does_not_answer(clerk: Clerk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auth, "CLERK_MAY_TAKE_S", 0.05)
    clerk.answering.clear()
    async with acting_as(A) as client:
        assert (await client.get("/api/categories")).status_code == 503


@pytest.mark.parametrize(
    "status", ["revoked", "ended", "expired", "removed", "abandoned", "replaced", "pending", ""]
)
async def test_a_session_that_is_not_active(status: str, clerk: Clerk) -> None:
    clerk.status["sess_a"] = status
    async with acting_as(A) as client:
        assert (await client.get("/api/categories")).status_code == 401


async def test_the_session_must_be_the_persons_own(clerk: Clerk) -> None:
    async with acting_as(A) as client:
        for sid in ("sess_b", "sess_nobody"):
            client.headers["x-stack-user-token"] = token(A, sid=sid)
            assert (await client.get("/api/categories")).status_code == 401


async def test_a_removed_member_is_out_at_once(db: Conn, clerk: Clerk) -> None:
    async with acting_as(A) as client:
        assert (await client.get("/api/categories")).status_code == 200
        await db.execute("update members set disabled_at = now() where id = %s", [A_ID])
        await db.commit()
        assert (await client.get("/api/categories")).status_code == 403
        assert clerk.asked["sess_a"] == 1  # that Clerk still says yes does not matter


@pytest.mark.parametrize(("how", "status"), [("revoked", 401), ("outage", 503), ("removed", 403)])
async def test_access_that_ends_during_a_long_read(
    how: str,
    status: int,
    db: Conn,
    db_url: str,
    world: World,
    clerk: Clerk,
    clock: Clock,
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
    async with acting_as(A) as client:
        asking = [
            asyncio.create_task(client.get(f"/api/reports/{run.id}")),
            asyncio.create_task(client.post("/api/decide", json=sent)),
            asyncio.create_task(client.post("/api/projects", json=DESCRIPTION)),
        ]
        await reading.wait()
        await asyncio.sleep(0.1)
        if how == "revoked":
            clerk.status["sess_a"] = "revoked"
        elif how == "outage":
            clerk.broken = httpx.Response(500)
        else:
            await db.execute("update members set disabled_at = now() where id = %s", [A_ID])
            await db.commit()
        clock.now += 10
        go_on.set()
        answers = [await task for task in asking]
    assert [a.status_code for a in answers] == [status] * 3
    assert not any("beta" in a.text for a in answers)
    assert (await db.execute("select from projects where id = 'new'")).rowcount == 0


@pytest.mark.parametrize(
    ("place", "how", "url", "sent"),
    [
        ("stack_finder.workflow.get_report", "GET", "/api/reports/{run}", None),
        ("stack_finder.workflow.get_report", "POST", "/api/decide", {"report_id": "{run}"}),
        ("stack_finder.projects.read_project", "POST", "/api/projects", DESCRIPTION),
        ("stack_finder.app._project", "POST", "/api/runs", {}),
        ("stack_finder.auth.owner", "GET", "/api/products", None),
    ],
    ids=["read", "decide", "import", "start", "last check"],
)
async def test_a_token_that_ends_during_a_request(
    place: str,
    how: str,
    url: str,
    sent: dict[str, Any] | None,
    db: Conn,
    db_url: str,
    world: World,
    clerk: Clerk,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The session stays active, and Clerk would say so."""
    run = await finished(db, (await start(db, request(), db_url=db_url)).id)
    before, did = await written(db), world.pages_read
    module, name = place.rsplit(".", 1)
    real, calls = getattr(import_module(module), name), 0

    async def slow(*args: Any) -> Any:
        nonlocal calls
        calls += 1
        found = request().project if name == "read_project" else await real(*args)
        if name != "owner" or calls == 2:  # the second is just before the answer is sent
            clock.now += 120
        return found

    monkeypatch.setattr(place, slow)
    if url == "/api/runs":
        sent = body(request())
    elif url == "/api/decide":
        sent = {"report_id": run.id, "size": SIZE}
    async with acting_as(A) as client:
        answer = await client.request(how, url.replace("{run}", run.id), json=sent)
    assert answer.status_code == 401 and answer.json() == {"detail": "Sign in again"}
    counted = 1 if name == "read_project" else 0  # that they tried, and nothing else
    assert await written(db) == before + counted and world.pages_read == did
    assert clerk.status["sess_a"] == "active"


async def test_a_token_that_ends_while_clerk_is_asked(clerk: Clerk, clock: Clock) -> None:
    clerk.answering.clear()
    ends = clock.now + 5
    over, renewed = (Principal(ISSUER, A.subject, A.session, at) for at in (ends, ends + 60))
    asking = [asyncio.create_task(auth.check_session(who)) for who in (over, over, renewed)]
    await until(lambda: clerk.asked)
    clock.now = ends
    clerk.answering.set()
    first, second, third = await asyncio.gather(*asking, return_exceptions=True)
    assert [getattr(e, "status_code", None) for e in (first, second, third)] == [401, 401, None]
    assert clerk.asked == {"sess_a": 1}  # they shared one answer, and it was yes
    for fresh in (False, True):
        with pytest.raises(HTTPException, match="401"):
            await auth.check_session(over, fresh=fresh)
    assert clerk.asked == {"sess_a": 1}  # there is no need to ask


async def test_a_run_goes_on_after_the_token_that_started_it(
    db: Conn, world: World, clerk: Clerk, clock: Clock
) -> None:
    await save_project(db, request().project)
    world.slow_pages = {"beta": asyncio.Event()}
    async with acting_as(A) as client:
        started = await client.post("/api/runs", json=body(request()))
        assert started.status_code == 202
        await until(lambda: world.pages_read == 3)
        clock.now += 120
        world.slow_pages["beta"].set()
        assert (await finished(db, started.json()["id"])).status == "done"
        assert (await client.get("/api/categories")).status_code == 401


# --- How much one person may ask ----------------------------------------------


async def test_the_121st_request_in_a_minute(clerk: Clerk, clock: Clock) -> None:
    async with acting_as(A) as client, acting_as(B) as other:
        for n in range(120):
            clock.now += 0.25
            url = "/api/session" if n % 2 else "/api/reports/nope"
            assert (await client.get(url)).status_code == (200 if n % 2 else 404)
        clerk.asked.clear()
        client.headers = headers(Principal(ISSUER, A.subject, "sess_other_tab"))
        assert await statuses(client, calls()) == [429] * len(calls())
        assert not clerk.asked  # refused before any work
        assert (await other.get("/api/categories")).status_code == 200
        clock.now += 30.3  # only the first is now over a minute old
        again = token(A, exp=int(clock.now) + 60)
        client.headers = headers(A) | {"x-stack-user-token": again}
        assert (await client.get("/api/categories")).status_code == 200
        assert (await client.get("/api/categories")).status_code == 429


def test_people_who_stopped_asking_are_forgotten(clock: Clock) -> None:
    recent = auth._recent  # pyright: ignore[reportPrivateUsage]
    auth.count_request(A)
    clock.now += 30
    auth.count_request(B)
    clock.now += 30
    auth.count_request(C)
    auth.forget_old()
    assert [subject for _, subject in recent] == [B.subject, C.subject]  # A was a minute ago


async def test_ten_imports_a_day(db: Conn, monkeypatch: pytest.MonkeyPatch) -> None:
    read = AsyncMock(side_effect=projects.ProjectNotReadable("It is empty"))
    monkeypatch.setattr(projects, "read_project", read)
    async with acting_as(A) as client, acting_as(B) as other:
        # Together, so that counting them cannot be raced. Not readable still counts.
        answers = [client.post("/api/projects", json=DESCRIPTION) for _ in range(13)]
        got = sorted(a.status_code for a in await asyncio.gather(*answers))
        assert got == [422] * 10 + [429] * 3 and read.await_count == 10
        assert (await other.post("/api/projects", json=DESCRIPTION)).status_code == 422
        await db.execute("update imports set day = day - 1")
        await db.commit()
        assert (await client.post("/api/projects", json=DESCRIPTION)).status_code == 422
        assert (await client.post("/api/projects", json={"kind": "site"})).status_code == 422
    used = await db.execute("select used from imports where owner_id = %s order by day", [A_ID])
    assert await used.fetchall() == [(10,), (1,)]  # a request that makes no sense is not one


@pytest.mark.parametrize(
    ("meanwhile", "then"), [("nothing", 200), ("revoked", 401), ("expired", 401), ("removed", 403)]
)
async def test_a_call_that_waited_for_its_turn_is_checked_after_it(
    meanwhile: str, then: int, db: Conn, clerk: Clerk, clock: Clock
) -> None:
    turns = auth._turns  # pyright: ignore[reportPrivateUsage]
    async with acting_as(A) as client, acting_as(None) as ours:
        assert (await client.get("/api/session")).status_code == 200  # so there is a yes to reuse
        for _ in range(auth.CALLS_AT_ONCE):
            await turns.acquire()
        paths = ("session", "categories", "products", "reports/sample")
        asked = [asyncio.create_task(client.get(f"/api/{path}")) for path in paths]
        await until(lambda: len(turns._waiters or ()) == len(paths))
        gone = asyncio.create_task(client.get("/api/products"))
        await until(lambda: len(turns._waiters or ()) == len(paths) + 1)
        gone.cancel()
        assert (await ours.get("/api/unfinished-runs")).status_code == 200  # never waits here
        if meanwhile == "revoked":
            clerk.status["sess_a"] = "revoked"
        elif meanwhile == "removed":
            await db.execute("update members set disabled_at = now() where id = %s", [A_ID])
            await db.commit()
        clock.now += 60 if meanwhile == "expired" else 10
        for _ in range(auth.CALLS_AT_ONCE):
            turns.release()
        assert [r.status_code for r in await asyncio.gather(*asked)] == [then] * len(paths)


async def test_nobody_waits_for_ever(db: Conn, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auth, "A_TURN_MAY_TAKE_S", 0.05)
    monkeypatch.setattr(auth, "_turns", asyncio.Semaphore(0))
    before = await written(db)
    async with acting_as(A) as client:
        assert await statuses(client, calls()) == [503] * len(calls())
    assert await written(db) == before


# --- Runs, which go on without the person -------------------------------------


@pytest.mark.parametrize("how", ["revoked", "removed"])
async def test_a_run_that_waited_for_its_turn_is_checked_after_it(
    how: str,
    db: Conn,
    db_url: str,
    world: World,
    clerk: Clerk,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(runs, "_turns", asyncio.Semaphore(1))
    await save_project(db, request().project)
    world.slow_pages = {"alpha": asyncio.Event()}
    async with acting_as(A) as client:
        started = [await client.post("/api/runs", json=body(request())) for _ in range(2)]
        assert [answer.status_code for answer in started] == [202, 202]
        first, second = (answer.json()["id"] for answer in started)
        await until(lambda: world.pages_read == 1)
        async with acting_as(None) as ours:  # both are still ours to finish
            assert (await ours.get("/api/unfinished-runs")).json() == [first, second]
        if how == "revoked":
            clerk.status["sess_a"] = "revoked"
        else:
            await db.execute("update members set disabled_at = now() where id = %s", [A_ID])
            await db.commit()
        clock.now += 10
        world.slow_pages["alpha"].set()
        run = await finished(db, second)
    assert run.status == "failed" and run.error and "sign-in" in run.error and not run.events
    assert world.pages_read == 1 and world.asked == {"alpha": 1}  # only for the first one
    assert not (await db.execute("select from ai_calls")).rowcount
    # Coming back does not bring it back, whoever asks and however late.
    clerk.status["sess_a"] = "active"
    await db.execute("update members set disabled_at = null")
    await db.execute("update runs set created_at = created_at - interval '2 min'")
    await db.commit()
    before = await everything(db)
    assert await workflow.resume_unfinished_runs(db_url) == []
    assert await everything(db) == before and world.asked == {"alpha": 1}


@pytest.mark.parametrize("how", ["revoked", "removed"])
async def test_a_run_pays_for_nothing_more_once_its_sign_in_ends(
    how: str, db: Conn, db_url: str, world: World, clerk: Clerk, clock: Clock
) -> None:
    await save_project(db, request().project)
    world.slow_pages = {"beta": asyncio.Event(), "gamma": asyncio.Event()}
    async with acting_as(A) as client:
        id = (await client.post("/api/runs", json=body(request()))).json()["id"]
    await until(lambda: world.pages_read == 3)  # one tool is paid for, two are being read
    if how == "revoked":
        clerk.status["sess_a"] = "revoked"
    else:
        await db.execute("update members set disabled_at = now() where id = %s", [A_ID])
        await db.commit()
    clock.now += 10
    for ready in world.slow_pages.values():
        ready.set()
    run = await finished(db, id)
    assert run.status == "failed" and run.error and "sign-in" in run.error and run.report is None
    costs = await (await db.execute("select purpose from ai_calls")).fetchall()
    assert costs == [("facts:alpha",)] and not world.explained and not world.stories_read
    await db.commit()

    clerk.status["sess_a"] = "active"  # signing in again does not bring it back
    await db.execute("update members set disabled_at = null where id = %s", [A_ID])
    await db.commit()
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
async def test_a_run_reads_nothing_more_once_its_sign_in_ends(
    moment: str,
    done: tuple[int, ...],
    db: Conn,
    db_url: str,
    world: World,
    clerk: Clerk,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for listed in world.products:
        listed.plans[0].prices_checked_at = two_days_ago()
    say = steps.add_event

    async def sign_out_at_that_moment(conn: Conn, run_id: str, step: Any, message: str, *_: Any):
        await say(conn, run_id, step, message)
        if message.startswith(moment):
            clerk.status["sess_a"] = "ended"
            clock.now += 10

    monkeypatch.setattr(steps, "add_event", sign_out_at_that_moment)
    run = await finished(db, (await start(db, request(), db_url=db_url)).id)
    assert run.status == "failed" and run.error and "sign-in" in run.error
    assert run.report is None
    did = (world.pages_read, len(world.refreshed), world.explained, world.stories_read)
    assert did == done


async def test_no_report_is_saved_once_the_sign_in_ends(
    db: Conn,
    db_url: str,
    world: World,
    clerk: Clerk,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def sign_out_meanwhile(*_: Any) -> stories.FoundStories:
        clerk.status["sess_a"] = "ended"
        clock.now += 10
        return stories.FoundStories([], [])

    monkeypatch.setattr(stories, "fetch_stories", sign_out_meanwhile)
    run = await finished(db, (await start(db, request(), db_url=db_url)).id)
    assert run.status == "failed" and run.error and "sign-in" in run.error
    assert (await db.execute("select from reports")).rowcount == 0


async def test_a_run_waits_while_clerk_cannot_say_and_pays_once(
    db: Conn, db_url: str, world: World, clerk: Clerk, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(workflow.runs, "ASK_AGAIN_S", 0.01)
    world.slow_pages = {"beta": asyncio.Event(), "gamma": asyncio.Event()}
    started = await start(db, request(), db_url=db_url)
    await until(lambda: world.pages_read == 3)
    clerk.broken, asked = httpx.Response(429), clerk.asked["sess_a"]
    clock.now += 10
    for ready in world.slow_pages.values():
        ready.set()
    await until(lambda: clerk.asked["sess_a"] > asked + 5)
    paid = await (await db.execute("select purpose from ai_calls")).fetchall()
    assert paid == [("facts:alpha",)]
    await db.commit()
    clerk.broken = None
    run = await finished(db, started.id)
    assert run.status == "done" and world.explained == 1
    assert world.asked == {"alpha": 1, "beta": 1, "gamma": 1}


async def test_a_run_from_before_sign_ins_does_no_more_work(
    db: Conn, db_url: str, world: World, clerk: Clerk
) -> None:
    await db.execute("select pg_advisory_lock(hashtextextended('checkpoint tables', 0))")
    started = await start(db, request(), db_url=db_url)
    await until_it_has_a_session(db)
    clerk.asked.clear()
    await db.execute("update runs set session_id = null")
    await db.execute("select pg_advisory_unlock_all()")
    await db.commit()
    assert (await finished(db, started.id)).status == "failed"
    assert world.untouched() and not clerk.asked


async def test_a_start_asks_clerk_again(db: Conn, world: World, clerk: Clerk) -> None:
    await save_project(db, request().project)
    async with acting_as(A) as client:
        assert (await client.get("/api/categories")).status_code == 200
        clerk.status["sess_a"] = "revoked"
        assert (await client.get("/api/categories")).status_code == 200  # up to ten seconds
        assert (await client.post("/api/runs", json=body(request()))).status_code == 401
    assert (await db.execute("select from runs")).rowcount == 0 and world.untouched()


async def test_a_member_who_is_removed_just_before_a_run_starts(
    db: Conn, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def meanwhile(*_: Any) -> Project:
        await db.execute("update members set disabled_at = now() where id = %s", [A_ID])
        await db.commit()
        return request().project

    await save_project(db, request().project)
    monkeypatch.setattr("stack_finder.app._project", meanwhile)
    async with acting_as(A) as client:
        assert (await client.post("/api/runs", json=body(request()))).status_code == 403
    assert (await db.execute("select from runs")).rowcount == 0 and world.untouched()


# --- What we write down -------------------------------------------------------


async def test_no_secret_is_logged_saved_or_sent_back(
    db: Conn,
    world: World,
    clerk: Clerk,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caplog.set_level(logging.DEBUG)
    await save_project(db, request().project)
    mine = headers(A)
    said: list[str] = []
    async with app.router.lifespan_context(app), acting_as(A) as client:
        client.headers = mine
        created = await client.post("/api/runs", json=body(request()))
        run = await finished(db, created.json()["id"])
        for how, url, sent in calls(run_id=run.id)[:-1]:
            said.append((await client.request(how, url, json=sent)).text)
        clerk.broken = httpx.ConnectError(f"canary {CLERK_SECRET}")
        said.append((await client.get("/api/session")).text)
        clerk.broken = None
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
    signature = mine["x-stack-user-token"].split(".")[2]
    for secret in ("canary", CLERK_SECRET, INTERNAL_TOKEN, signature, "PUBLIC KEY"):
        assert secret not in everywhere
    assert "sess_a" not in caplog.text and "/api/reports/" not in caplog.text


async def test_a_saved_report_with_sizes_of_another_kind_decides_nothing(
    db: Conn, db_url: str, world: World
) -> None:
    run = await finished(db, (await start(db, request(), db_url=db_url)).id)
    assert run.report
    usage = {name: {"low": 1, "value": 1, "high": 1} for name in METRICS["email"]}
    old = {"name": "launch", "label": "Launch", "usage": usage}
    async with acting_as(A) as client:
        sent = {"report_id": run.id, "size": run.report.sizes[0].model_dump(mode="json")}
        assert (await client.post("/api/decide", json=sent)).status_code == 200
        await db.execute(
            "update reports set report = jsonb_set(report, '{sizes,2}', %s)", [Jsonb(old)]
        )
        await db.commit()
        assert (await client.get(f"/api/reports/{run.id}")).status_code == 200
        wrong = await client.post("/api/decide", json=sent)
        assert wrong.status_code == 422 and "another kind" in wrong.json()["detail"]
