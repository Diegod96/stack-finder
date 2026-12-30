"""Only the two reports that come with the code, for a person's own machine. It has no sign-in, and
nothing to protect: no database, no keys, no network. Never the app that is deployed."""

from fastapi import FastAPI, HTTPException

from .app import FIXED, decided
from .shapes import DecideRequest, Decision, Report

app = FastAPI(title="Stack Finder demo", openapi_url=None)


@app.get("/api/reports/{report_id}")
def get_report(report_id: str) -> Report:
    if report_id not in FIXED:
        raise HTTPException(404, "No such report")
    return FIXED[report_id]()


@app.post("/api/decide")
def decide(request: DecideRequest) -> Decision:
    return decided(get_report(request.report_id), request)
