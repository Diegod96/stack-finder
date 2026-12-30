"""The HTTP API. Nothing gets here without passing gate.py."""

import asyncio
import logging
import os
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from hashlib import sha256
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg import DataError
from psycopg.types.json import Jsonb
from starlette.exceptions import HTTPException as RoutingError

from . import auth, hints, prices, projects, rules, workflow
from .auth import (
    Principal,
    SignedIn,
    as_member,
    check_member,
    close_clerk,
    count_import,
    internal,
    settings,
)
from .db import Conn, database_url
from .gate import Gate
from .sample import demo_report, sample_report
from .shapes import (
    BudgetTest,
    Category,
    DecideRequest,
    Decision,
    DecisionInputs,
    Hint,
    HintRequest,
    Hints,
    Need,
    NeedEdit,
    Product,
    Project,
    ProjectSource,
    Report,
    Run,
    RunRequest,
    Session,
    Size,
    StartRequest,
)
from .sizes import SIZES, for_category, starting_sizes

log = logging.getLogger(__name__)

# Files that come with the code: about nobody's project, and never read from the database.
FIXED = {"demo": demo_report, "sample": sample_report}


FORGET_EVERY_S = 10


async def _forget() -> None:
    """Also when nobody asks for anything, so what is only kept here is gone within a minute."""
    while True:
        await asyncio.sleep(FORGET_EVERY_S)
        auth.forget_old()
        hints.forget_old()


@asynccontextmanager
async def _lifespan(_: FastAPI) -> AsyncIterator[None]:
    # These write whole addresses, with ids in them, for every request.
    for name in ("uvicorn.access", "httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
    # No run goes on yet. That waits for GET /api/unfinished-runs, which cloud/ only calls after
    # GET /api/health has shown that this is the right build.
    if settings() is None:
        log.warning("Sign-in is not set up, so every request is refused")
    forgetting = asyncio.create_task(_forget())
    try:
        yield
    finally:
        forgetting.cancel()
        await workflow.stop_background_runs()
        await close_clerk()


app = FastAPI(
    title="Stack Finder",
    separate_input_output_schemas=False,
    lifespan=_lifespan,
    openapi_url=None,  # no /docs either. `stack-finder openapi` writes the description
    redirect_slashes=False,
)
app.add_middleware(Gate)


@app.exception_handler(405)
async def _not_that_way(_: Request, __: RoutingError) -> JSONResponse:
    return JSONResponse({"detail": "Not Found"}, 404)


@app.exception_handler(403)
async def _no_member(request: Request, no: RoutingError) -> Response:
    """Whatever they asked for, no edit of theirs stays in memory until the next sweep."""
    if isinstance(who := request.scope.get("stack_finder.who"), Principal):
        hints.forget(who)
    return await http_exception_handler(request, no)


@app.exception_handler(RequestValidationError)
async def _not_valid(_: Request, error: RequestValidationError) -> JSONResponse:
    """What is wrong and where, without sending back what was sent."""
    wrong = [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in error.errors()]
    return JSONResponse({"detail": wrong}, 422)


@app.exception_handler(DataError)
@app.exception_handler(UnicodeEncodeError)
async def _not_text(_: Request, __: Exception) -> JSONResponse:
    """Such as a NUL, which is valid JSON but which Postgres cannot keep."""
    return JSONResponse({"detail": "The request has characters that cannot be used"}, 422)


@app.get("/api/health", include_in_schema=False, dependencies=[Depends(internal)])
async def get_health() -> dict[str, str | int]:
    """For cloud/, before it sends anything here: which build this is, and that it has owners."""
    build = os.environ.get("STACK_FINDER_BUILD_ID")
    if not build:
        raise HTTPException(503, "This build has no id")
    return {"build": build, "ownership": 1}


@app.get("/api/session")
async def get_session(who: SignedIn) -> Session:
    """Always asks Clerk again. For a page that shows something private, to know it still may."""
    await check_member(who, fresh=True)
    return Session(expires_at=int(who.expires_at))


@app.get("/api/sizes")
async def get_sizes(
    who: SignedIn, project_id: str | None = None, category: Category | None = None
) -> list[Size]:
    """With the amounts of every category. A run or a decision needs only those of its own.

    Give the id from POST /api/projects and the category of the run to start from the memory that
    the project's own files ask for. Send one of these sizes to POST /api/runs.
    """
    if project_id is None or category is None:
        await check_member(who)
        if project_id is None and category is None:
            return SIZES
        raise HTTPException(422, "Give both project_id and category, or neither")
    async with as_member(who) as (conn, owner_id):
        return starting_sizes(category, await _project(conn, project_id, owner_id))


@app.get("/api/categories")
async def get_categories(who: SignedIn) -> list[Category]:
    """The kinds of tool there is something to choose from."""
    await check_member(who)
    return prices.offered()


@app.get("/api/products")
async def get_products(who: SignedIn, category: Category | None = None) -> list[Product]:
    """The hand-kept list, for choosing what to compare."""
    async with as_member(who) as (conn, _):
        return await prices.list_products(conn, category=category)


@app.post("/api/projects")
async def create_project(who: SignedIn, source: ProjectSource) -> Project:
    """Read a project and save it. 422 with a plain reason when it cannot be read."""
    async with as_member(who, writes=True) as (conn, owner_id):  # not held while reading
        await count_import(conn, owner_id)
    try:
        project = await projects.read_project(source)
    except projects.ProjectNotReadable as error:
        await check_member(who)  # reading can take long, and this says what was found
        raise HTTPException(422, str(error)) from error
    async with as_member(who, writes=True) as (conn, owner_id):
        await conn.execute(
            "insert into projects (id, project, owner_id) values (%s, %s, %s)",
            [project.id, Jsonb(project.model_dump(mode="json")), owner_id],
        )
    return project


# One for each start that a person means, made by the page.
START_KEY = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
RESERVATION = re.compile(r"(new|prior):([0-9a-f]{32}):([0-9a-f]{64})")


def _start_key(request: Request) -> str:
    keys = request.headers.getlist("idempotency-key")
    if len(keys) != 1 or not START_KEY.fullmatch(keys[0]):
        raise HTTPException(400, "This start has no valid key")
    return keys[0]


def _reservation(request: Request) -> tuple[bool, str, str]:
    """Whether our Worker set one of the day's runs aside for it just now, for whom and for what."""
    given = request.headers.getlist("x-stack-reservation")
    found = RESERVATION.fullmatch(given[0]) if len(given) == 1 else None
    if found is None:
        raise HTTPException(400, "This start was not checked first")
    how, owner, digest = found.groups()
    return how == "new", owner, digest


StartKey = Annotated[str, Depends(_start_key)]
Reservation = Annotated[tuple[bool, str, str], Depends(_reservation)]


@app.post("/api/run-preflight", include_in_schema=False)
async def check_start(who: SignedIn, key: StartKey, request: StartRequest) -> dict[str, str | bool]:
    """For cloud/, before it sets a run aside: whose start this is, what it asks for, and whether it
    began a run already. It saves nothing. No address outside leads here."""
    async with as_member(who, fresh=True) as (conn, owner_id):
        _, digest = await _wanted(conn, request, owner_id)
        existing = await workflow.find_start(conn, owner_id, key, digest)
    return {"owner": owner_id.hex, "digest": digest, "existing": existing is not None}


@app.post(
    "/api/runs",
    status_code=202,
    responses={
        202: {"description": "The run began, and goes on after a restart"},
        # So this gives cloud/ no right to start the API again.
        200: {"model": Run, "description": "The run began, but may not go on after a restart"},
    },
)
async def create_run(
    who: SignedIn,
    key: StartKey,
    reservation: Reservation,
    request: StartRequest,
    response: Response,
) -> Run:
    """Start a recommendation. Poll GET /api/runs/{id} for progress."""
    is_new, *for_whom_and_what = reservation
    async with as_member(who, fresh=True, writes=True) as (conn, owner_id):
        run, digest = await _wanted(conn, request, owner_id)
        if for_whom_and_what != [owner_id.hex, digest]:
            raise HTTPException(400, "This start was not checked first")
        new = saved = None
        if is_new:
            new = saved = await workflow.save_run(
                conn, run, owner_id=owner_id, key=key, digest=digest
            )
        if saved is None and (id := await workflow.find_start(conn, owner_id, key, digest)):
            saved = await workflow.get_run(conn, id, owner_id)
        if saved is None:  # its first try may still be on its way, or was lost
            raise HTTPException(503, "This may have started already. Try again later.")
    # Until this it cannot do any work. It checks them again, last before the answer.
    if new is None or not await workflow.start_run(new.id, database_url(), who):
        response.status_code = 200
    return saved


async def _wanted(conn: Conn, request: StartRequest, owner_id: UUID) -> tuple[RunRequest, str]:
    """The run that this asks for, and what stands for it: the same for the same request."""
    project = await _project(conn, request.project_id, owner_id)
    project.needs = _edited(project.needs, request.needs)
    run = RunRequest(
        project=project,
        category=request.category,
        size=_size(request.size, request.category),
        product_ids=request.product_ids,
    )
    return run, digest_of(request)


def digest_of(request: StartRequest) -> str:
    """Of the amounts, only those that this kind of tool uses count."""
    same = request.model_copy(update={"size": _size(request.size, request.category)})
    return sha256(same.model_dump_json().encode()).hexdigest()


@app.get("/api/unfinished-runs", include_in_schema=False, dependencies=[Depends(internal)])
async def get_unfinished_runs() -> list[str]:
    """For cloud/, which keeps this process awake until there are none. Goes on with any that
    nothing is working on, such as after a restart. Nothing else starts them again."""
    return await workflow.resume_unfinished_runs(database_url())


@app.get("/api/runs/{run_id}")
async def get_run(who: SignedIn, run_id: str) -> Run:
    async with as_member(who) as (conn, owner_id):
        run = await workflow.get_run(conn, run_id, owner_id)
    if run is None:
        raise HTTPException(404, "No such run")
    return run


@app.get("/api/reports/{report_id}")
async def get_report(who: SignedIn, report_id: str) -> Report:
    """A finished report. `demo` and `sample` are always there, for every member."""
    if report_id in FIXED:
        await check_member(who)
        return FIXED[report_id]()
    async with as_member(who) as (conn, owner_id):
        return await _report(conn, report_id, owner_id)


@app.post("/api/decide")
async def decide(who: SignedIn, request: DecideRequest) -> Decision | Hints:
    """Recalculate a report with edited needs or size. No AI calls.

    With `hints` it says what else would change that same answer. Ask for the answer first.
    """
    number = hints.newest(who, request)
    if request.hints:
        return await _hints(who, request, request.hints, number)
    with hints.first():
        if request.report_id in FIXED:
            await check_member(who)
            answer = decided(FIXED[request.report_id](), request)
        else:
            async with as_member(who) as (conn, owner_id):
                answer = decided(await _report(conn, request.report_id, owner_id), request)
    hints.remember(who, request, number, answer)
    return answer


async def _hints(who: Principal, request: DecideRequest, wanted: HintRequest, number: int) -> Hints:
    async with hints.batch(who):
        hints.check_newest(who, request, number)
        if request.report_id in FIXED:
            await check_member(who)
            report = FIXED[request.report_id]()
        else:
            async with as_member(who) as (conn, owner_id):
                report = await _report(conn, request.report_id, owner_id)
        # No connection from here on, as others may need it while this takes its time.
        category, needs = report.decision.inputs.category, report.decision.inputs.needs
        _check_sizes(report)
        if sorted(s.name for s in wanted.sizes) != sorted(s.name for s in report.sizes):
            raise HTTPException(422, "Send each size of the report once")
        sizes = [_size(size, category) for size in wanted.sizes]
        needs = _edited(needs, request.needs)
        ends = hints.outcome(who, request)
        request = request.model_copy(update={"size": _size(request.size, category)})

        async def answer(asks: DecideRequest) -> Decision:
            await hints.let_others_first()
            hints.check_newest(who, request, number)
            return decided(report, asks)

        every = hints.variants(report, request, needs, sizes)
        here, more = hints.page_of(every, wanted.page)  # before anything is worked out
        if (every and every[-1].kind == "no_budget") and (
            ends or (await answer(request)).outcome
        ) != "no_verified_fit":
            every.pop()
            here, more = hints.page_of(every, wanted.page)
        found: list[Hint] = []
        for kind, about, asks in here:
            said = await answer(asks)
            if kind in ("below", "above"):
                found.append(Hint(kind=kind, about=about, flip=said.flip))
            else:
                found.append(Hint(kind=kind, about=about, decision=said))
    await check_member(who)  # that took a while
    return Hints(hints=found, next_page=more)


def _check_sizes(report: Report) -> None:
    if not all(size.covers(report.decision.inputs.category) for size in report.sizes):
        raise HTTPException(422, "This report's sizes are about another kind of tool")


def decided(report: Report, request: DecideRequest) -> Decision:
    saved = report.decision.inputs
    _check_sizes(report)
    inputs = DecisionInputs(
        category=saved.category,
        needs=_edited(saved.needs, request.needs),
        size=_size(request.size, saved.category),
        uses=saved.uses,
        preferred_plan_id=request.preferred_plan_id,
    )
    now = report.created_at if report.recorded else datetime.now(UTC)
    return rules.decide(report.products, inputs, report.sizes, now)


async def _report(conn: Conn, report_id: str, owner_id: UUID) -> Report:
    report = await workflow.get_report(conn, report_id, owner_id)
    if report is None:
        raise HTTPException(404, "No such report")
    return report


async def _project(conn: Conn, project_id: str, owner_id: UUID) -> Project:
    found = await conn.execute(
        "select project from projects where id = %s and owner_id = %s and project ->> 'id' = id",
        [project_id, owner_id],
    )
    row = await found.fetchone()
    if row is None:
        raise HTTPException(404, "No such project")
    return Project.model_validate(row[0])


def _size(size: Size, category: Category) -> Size:
    if not size.covers(category):
        raise HTTPException(422, f"The size does not set every amount for {category}")
    return for_category(size, category)


def _edited(needs: list[Need], edits: list[NeedEdit]) -> list[Need]:
    """The saved needs with the person's answers. An answer settles the need's question."""
    answers = {edit.id: edit for edit in edits}
    if len(answers) < len(edits) or answers.keys() - {need.id for need in needs}:
        raise HTTPException(422, "Change each of the project's own needs at most once")
    return [_answered(need, answers[need.id]) if need.id in answers else need for need in needs]


def _answered(need: Need, edit: NeedEdit) -> Need:
    changes: dict[str, object] = {"level": edit.level, "source": "person", "question": None}
    usd = edit.max_usd_per_month
    active = ("must", "nice")
    # The amount saved with a budget that is not in use may only be our placeholder.
    turned_on = edit.level in active and need.level not in active
    if usd is None:
        if turned_on and isinstance(need.test, BudgetTest):
            raise HTTPException(422, f"{need.label} needs an amount")
    else:
        if not isinstance(need.test, BudgetTest):
            raise HTTPException(422, f"{need.label} is not a budget")
        if usd != need.test.max_usd_per_month or need.level == "unknown" or turned_on:
            changes |= {
                "test": BudgetTest(max_usd_per_month=usd),
                "why": "You set this budget.",
            }
    return need.model_copy(update=changes)
