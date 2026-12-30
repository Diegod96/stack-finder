"""The answers behind the sliders and questions of one decision: what else could happen.

A person asks for them after each edit, and only the newest edit matters. So they are worked out
one by one, and stop for a newer call of the same tab and wait for any decision someone waits for.
"""

import asyncio
import time
from collections import deque
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from decimal import Decimal
from itertools import count
from typing import Literal, NamedTuple

from fastapi import HTTPException

from .categories import SLIDERS
from .shapes import BudgetTest, DecideRequest, Decision, FeatureTest, Need, NeedEdit, Report, Size

PER_PAGE = 24
BATCHES_PER_MINUTE = 40
ANOTHER_MAY_TAKE_S = 5  # in another tab
A_BATCH_MAY_TAKE_S = 15
A_TAB_IS_KEPT_S = 45

type Kind = Literal["below", "above", "yes", "no", "size", "no_budget"]


@dataclass
class _Tab:
    generation: int
    turn: int
    used: float
    # The last answer, as whether anything fits decides if there is a hint about the budget.
    edit: DecideRequest | None = None
    outcome: str | None = None
    decided: float = 0


# ponytail: in memory, like the count in auth.py, so it holds for one process, which is all there is
_generations = count(1)
_tabs: dict[tuple[str, str], _Tab] = {}
_batches = deque[float]()
_working = asyncio.Lock()
_first = 0  # decisions that someone waits for now


def _key(request: DecideRequest) -> tuple[str, str]:
    # Nothing has checked the report's id yet, and ours are shorter than this.
    return request.report_id[:64], request.tab or ""


def _tab_of(request: DecideRequest) -> _Tab | None:
    return _tabs.get(_key(request))


def newest(request: DecideRequest) -> int:
    """Gives this call the next number. What the same tab asked earlier about the report is old
    from now on, also what has yet to come: calls can pass each other on the way, and only the
    page knows their order. Call this before anything can wait."""
    if request.tab is None or request.turn is None:
        return 0
    now = time.monotonic()
    tab = _tab_of(request)
    if tab and request.turn < tab.turn:
        raise _old()
    if tab is None:
        tab = _tabs[_key(request)] = _Tab(0, 0, now)
    tab.generation, tab.turn, tab.used = next(_generations), request.turn, now
    return tab.generation


def forget() -> None:
    """When there is no owner any more. What is still being worked out is then old."""
    _tabs.clear()


def forget_old() -> None:
    """Of a tab that stopped asking, such as one that was closed. An edit goes that long after it
    was answered, as a call that is refused must not keep it here."""
    now = time.monotonic()
    for key, tab in [*_tabs.items()]:
        if now - tab.used >= A_TAB_IS_KEPT_S:
            del _tabs[key]
        elif now - tab.decided >= A_TAB_IS_KEPT_S:
            tab.edit = tab.outcome = None


def _old() -> HTTPException:
    return HTTPException(409, "A newer edit took its place")


def _is_about(request: DecideRequest, edit: DecideRequest) -> bool:
    return edit == request.model_copy(update={"hints": None, "turn": edit.turn})


def check_newest(request: DecideRequest, generation: int) -> None:
    tab = _tab_of(request)
    if tab is None or tab.generation != generation:
        raise _old()


def remember(request: DecideRequest, generation: int, decision: Decision) -> None:
    """Unless a newer call came. Then this one is not what its hints will be about."""
    tab = _tab_of(request)
    if tab and tab.generation == generation:
        tab.edit, tab.outcome, tab.decided = request, decision.outcome, time.monotonic()


def outcome(request: DecideRequest) -> str | None:
    """Of the decision that these hints are about, when it was this tab's last one."""
    tab = _tab_of(request)
    return tab.outcome if tab and tab.edit and _is_about(request, tab.edit) else None


@contextmanager
def first() -> Iterator[None]:
    """For a decision that someone waits for. No hint is worked out until it is done."""
    global _first
    _first += 1
    try:
        yield
    finally:
        _first -= 1


async def let_others_first() -> None:
    await asyncio.sleep(0.001)  # not 0, so that a call that just arrived gets to `first`
    while _first:  # noqa: ASYNC110  `batch` ends it after a while
        await asyncio.sleep(0.005)


@asynccontextmanager
async def batch() -> AsyncIterator[None]:
    """One at a time. Counted before any work, and also when it is then stopped."""
    now = time.monotonic()
    while _batches and now - _batches[0] >= 60:
        _batches.popleft()
    if len(_batches) >= BATCHES_PER_MINUTE:
        raise HTTPException(429, "Too many edits. Wait a minute and try again.")
    _batches.append(now)
    try:
        async with asyncio.timeout(ANOTHER_MAY_TAKE_S):
            await _working.acquire()
    except TimeoutError:
        raise HTTPException(503, "Other hints are still being worked out.") from None
    try:
        async with asyncio.timeout(A_BATCH_MAY_TAKE_S):
            yield
    except TimeoutError:
        raise HTTPException(503, "That took too long. Try again.") from None
    finally:
        _working.release()


class Variant(NamedTuple):
    kind: Kind
    about: str
    asks: DecideRequest
    """The same as when a person made this change too."""


def variants(
    report: Report, request: DecideRequest, needs: list[Need], sizes: list[Size]
) -> list[Variant]:
    """All of them, in the same order each time. `needs` are the saved ones with the edits.
    The one without a budget is last, and counts only when nothing fits. When that is not known from
    the tab's last answer, that answer is worked out once more to tell. So a page can take one
    evaluation more than it has hints: 25 for a full one, and one before a last page that would hold
    nothing else is refused."""
    category, size = report.decision.inputs.category, request.size
    matters = [need for need in needs if category in need.categories]
    found: list[Variant] = []

    def add(kind: Kind, about: str, **change: object) -> None:
        plain = {"tab": None, "turn": None, "hints": None}
        found.append(Variant(kind, about, request.model_copy(update=plain | change)))

    def answered(new: list[NeedEdit]) -> list[NeedEdit]:
        ids = {edit.id for edit in new}
        return [edit for edit in request.needs if edit.id not in ids] + new

    # Only one amount is unsure, and only on one side, so `flip` is the nearest change there.
    start = next((s for s in report.sizes if s.name == size.name), size)
    exact = {
        m: e.model_copy(update={"low": e.value, "high": e.value}) for m, e in size.usage.items()
    }
    for metric in SLIDERS[category]:
        value, begun = exact[metric].value, start.usage[metric]
        sides: tuple[tuple[Kind, str, Decimal], ...] = (
            ("below", "low", min(begun.low, value)),
            ("above", "high", max(begun.high, value)),
        )
        for kind, end, until in sides:
            if until != value:
                usage = exact | {metric: exact[metric].model_copy(update={end: until})}
                add(kind, metric, size=size.model_copy(update={"usage": usage}))
    for need in matters:
        if need.question and isinstance(need.test, FeatureTest):
            add("yes", need.id, needs=answered([NeedEdit(id=need.id, level="must")]))
            add("no", need.id, needs=answered([NeedEdit(id=need.id, level="not_needed")]))
    for other in sizes:
        if other.name != size.name:
            add("size", other.name, size=other)
    budgets = [
        NeedEdit(id=n.id, level="not_needed", max_usd_per_month=n.test.max_usd_per_month)
        for n in matters
        if n.level == "must" and isinstance(n.test, BudgetTest)
    ]
    if budgets:
        add("no_budget", "", needs=answered(budgets))
    return found


def page_of(found: list[Variant], page: int) -> tuple[list[Variant], int | None]:
    """With the number of the next page, if there is one. The first page is always there."""
    begin, end = page * PER_PAGE, (page + 1) * PER_PAGE
    if begin and begin >= len(found):
        raise HTTPException(422, "There is no such page")
    return found[begin:end], page + 1 if end < len(found) else None
