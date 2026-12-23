"""The HTTP API. Routes that answer 501 are joined up in part 3; their shapes are final."""

from datetime import UTC, datetime

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse

from . import rules
from .sample import sample_decisions, sample_report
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
from .sizes import SIZES

app = FastAPI(title="Stack Finder", separate_input_output_schemas=False)


@app.exception_handler(NotImplementedError)
async def not_built_yet(*_: object) -> JSONResponse:
    return JSONResponse({"detail": "Not built yet"}, status_code=501)


@app.get("/api/sizes")
async def get_sizes() -> list[Size]:
    return SIZES


@app.get("/api/products")
async def get_products(category: Category | None = None) -> list[Product]:
    """The hand-kept list, for choosing what to compare."""
    raise NotImplementedError


@app.post("/api/projects")
async def create_project(source: ProjectSource) -> Project:
    """Read a project and save it. 422 with a plain reason when it cannot be read."""
    raise NotImplementedError


@app.post("/api/runs", status_code=202)
async def create_run(request: RunRequest) -> Run:
    """Start a recommendation. Poll GET /api/runs/{id} for progress."""
    raise NotImplementedError


@app.get("/api/runs/{run_id}")
async def get_run(run_id: str) -> Run:
    raise NotImplementedError


@app.get("/api/reports/{report_id}")
async def get_report(report_id: str) -> Report:
    """A finished report. `sample` is always there."""
    if report_id == "sample":
        return sample_report()
    raise HTTPException(404, "No such report")


@app.post("/api/decide")
async def decide(request: DecideRequest) -> Decision:
    """Recalculate a report with edited needs or size. No AI calls."""
    report = await get_report(request.report_id)
    now = report.created_at if report.recorded else datetime.now(UTC)
    try:
        return rules.decide(report.products, request.inputs, report.sizes, now)
    except NotImplementedError:
        # Until worker C's rules land: the saved answer for this size. Edited needs are ignored.
        return sample_decisions()[request.inputs.size.name]
