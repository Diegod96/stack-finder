"""The HTTP API."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import FastAPI, HTTPException
from psycopg.types.json import Jsonb

from . import prices, projects, rules, workflow
from .db import connect, database_url
from .sample import demo_report, sample_report
from .shapes import (
    Category,
    DecideRequest,
    Decision,
    Product,
    Project,
    ProjectSource,
    Report,
    Run,
    RunRequest,
    Size,
)
from .sizes import SIZES, starting_sizes


@asynccontextmanager
async def _lifespan(_: FastAPI) -> AsyncIterator[None]:
    url = os.environ.get("DATABASE_URL")
    if url:
        await workflow.resume_unfinished_runs(url)
    try:
        yield
    finally:
        await workflow.stop_background_runs()


app = FastAPI(title="Stack Finder", separate_input_output_schemas=False, lifespan=_lifespan)


@app.get("/api/sizes")
async def get_sizes(project_id: str | None = None, category: Category | None = None) -> list[Size]:
    """With the amounts of every category. A run or a decision needs only those of its own.

    Give the id from POST /api/projects and the category of the run to start from the memory that
    the project's own files ask for. Send one of these sizes to POST /api/runs.
    """
    if project_id is None and category is None:
        return SIZES
    if project_id is None or category is None:
        raise HTTPException(422, "Give both project_id and category, or neither")
    async with connect(database_url()) as conn:
        row = await (
            await conn.execute("select project from projects where id = %s", [project_id])
        ).fetchone()
    if row is None:
        raise HTTPException(404, "No such project")
    return starting_sizes(category, Project.model_validate(row[0]))


@app.get("/api/categories")
async def get_categories() -> list[Category]:
    """The kinds of tool there is something to choose from."""
    return prices.offered()


@app.get("/api/products")
async def get_products(category: Category | None = None) -> list[Product]:
    """The hand-kept list, for choosing what to compare."""
    async with connect(database_url()) as conn:
        return await prices.list_products(conn, category=category)


@app.post("/api/projects")
async def create_project(source: ProjectSource) -> Project:
    """Read a project and save it. 422 with a plain reason when it cannot be read."""
    try:
        project = await projects.read_project(source)
    except projects.ProjectNotReadable as error:
        raise HTTPException(422, str(error)) from error
    async with connect(database_url()) as conn:
        await conn.execute(
            "insert into projects (id, project) values (%s, %s) "
            "on conflict (id) do update set project = excluded.project",
            [project.id, Jsonb(project.model_dump(mode="json"))],
        )
        await conn.commit()
    return project


@app.post("/api/runs", status_code=202)
async def create_run(request: RunRequest) -> Run:
    """Start a recommendation. Poll GET /api/runs/{id} for progress."""
    url = database_url()
    async with connect(url) as conn:
        return await workflow.start_run(conn, request, db_url=url)


@app.get("/api/unfinished-runs", include_in_schema=False)
async def get_unfinished_runs() -> list[str]:
    """For cloud/, which keeps this process awake until there are none. Goes on with any that
    nothing is working on, such as one whose end could not be saved."""
    url = database_url()
    await workflow.resume_unfinished_runs(url)
    async with connect(url) as conn:
        return await workflow.unfinished_runs(conn)


@app.get("/api/runs/{run_id}")
async def get_run(run_id: str) -> Run:
    async with connect(database_url()) as conn:
        run = await workflow.get_run(conn, run_id)
    if run is None:
        raise HTTPException(404, "No such run")
    return run


@app.get("/api/reports/{report_id}")
async def get_report(report_id: str) -> Report:
    """A finished report. `sample` is always there."""
    if report_id == "demo":
        return demo_report()
    if report_id == "sample":
        return sample_report()
    async with connect(database_url()) as conn:
        row = await (
            await conn.execute("select report from reports where id = %s", [report_id])
        ).fetchone()
    if row is None:
        raise HTTPException(404, "No such report")
    return Report.model_validate(row[0])


@app.post("/api/decide")
async def decide(request: DecideRequest) -> Decision:
    """Recalculate a report with edited needs or size. No AI calls."""
    report = await get_report(request.report_id)
    if not all(size.covers(request.inputs.category) for size in report.sizes):
        raise HTTPException(422, "This report is about another kind of tool")
    now = report.created_at if report.recorded else datetime.now(UTC)
    return rules.decide(report.products, request.inputs, report.sizes, now)
