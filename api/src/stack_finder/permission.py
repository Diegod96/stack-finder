"""Whether paid work may go on. Who it is for may lose access while it waits."""

from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager, AsyncExitStack
from contextvars import ContextVar
from typing import Any

from .shapes import SpendLimitReached

# Set for a run, and so for all that it starts. The daily price job has none.
_still_allowed: ContextVar[Callable[[], Awaitable[None]] | None] = ContextVar(
    "still_allowed", default=None
)
_while_sending: ContextVar[Callable[[], AbstractAsyncContextManager[None]] | None] = ContextVar(
    "while_sending", default=None
)

# For each part of a paid request to leave this machine. Until then nobody can be deleted.
A_WRITE_MAY_TAKE_S = 8


class NotAllowed(SpendLimitReached):
    """Raised before a paid request for someone whose access is over. It is not sent."""


def only_while(
    still_allowed: Callable[[], Awaitable[None]],
    while_sending: Callable[[], AbstractAsyncContextManager[None]] | None = None,
) -> None:
    """From now on in this task, ask `still_allowed` before each paid request, and send it inside
    `while_sending`. Both raise NotAllowed."""
    _still_allowed.set(still_allowed)
    _while_sending.set(while_sending)


async def check_allowed() -> None:
    """Call this before a paid request, after anything that can wait. It is not the last look: that
    is `ask_before_sending`."""
    if still_allowed := _still_allowed.get():
        await still_allowed()


async def ask_before_sending(
    request: Any, then: Callable[[], Awaitable[None]] | None = None
) -> None:
    """A request hook for the httpx client of every paid service. Connecting can take long, so this
    asks once more after it, last before the first byte, and holds what `while_sending` holds until
    the last byte is handed to this machine's socket. Never while the reply is awaited.

    `then` comes after even that wait. Nothing is sent when it raises."""
    while_sending = _while_sending.get()
    if while_sending is None and then is None:
        return
    held = AsyncExitStack[bool | None]()

    async def trace(event: str, _: object) -> None:
        match event.partition(".")[2]:
            case "send_request_headers.started":
                if while_sending:
                    await held.enter_async_context(while_sending())
                try:
                    if then:
                        await then()
                except BaseException:
                    await held.aclose()
                    raise
            case (
                "send_request_headers.failed"
                | "send_request_body.failed"
                | "send_request_body.complete"
            ):
                await held.aclose()
            case _:
                pass

    request.extensions["trace"] = trace
