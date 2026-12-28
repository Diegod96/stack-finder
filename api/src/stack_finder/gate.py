"""Everything a request must pass before a route sees it, and what every answer has in common.

Only our own Worker gets in, with API_INTERNAL_TOKEN. For a person it also passes on their Clerk
session token, which is verified here again. auth.py then asks whether they are a member.
"""

import hmac
import logging
import re
import traceback

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import auth

MOST_BODY = 131_072
MOST_QUERY = 8_192
# Our ids are hex, or named like `sample`. Nothing encoded, empty or relative.
PATH = re.compile(rb"(/[A-Za-z0-9_-]+)+")
INTERNAL = {b"/api/health", b"/api/unfinished-runs"}

log = logging.getLogger(__name__)


class _Gone(Exception):
    """The caller hung up."""


class Gate:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = False

        async def private(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                MutableHeaders(scope=message)["cache-control"] = "no-store"
            await send(message)

        try:
            await self.app(scope, await _checked(scope, receive), private)
        except _Gone:
            return
        except HTTPException as refused:
            answer = JSONResponse({"detail": refused.detail}, refused.status_code)
            await answer(scope, receive, private)
        except Exception as error:
            # Where it broke and not what it said, which could hold an address or someone's text.
            where = "".join(traceback.format_tb(error.__traceback__))
            log.error("a request failed: %s\n%s", type(error).__name__, where)
            if not started:
                answer = JSONResponse({"detail": "Something went wrong. Try again."}, 500)
                await answer(scope, receive, private)


async def _checked(scope: Scope, receive: Receive) -> Receive:
    headers = Headers(scope=scope)
    ours = auth.settings()
    if ours is None or not _same(headers.getlist("authorization"), f"Bearer {ours.internal_token}"):
        raise HTTPException(401, "Not allowed")
    path = scope.get("raw_path") or scope["path"].encode()
    if not PATH.fullmatch(path):
        raise HTTPException(404, "Not Found")
    if len(scope["query_string"]) > MOST_QUERY:
        raise HTTPException(413, "The address is too long")
    tokens = headers.getlist("x-stack-user-token")
    if path in INTERNAL:
        if tokens:  # a person is never let in here, whoever passes them on
            raise HTTPException(404, "Not Found")
        scope["stack_finder.internal"] = True
        return receive
    who = auth.verify(tokens[0]) if len(tokens) == 1 else None
    if who is None:
        raise HTTPException(401, "Sign in first")
    auth.count_request(who)
    scope["stack_finder.who"] = who
    if scope["method"] != "POST":  # nothing else has a body that a route reads
        return receive
    if headers.getlist("origin") != [ours.origin]:
        raise HTTPException(403, "This request did not come from Stack Finder")
    kind = headers.get("content-type", "").split(";")[0].strip().lower()
    if kind != "application/json" or "content-encoding" in headers:
        raise HTTPException(415, "Send plain JSON")
    return await _whole_body(receive)


def _same(given: list[str], wanted: str) -> bool:
    return len(given) == 1 and hmac.compare_digest(given[0].encode(), wanted.encode())


async def _whole_body(receive: Receive) -> Receive:
    """Read here and counted as it arrives, whatever its headers say about its length."""
    body = bytearray()
    more = True
    while more:
        message = await receive()
        if message["type"] == "http.disconnect":
            raise _Gone
        body += message.get("body", b"")
        if len(body) > MOST_BODY:
            raise HTTPException(413, "The request is too large")
        more = message.get("more_body", False)
    left: list[Message] = [{"type": "http.request", "body": bytes(body), "more_body": False}]

    async def again() -> Message:
        return left.pop() if left else await receive()

    return again
