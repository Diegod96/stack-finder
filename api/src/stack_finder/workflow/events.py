"""The live progress of a run, one row for each thing that happened."""

from datetime import UTC, datetime

from psycopg.types.json import Jsonb

from .. import ai
from ..db import Conn
from ..shapes import RunEvent, RunStep


async def add_event(
    conn: Conn, run_id: str, step: RunStep, message: str, product_id: str | None = None
) -> None:
    """Saved at once. A step that runs again after a restart does not say the same thing twice."""
    async with conn.transaction():
        # Tools are checked side by side, so they take turns for the next number.
        await conn.execute("select 1 from runs where id = %s for update", [run_id])
        rows = await conn.execute(
            "select event from run_events where run_id = %s order by seq", [run_id]
        )
        events = [RunEvent.model_validate(event) for (event,) in await rows.fetchall()]
        if (step, message, product_id) in {(e.step, e.message, e.product_id) for e in events}:
            return
        event = RunEvent(
            seq=events[-1].seq + 1 if events else 1,
            at=datetime.now(UTC),
            step=step,
            message=message,
            product_id=product_id,
            cost_usd=await ai.spent(conn, run_id),
        )
        await conn.execute(
            "insert into run_events (run_id, seq, event) values (%s, %s, %s)",
            [run_id, event.seq, Jsonb(event.model_dump(mode="json"))],
        )
    await conn.commit()
