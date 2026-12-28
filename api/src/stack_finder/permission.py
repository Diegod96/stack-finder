"""Whether paid work may go on. Who it is for may lose access while it waits."""

from collections.abc import Awaitable, Callable
from contextvars import ContextVar

from .shapes import SpendLimitReached

# Set for a run, and so for all that it starts. The daily price job has none.
_still_allowed: ContextVar[Callable[[], Awaitable[None]] | None] = ContextVar(
    "still_allowed", default=None
)


class NotAllowed(SpendLimitReached):
    """Raised before a paid request for someone whose access is over. It is not sent."""


def only_while(still_allowed: Callable[[], Awaitable[None]]) -> None:
    """From now on in this task, ask this before each paid request. It raises NotAllowed."""
    _still_allowed.set(still_allowed)


async def check_allowed() -> None:
    """Call this last before a paid request, after anything that can wait."""
    if still_allowed := _still_allowed.get():
        await still_allowed()
