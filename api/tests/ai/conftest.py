import json
from collections.abc import Callable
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
    real: Callable[[str], AsyncAnthropic] = claude._client  # pyright: ignore[reportPrivateUsage]

    def client(key: str) -> AsyncAnthropic:
        http = DefaultAsyncHttpxClient(transport=httpx2.MockTransport(fake.handle))
        return real(key).with_options(http_client=http)

    monkeypatch.setattr(claude, "_client", client)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "made-up")
    return fake
