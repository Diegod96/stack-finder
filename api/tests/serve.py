"""The real API on a real port, offline, for tests of the page, the Worker and this together.

    cd api && uv run python -m tests.serve http://localhost:3000     # where the page is

It needs DATABASE_URL, for a database of its own that it drops at the end. It first prints one line
of JSON: its `url`, and the `settings` that the other layers must share. Its database has one owner,
called a here. After that it answers each line it is sent with one line:

    delete a            the operator's real command, in a process of its own. Only a, made up here
    calls               how often each outside thing was used so far
    rows                how much is saved
    found beta          how often a run has saved that it is done with this product
    refuse start        the next run is saved, and then nobody can tell whether it may start
    hold commit         the next start waits while it is saved that it may work. `held` says whether
                        one does, and `let commit` or `fail commit` ends it
    forget              how much was asked in the last minute
    later               every run was saved a minute earlier than it was
    hang beta           its facts never come. `hang nothing` ends that for later questions
    stop                as when its container stops. `start` starts it again, on the same port

It stops when its input ends. Nothing here is part of the app: it replaces the same outside calls,
in its own process, that the other tests do.
"""

import asyncio
import json
import os
import socket
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import psycopg
import pytest
import uvicorn

from stack_finder import auth, suppression, workflow
from stack_finder.app import app
from stack_finder.db import migrate

from .conftest import go_offline, make_ledger, own_database, url_of
from .people import A_ID, A, settings
from .workflow.conftest import World


def answer(line: str, url: str, world: World) -> object:
    match line.split():
        case ["calls"]:
            return {
                "facts": world.asked.total(),
                "explain": world.explained,
                "prices": len(world.refreshed),
                "pages": world.pages_read,
                "stories": world.stories_read,
            }
        case ["rows"]:
            tables = ("projects", "imports", "runs", "reports", "run_events", "ai_calls")
            with psycopg.connect(url) as conn:
                counts = [conn.execute(f"select from {t}".encode()).rowcount for t in tables]
            return dict(zip(tables, counts, strict=True))
        case ["found", product]:
            with psycopg.connect(url) as conn:
                return conn.execute(
                    "select from checkpoint_writes "
                    "where channel = 'found' and position(%s::bytea in blob) > 0",
                    [f"{product}/small".encode()],
                ).rowcount
        case ["forget"]:
            auth._recent.clear()  # pyright: ignore[reportPrivateUsage]
        case ["later"]:
            with psycopg.connect(url) as conn:
                conn.execute("update runs set created_at = created_at - interval '1 min'")
        case ["hang", name]:
            world.hang_on = {name} - {"nothing"}
        case _:
            raise SystemExit(f"tests.serve does not know: {line}")
    return "ok"


async def delete_a(url: str) -> object:
    """As an operator does it: ask, and then confirm. Its output says nothing about who it is."""
    who = {"owner_id": str(A_ID), "issuer": A.issuer, "subject": A.subject}
    said = dict[str, object]()
    for _ in range(2):
        process = await asyncio.create_subprocess_exec(
            *(sys.executable, "-m", "stack_finder", "deletion", "delete"),
            env=os.environ | {"DELETION_DATABASE_URL": url},
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
        )
        out, _ = await process.communicate(json.dumps(who).encode())
        said = json.loads(out)
        if "code" not in said:
            break
        who["code"] = str(said["code"])
    return said


async def serve(origin: str, url: str, patch: pytest.MonkeyPatch) -> None:
    world = World()
    world.replace(patch)
    start_run = workflow.start_run

    async def refuse(run_id: str, db_url: str) -> bool:
        """The real one, at a moment when the ledger cannot be read."""
        patch.setattr(workflow, "start_run", start_run)
        with pytest.MonkeyPatch.context() as moment:
            moment.delenv("DELETION_LEDGER")
            moment.setattr(suppression, "LOOK_AGAIN_S", ())
            return await start_run(run_id, db_url)

    real_commit, saving = psycopg.AsyncConnection.commit, list[asyncio.Future[None]]()

    async def commit(conn: psycopg.AsyncConnection) -> None:
        task = asyncio.current_task()
        if task and task.get_name().startswith("run "):
            patch.setattr(psycopg.AsyncConnection, "commit", real_commit)
            saving.append(asyncio.get_running_loop().create_future())
            await saving[-1]
        await real_commit(conn)

    async def begin(port: int) -> tuple[uvicorn.Server, asyncio.Task[None], int]:
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        listening = socket.create_server(("127.0.0.1", port))  # the server closes it
        port = listening.getsockname()[1]
        running = asyncio.create_task(server.serve(sockets=[listening]))
        while not server.started:  # so whoever is told may ask at once
            if running.done():
                raise SystemExit("the API did not start")
            await asyncio.sleep(0.01)
        return server, running, port

    server, running, port = await begin(0)
    here = f"http://127.0.0.1:{port}"
    print(json.dumps({"url": here, "settings": settings(origin)}), flush=True)
    while line := await asyncio.to_thread(sys.stdin.readline):
        said: object = "ok"
        match line.split():
            case ["refuse", "start"]:
                patch.setattr(workflow, "start_run", refuse)
            case ["hold", "commit"]:
                patch.setattr(psycopg.AsyncConnection, "commit", commit)
            case ["held"]:
                said = bool(saving)
            case ["let", "commit"]:
                saving.pop().set_result(None)
            case ["fail", "commit"]:
                saving.pop().set_exception(psycopg.OperationalError("made up"))
            case ["delete", "a"]:
                said = await delete_a(url)
            case ["stop"]:
                server.should_exit = True
                await running
            case ["start"]:
                server, running, _ = await begin(port)
            case _:
                said = answer(line, url, world)
        print(json.dumps(said), flush=True)
    server.should_exit = True
    await running


def main(origin: str) -> None:
    with (
        pytest.MonkeyPatch.context() as patch,
        TemporaryDirectory() as folder,
        own_database() as name,
    ):
        go_offline(patch)
        url = url_of(name)
        asyncio.run(migrate(url))
        with psycopg.connect(url) as conn:
            add = "insert into members (id, issuer, subject) values (%s, %s, %s)"
            conn.execute(add, [A_ID, *A])
        ledger = Path(folder, "ledger.json")
        make_ledger(url, ledger)
        ours = {"DATABASE_URL": url, "DELETION_LEDGER": str(ledger)}
        for setting, value in (settings(origin) | ours).items():
            patch.setitem(os.environ, setting, value)
        asyncio.run(serve(origin, url, patch))


if __name__ == "__main__":
    main(sys.argv[1])
