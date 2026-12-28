"""The HTTP API."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException
from psycopg.types.json import Jsonb

from . import prices, projects, rules, workflow
from .auth import Anyone, SignedIn, as_member, internal, signed_in
from .db import Conn, connect, database_url
from .sample import demo_report, sample_report
from .shapes import (
    BudgetTest,
    Category,
    DecideRequest,
    Decision,
    DecisionInputs,
    Need,
    NeedEdit,
    Product,
    Project,
    ProjectSource,
    Report,
    Run,
    RunRequest,
    Size,
    StartRequest,
)
from .sizes import SIZES, for_category, starting_sizes

# Files that come with the code: about nobody's project, and never read from the database. The only
# answers for someone who is not signed in.
FIXED = {"demo": demo_report, "sample": sample_report}


@asynccontextmanager
async def _lifespan(_: FastAPI) -> AsyncIterator[None]:
    url = os.environ.get("DATABASE_URL")
    if url:
        await workflow.resume_unfinished_runs(url)
    try:
        yield
    finally:
        await workflow.stop_background_runs()


app = FastAPI(
    title="Stack Finder",
    separate_input_output_schemas=False,
    lifespan=_lifespan,
    openapi_url=None,  # no /docs either. `stack-finder openapi` writes the description
)


@app.get("/api/sizes")
async def get_sizes(
    who: SignedIn, project_id: str | None = None, category: Category | None = None
) -> list[Size]:
    """With the amounts of every category. A run or a decision needs only those of its own.

    Give the id from POST /api/projects and the category of the run to start from the memory that
    the project's own files ask for. Send one of these sizes to POST /api/runs.
    """
    async with as_member(who) as (conn, owner_id):
        if project_id is None and category is None:
            return SIZES
        if project_id is None or category is None:
            raise HTTPException(422, "Give both project_id and category, or neither")
        return starting_sizes(category, await _project(conn, project_id, owner_id))


@app.get("/api/categories")
async def get_categories(who: SignedIn) -> list[Category]:
    """The kinds of tool there is something to choose from."""
    async with as_member(who):
        return prices.offered()


@app.get("/api/products")
async def get_products(who: SignedIn, category: Category | None = None) -> list[Product]:
    """The hand-kept list, for choosing what to compare."""
    async with as_member(who) as (conn, _):
        return await prices.list_products(conn, category=category)


@app.post("/api/projects")
async def create_project(who: SignedIn, source: ProjectSource) -> Project:
    """Read a project and save it. 422 with a plain reason when it cannot be read."""
    async with as_member(who):
        pass  # nothing is read for a stranger, and no connection is held while reading
    try:
        project = await projects.read_project(source)
    except projects.ProjectNotReadable as error:
        raise HTTPException(422, str(error)) from error
    async with as_member(who) as (conn, owner_id):
        await conn.execute(
            "insert into projects (id, project, owner_id) values (%s, %s, %s)",
            [project.id, Jsonb(project.model_dump(mode="json")), owner_id],
        )
        await conn.commit()
    return project


@app.post("/api/runs", status_code=202)
async def create_run(who: SignedIn, request: StartRequest) -> Run:
    """Start a recommendation. Poll GET /api/runs/{id} for progress."""
    async with as_member(who) as (conn, owner_id):
        project = await _project(conn, request.project_id, owner_id)
        project.needs = _edited(project.needs, request.needs)
        run = RunRequest(
            project=project,
            category=request.category,
            size=_size(request.size, request.category),
            product_ids=request.product_ids,
        )
        return await workflow.start_run(conn, run, owner_id=owner_id, db_url=database_url())


@app.get("/api/unfinished-runs", include_in_schema=False, dependencies=[Depends(internal)])
async def get_unfinished_runs() -> list[str]:
    """For cloud/, which keeps this process awake until there are none. Goes on with any that
    nothing is working on, such as one whose end could not be saved."""
    url = database_url()
    await workflow.resume_unfinished_runs(url)
    async with connect(url) as conn:
        return await workflow.unfinished_runs(conn)


@app.get("/api/runs/{run_id}")
async def get_run(who: SignedIn, run_id: str) -> Run:
    async with as_member(who) as (conn, owner_id):
        run = await workflow.get_run(conn, run_id, owner_id)
    if run is None:
        raise HTTPException(404, "No such run")
    return run


@app.get("/api/reports/{report_id}")
async def get_report(who: Anyone, report_id: str) -> Report:
    """A finished report. `demo` and `sample` are always there, for everyone."""
    if report_id in FIXED:
        return FIXED[report_id]()
    async with as_member(signed_in(who)) as (conn, owner_id):
        report = await workflow.get_report(conn, report_id, owner_id)
    if report is None:
        raise HTTPException(404, "No such report")
    return report


@app.post("/api/decide")
async def decide(who: Anyone, request: DecideRequest) -> Decision:
    """Recalculate a report with edited needs or size. No AI calls."""
    report = await get_report(who, request.report_id)
    saved = report.decision.inputs
    inputs = DecisionInputs(
        category=saved.category,
        needs=_edited(saved.needs, request.needs),
        size=_size(request.size, saved.category),
        uses=saved.uses,
        preferred_plan_id=request.preferred_plan_id,
    )
    now = report.created_at if report.recorded else datetime.now(UTC)
    return rules.decide(report.products, inputs, report.sizes, now)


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
