"""Recommendation workflow with Postgres checkpoints. Owner: worker 2A.

Other folders import only from here.
"""

from decimal import Decimal

from ..db import Conn
from ..shapes import Run, RunRequest

DEFAULT_RUN_LIMIT_USD = Decimal("0.50")


async def start_run(
    conn: Conn,
    request: RunRequest,
    *,
    limit_usd: Decimal | None = None,
    db_url: str | None = None,
) -> Run:
    """Create a run row, schedule background execution, and return the initial Run.

    `limit_usd` defaults to `STACK_FINDER_RUN_LIMIT_USD` or `DEFAULT_RUN_LIMIT_USD`.
    """
    raise NotImplementedError


async def get_run(conn: Conn, run_id: str) -> Run | None:
    """Return the current Run (events, spend, and report when done), or None if unknown."""
    raise NotImplementedError


async def resume_unfinished_runs(db_url: str) -> list[str]:
    """Resume every run still marked `running` on app startup. Returns resumed run ids."""
    raise NotImplementedError


async def stop_background_runs() -> None:
    """Cancel and await any background run tasks started in this process."""
    raise NotImplementedError
