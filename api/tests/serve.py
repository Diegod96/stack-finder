"""The real API on a real port, offline, for tests of the page, the Worker and this together.

    cd api && uv run python -m tests.serve http://localhost:3000     # where the page is

It needs DATABASE_URL, for a database of its own that it drops at the end. It first prints one line
of JSON: its `url`, and the `settings` that the other layers must share. The key pair behind them is
made here and never leaves this process. After that it answers each line it is sent with one line:

    token a             a new session token for a, b, c or stranger, good for a minute
    session a revoked   what Clerk says from now on. `active` takes it back
    clerk down          or `clerk up`
    member a no         or `member a yes`
    calls               how often each outside thing was used so far

It stops when its input ends. Nothing here is part of the app: it replaces the same outside calls,
in its own process, that the other tests do.
"""

import asyncio
import json
import os
import socket
import sys

import httpx
import psycopg
import pytest
import uvicorn

from stack_finder import auth
from stack_finder.app import app
from stack_finder.db import migrate

from .conftest import add_people, go_offline, own_database, url_of
from .people import STRANGER, A, B, C, Clerk, settings, token
from .workflow.conftest import World

PEOPLE = {"a": A, "b": B, "c": C, "stranger": STRANGER}


def answer(line: str, origin: str, url: str, clerk: Clerk, world: World) -> object:
    match line.split():
        case ["token", name]:
            return token(PEOPLE[name], azp=origin)
        case ["session", name, status]:
            clerk.status[PEOPLE[name].session] = status
        case ["clerk", "down" | "up" as how]:
            clerk.broken = httpx.Response(500) if how == "down" else None
        case ["member", name, "yes" | "no" as how]:
            with psycopg.connect(url) as conn:
                conn.execute(
                    "update members set disabled_at = case when %s then now() end "
                    "where subject = %s",
                    [how == "no", PEOPLE[name].subject],
                )
        case ["calls"]:
            return {
                "clerk": clerk.asked.total(),
                "facts": world.asked.total(),
                "explain": world.explained,
                "prices": len(world.refreshed),
                "pages": world.pages_read,
                "stories": world.stories_read,
            }
        case _:
            raise SystemExit(f"tests.serve does not know: {line}")
    return "ok"


async def serve(origin: str, url: str, patch: pytest.MonkeyPatch) -> None:
    clerk, world = Clerk(), World()
    patch.setattr(auth, "transport", clerk.transport)
    world.replace(patch)
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    with socket.create_server(("127.0.0.1", 0)) as listening:
        running = asyncio.create_task(server.serve(sockets=[listening]))
        here = f"http://127.0.0.1:{listening.getsockname()[1]}"
        print(json.dumps({"url": here, "settings": settings(origin)}), flush=True)
        while line := await asyncio.to_thread(sys.stdin.readline):
            print(json.dumps(answer(line, origin, url, clerk, world)), flush=True)
        server.should_exit = True
        await running


def main(origin: str) -> None:
    with pytest.MonkeyPatch.context() as patch, own_database() as name:
        go_offline(patch)
        url = url_of(name)
        asyncio.run(migrate(url))
        add_people(url)
        for setting, value in (settings(origin) | {"DATABASE_URL": url}).items():
            patch.setitem(os.environ, setting, value)
        asyncio.run(serve(origin, url, patch))


if __name__ == "__main__":
    main(sys.argv[1])
