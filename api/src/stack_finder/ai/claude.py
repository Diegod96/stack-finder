"""One counted call to Claude. Models, prices and settings checked in the docs on 2026-12-23."""

import json
import os
from collections.abc import Awaitable, Callable
from decimal import Decimal
from functools import partial
from hashlib import sha256
from typing import Any, NamedTuple

import anthropic
import httpx2
from anthropic.types import CacheControlEphemeralParam, Message, TextBlockParam, Usage

from ..db import Conn
from ..permission import A_WRITE_MAY_TAKE_S, NotAllowed, ask_before_sending
from .spending import MayBePaid, Saved, TakenOver, claim, give_back, reserve, settle

CHEAP = "claude-haiku-5-5"
STRONG = "claude-sonnet-5-6"
MAX_TOKENS = 8_000  # thinking counts towards this
WARM: CacheControlEphemeralParam = {"type": "ephemeral"}  # kept 5 minutes after each use


class _Prices(NamedTuple):
    """Dollars for a million tokens."""

    input: Decimal
    cache_write: Decimal
    cache_read: Decimal
    output: Decimal


def _prices(model: str, prompt_tokens: int) -> _Prices:
    if model == STRONG:
        return _Prices(Decimal(2), Decimal("2.50"), Decimal("0.10"), Decimal(10))
    if prompt_tokens > 100_000:
        return _Prices(Decimal("0.50"), Decimal("0.625"), Decimal("0.05"), Decimal("2.50"))
    return _Prices(Decimal("0.10"), Decimal("0.125"), Decimal("0.01"), Decimal("0.50"))


class AIError(RuntimeError):
    """The AI could not be used: no key, the service failed, or its reply was no good twice."""


class AnthropicKeyNotSet(AIError):
    """Its name says it, as job output has only that."""


# A request that got no further than this never reached Claude.
_NEVER_CONNECTED = (httpx2.ConnectError, httpx2.ConnectTimeout, httpx2.PoolTimeout)


def _client(key: str, last: Callable[[], Awaitable[None]]) -> anthropic.AsyncAnthropic:
    """No hidden retries, so every call is counted. The key goes only to Anthropic. `last` is done
    right before the first byte."""
    return anthropic.AsyncAnthropic(
        api_key=key,
        base_url="https://api.anthropic.com",
        max_retries=0,
        timeout=anthropic.Timeout(180, write=A_WRITE_MAY_TAKE_S),
        http_client=anthropic.DefaultAsyncHttpxClient(
            event_hooks={"request": [partial(ask_before_sending, then=last)]},
            follow_redirects=False,
        ),
    )


async def ask(
    conn: Conn,
    scope: str,
    *,
    purpose: str,
    model: str,
    system: str,
    content: list[Any],
    schema: dict[str, Any],
    part: int = 0,
) -> dict[str, Any] | None:
    """The reply as JSON, or None when it was cut off, refused or did not fit the schema.

    A scope, purpose, part and model are one piece of work in a run, and the request itself is one
    for the price job, whatever the day. What was answered before is answered again, and MayBePaid
    or TakenOver says why something is not sent.
    """
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise AnthropicKeyNotSet("ANTHROPIC_API_KEY is not set. Add it to .env to use the AI.")
    # The same for every tool, so the first call warms the cache for the rest.
    instructions: list[TextBlockParam] = [{"type": "text", "text": system, "cache_control": WARM}]
    digest = sha256(json.dumps([model, system, content, schema]).encode()).hexdigest()
    prices = scope.startswith("prices:")
    call = await reserve(
        conn,
        scope,
        purpose,
        model,
        _estimate(model, [instructions, content, schema]),
        attempt=f"prices:{digest}" if prices else f"{scope}:{purpose}:{part}:{model}",
        digest=digest,
    )
    if isinstance(call, Saved):
        if call.failed:
            raise AIError(call.failed)
        return call.reply
    try:
        # Claimed only once it is connected and nothing is left to wait for.
        async with _client(key, partial(claim, conn, call)) as client:
            reply = await client.messages.create(
                model=model,
                max_tokens=MAX_TOKENS,
                system=instructions,
                messages=[{"role": "user", "content": content}],
                output_config={
                    "effort": "medium",
                    "format": {"type": "json_schema", "schema": schema},
                },
            )
        answer, cost = _json(reply), _cost(model, reply.usage)
    except Exception as error:  # when cancelled its state stays, and says if it may be paid
        # These two are only raised before the first byte.
        if isinstance(error.__cause__, TakenOver):
            raise error.__cause__ from None
        if isinstance(error.__cause__, NotAllowed):
            await give_back(conn, call)
            raise error.__cause__ from None
        if isinstance(error, anthropic.APIStatusError) or isinstance(
            error.__cause__, _NEVER_CONNECTED
        ):
            # We cannot tell what this cost, so the full estimate stays. A price may be tried again.
            why = f"Claude did not answer: {type(error).__name__}"
            await settle(conn, call, "closed" if prices else "answered", failed=why)
            raise AIError(why) from error
        await settle(conn, call, "unsure")
        raise MayBePaid(f"Claude's answer was lost: {type(error).__name__}") from error
    await settle(conn, call, "answered", reply=answer, actual_usd=cost)
    return answer


def _estimate(model: str, request: list[Any]) -> Decimal:
    """More than the call can cost: a token is at least one byte, and all of it is new to the cache.

    The extra 2,000 is for what the service adds to explain the reply format.
    """
    tokens = len(json.dumps(request, ensure_ascii=False).encode()) + 2_000
    prices = _prices(model, tokens)
    return (tokens * prices.cache_write + MAX_TOKENS * prices.output) / 1_000_000


def _cost(model: str, usage: Usage | None) -> Decimal | None:
    if usage is None or usage.input_tokens is None or usage.output_tokens is None:  # pyright: ignore[reportUnnecessaryComparison]
        return None
    written = usage.cache_creation_input_tokens or 0
    read = usage.cache_read_input_tokens or 0
    prices = _prices(model, usage.input_tokens + written + read)
    total = (
        usage.input_tokens * prices.input
        + written * prices.cache_write
        + read * prices.cache_read
        + usage.output_tokens * prices.output
    )
    return total / 1_000_000


def _json(reply: Message) -> dict[str, Any] | None:
    if reply.stop_reason != "end_turn":
        return None
    try:
        value = json.loads("".join(b.text for b in reply.content if b.type == "text"))
    except ValueError:
        return None
    return value if isinstance(value, dict) else None
