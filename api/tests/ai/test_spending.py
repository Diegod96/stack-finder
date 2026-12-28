import asyncio
from decimal import Decimal
from typing import Any

import psycopg
import pytest
from conftest import Claude, message

from stack_finder.ai import AIError, set_limit, spent
from stack_finder.ai.claude import CHEAP, STRONG, ask
from stack_finder.db import Conn
from stack_finder.permission import NotAllowed, only_while
from stack_finder.shapes import SpendLimitReached

SCHEMA: dict[str, Any] = {"type": "object"}


async def call(conn: Conn, model: str = CHEAP, text: str = "Hi") -> dict[str, Any] | None:
    content = [{"type": "text", "text": text}]
    return await ask(
        conn, "run", purpose="test", model=model, system="S", content=content, schema=SCHEMA
    )


async def one_estimate(conn: Conn) -> Decimal:
    row = await (await conn.execute("select max(estimate_usd) from ai_calls")).fetchone()
    assert row
    return row[0]


async def test_records_what_a_call_cost(db: Conn, ai: Claude) -> None:
    await set_limit(db, "run", Decimal(1))
    usage = {
        "input_tokens": 1_000,
        "output_tokens": 200,
        "cache_creation_input_tokens": 4_000,
        "cache_read_input_tokens": 10_000,
    }
    ai.replies = [message({"a": 1}, usage=usage)]
    assert await call(db) == {"a": 1}
    # 1,000 at $0.10, 4,000 at $0.125, 10,000 at $0.01 and 200 at $0.50, each for a million
    assert await spent(db, "run") == Decimal("0.0008")
    await call(db, STRONG)
    # The same at $2, $2.50, $0.10 and $10
    assert await spent(db, "run") == Decimal("0.0008") + Decimal("0.015")
    assert await one_estimate(db) > Decimal("0.015")


async def test_a_long_prompt_costs_more_on_the_cheap_model(db: Conn, ai: Claude) -> None:
    await set_limit(db, "run", Decimal(1))
    usage = {"input_tokens": 1, "output_tokens": 0, "cache_read_input_tokens": 100_000}
    ai.replies = [message({}, usage=usage)]
    await call(db)
    assert await spent(db, "run") == Decimal("0.0050005")


@pytest.mark.parametrize("shared", [False, True], ids=["own connections", "one connection"])
async def test_the_limit_holds_with_calls_in_parallel(
    db: Conn, db_url: str, ai: Claude, shared: bool
) -> None:
    await set_limit(db, "run", Decimal(1))
    ai.replies = [message({}, usage=None)]  # no usage numbers, so the full estimate is kept
    await call(db)
    estimate = await one_estimate(db)
    assert await spent(db, "run") == estimate
    await set_limit(db, "run", estimate * 4)
    await db.commit()

    conns = [db if shared else await psycopg.AsyncConnection.connect(db_url) for _ in range(12)]
    results = await asyncio.gather(*(call(c) for c in conns), return_exceptions=True)
    assert sum(isinstance(r, SpendLimitReached) for r in results) == 9
    assert sum(r == {} for r in results) == 3
    assert len(ai.asked) == 4
    assert await spent(db, "run") == estimate * 4
    if not shared:
        for conn in conns:
            await conn.close()


async def test_the_limit_holds_when_connections_read_old_totals(
    db: Conn, db_url: str, ai: Claude
) -> None:
    await set_limit(db, "run", Decimal(1))
    ai.replies = [message({}, usage=None)]
    await call(db)
    estimate = await one_estimate(db)
    await set_limit(db, "run", estimate * 2)
    await db.commit()
    conns = [await psycopg.AsyncConnection.connect(db_url) for _ in range(6)]
    for conn in conns:
        await conn.set_isolation_level(psycopg.IsolationLevel.REPEATABLE_READ)
    results = await asyncio.gather(*(call(c) for c in conns), return_exceptions=True)
    assert sum(r == {} for r in results) == 1
    assert await spent(db, "run") == estimate * 2
    for conn in conns:
        await conn.close()


async def test_nothing_is_sent_when_the_limit_is_reached(db: Conn, ai: Claude) -> None:
    await set_limit(db, "run", Decimal("0.001"))
    with pytest.raises(SpendLimitReached):
        await call(db)
    assert not ai.asked
    assert await spent(db, "run") == 0


async def test_a_failed_call_is_made_once_and_keeps_its_estimate(
    db: Conn, db_url: str, ai: Claude
) -> None:
    await set_limit(db, "run", Decimal(1))
    ai.replies = [529]
    with pytest.raises(AIError):
        await call(db)
    assert len(ai.asked) == 1  # no hidden retries
    assert ai.hosts == {"https://api.anthropic.com/v1/messages"}
    await db.rollback()  # even if the run fails now, the money is remembered
    async with await psycopg.AsyncConnection.connect(db_url) as other:
        assert await spent(other, "run") == await one_estimate(other) > 0


@pytest.mark.parametrize("ends", [NotAllowed, asyncio.CancelledError])
async def test_a_call_that_is_not_made_costs_nothing(
    db: Conn, db_url: str, ai: Claude, ends: type[BaseException]
) -> None:
    await set_limit(db, "run", Decimal(1))
    ai.replies = [message({}, usage=None)]
    await call(db)
    paid = await one_estimate(db)
    asked = 0

    async def allowed_only_at_first() -> None:
        nonlocal asked
        asked += 1
        if asked == 2:  # once it is reserved
            async with await psycopg.AsyncConnection.connect(db_url) as other:
                assert await spent(other, "run") == paid * 2
            raise ends

    only_while(allowed_only_at_first)
    with pytest.raises(ends):
        await call(db)
    assert asked == 2 and len(ai.asked) == 1
    async with await psycopg.AsyncConnection.connect(db_url) as other:
        assert await spent(other, "run") == paid  # what was sent still counts


async def test_without_a_key_it_says_so(
    db: Conn, ai: Claude, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    await set_limit(db, "run", Decimal(1))
    with pytest.raises(AIError, match="ANTHROPIC_API_KEY is not set"):
        await call(db)
    assert await spent(db, "run") == 0


async def test_a_limit_must_be_set_first(db: Conn, ai: Claude) -> None:
    with pytest.raises(ValueError, match="set_limit"):
        await call(db)


@pytest.mark.parametrize("stop", ["max_tokens", "refusal", "schema_enforcement_failed"])
async def test_a_reply_that_did_not_finish_is_not_used(db: Conn, ai: Claude, stop: str) -> None:
    await set_limit(db, "run", Decimal(1))
    ai.replies = [message({"a": 1}, stop=stop)]
    assert await call(db) is None
