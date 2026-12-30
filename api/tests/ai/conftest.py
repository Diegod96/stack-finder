import json
from collections.abc import Awaitable, Callable
from typing import Any

import httpx2
import pytest
from anthropic import AsyncAnthropic, DefaultAsyncHttpxClient

from stack_finder.ai import claude

USAGE = {"input_tokens": 1_000, "output_tokens": 200}


def message(
    reply: object, *, usage: dict[str, int] | None = USAGE, stop: str = "end_turn"
) -> dict[str, Any]:
    """A saved reply, in the shape of the Messages API. It thinks first, as current models do."""
    text = reply if isinstance(reply, str) else json.dumps(reply)
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude",
        "content": [
            {"type": "thinking", "thinking": "", "signature": "x"},
            {"type": "text", "text": text},
        ],
        "stop_reason": stop,
        "stop_sequence": None,
    } | ({"usage": usage} if usage else {})


class Transport(httpx2.MockTransport):
    """Says when it would send the first and the last byte, as a real connection does."""

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        await request.extensions["trace"]("http11.send_request_headers.started", {})
        await request.extensions["trace"]("http11.send_request_body.complete", {})
        return await super().handle_async_request(request)


def offline(real: AsyncAnthropic, transport: Transport) -> AsyncAnthropic:
    hooks = real._client.event_hooks  # pyright: ignore[reportPrivateUsage]
    return real.with_options(
        http_client=DefaultAsyncHttpxClient(transport=transport, event_hooks=hooks)
    )


class Claude:
    """Answers with saved replies, in order. No request leaves this process."""

    def __init__(self) -> None:
        self.replies: list[dict[str, Any] | int] = []  # a number is an HTTP error
        self.asked: list[dict[str, Any]] = []
        self.hosts: set[str] = set()

    async def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.asked.append(json.loads(request.content))
        self.hosts.add(str(request.url))
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, int):
            error = {"type": "error", "error": {"type": "api_error", "message": "no"}}
            return httpx2.Response(reply, json=error)
        return httpx2.Response(200, json=reply)

    @property
    def models(self) -> list[str]:
        return [body["model"] for body in self.asked]


@pytest.fixture
def ai(monkeypatch: pytest.MonkeyPatch) -> Claude:
    fake = Claude()
    real = claude._client  # pyright: ignore[reportPrivateUsage]

    def client(key: str, last: Callable[[], Awaitable[None]]) -> AsyncAnthropic:
        return offline(real(key, last), Transport(fake.handle))

    monkeypatch.setattr(claude, "_client", client)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "made-up")
    return fake
