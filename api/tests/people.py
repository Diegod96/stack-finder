"""The owner, two who were it before, and clients that send what our Worker sends."""

from typing import NamedTuple
from uuid import UUID, uuid4

import httpx
import psycopg
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from stack_finder.app import app, digest_of
from stack_finder.shapes import StartRequest

ORIGIN = "http://localhost:43210"
INTERNAL_TOKEN = "internal-canary-5f1c"


class Person(NamedTuple):
    """As `members` names them."""

    issuer: str
    subject: str


# A is the owner. B and C were, and are disabled. `only` changes that.
A, B, C = (Person("https://people.test.invalid", f"user_{name}") for name in ("a", "b", "c"))
A_ID, B_ID, C_ID = (UUID(int=n) for n in (0xA, 0xB, 0xC))


def only(url: str, *who: Person) -> None:
    """These are active from now on, and nobody else. Whoever is deleted stays out."""
    subjects = [person.subject for person in who]
    with psycopg.connect(url) as conn:
        conn.execute(
            "update members set disabled_at = now() "
            "where disabled_at is null and subject <> all(%s)",
            [subjects],
        )
        conn.execute(
            "update members m set disabled_at = null "
            "where disabled_at is not null and subject = any(%s) "
            "and not exists (select from deletions d where d.owner_id = m.id)",
            [subjects],
        )


def settings(origin: str = ORIGIN) -> dict[str, str]:
    """What the app is given when it starts."""
    return {
        "API_INTERNAL_TOKEN": INTERNAL_TOKEN,
        "APP_ORIGIN": origin,
        "STACK_FINDER_BUILD_ID": "build-1",
    }


async def _private(response: httpx.Response) -> None:
    assert response.headers.get_list("cache-control") == ["no-store"]
    assert response.headers["content-type"] == "application/json"


async def _checked_first(request: httpx.Request) -> None:
    """What our Worker adds to a start, when the test does not say: a new key, and a run of the day
    set aside for exactly this. It asks the API for the last two, and here they are worked out."""
    if request.url.path not in ("/api/runs", "/api/run-preflight") or request.method != "POST":
        return
    request.headers.setdefault("idempotency-key", str(uuid4()))
    if request.url.path == "/api/runs" and "x-stack-reservation" not in request.headers:
        try:
            digest = digest_of(StartRequest.model_validate_json(request.content))
        except (ValidationError, HTTPException, httpx.RequestNotRead):
            digest = "0" * 64  # it is refused before anyone looks
        request.headers["x-stack-reservation"] = f"new:{A_ID.hex}:{digest}"


def our_worker() -> AsyncClient:
    """Its own calls. Every answer, whatever it is, must be JSON that nothing in between keeps."""
    return AsyncClient(
        transport=ASGITransport(app),
        base_url="http://test",
        headers={"authorization": f"Bearer {INTERNAL_TOKEN}"},
        event_hooks={"request": [_checked_first], "response": [_private]},
    )


def the_page() -> AsyncClient:
    """What our Worker passes on for the page."""
    client = our_worker()
    client.headers["origin"] = ORIGIN
    return client
