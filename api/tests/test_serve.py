"""The fixture for tests of all layers works, and so does the gate behind a real server."""

import asyncio
import json
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx

from .workflow.conftest import body, request

PAGE = "http://localhost:3000"


async def _chunks() -> AsyncIterator[bytes]:
    for _ in range(200):
        yield b" " * 1000


async def test_a_run_through_a_real_server() -> None:
    process = await asyncio.create_subprocess_exec(
        *(sys.executable, "-m", "tests.serve", PAGE),
        cwd=Path(__file__).parents[1],
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    assert process.stdin and process.stdout and process.stderr

    async def tell(line: str) -> Any:
        assert process.stdin and process.stdout
        process.stdin.write(f"{line}\n".encode())
        return json.loads(await process.stdout.readline())

    try:
        async with asyncio.timeout(50):
            started = json.loads(await process.stdout.readline())
            proof = {"authorization": f"Bearer {started['settings']['API_INTERNAL_TOKEN']}"}

            async with httpx.AsyncClient(base_url=started["url"], trust_env=False) as http:
                assert (await http.get("/api/health")).status_code == 401
                assert (await http.get("/api/health", headers=proof)).json()["build"] == "build-1"
                a = proof | {"origin": PAGE, "content-type": "application/json"}
                too_much = await http.post("/api/projects", content=_chunks(), headers=a)
                assert too_much.status_code == 413

                sent = {"kind": "description", "text": "A Postgres app"}
                project = (await http.post("/api/projects", json=sent, headers=a)).json()
                start = body(request()) | {"project_id": project["id"]}
                key = {"idempotency-key": "0f8fad5b-d9cb-469f-a165-70867728950e"}
                check = "/api/run-preflight"
                said = (await http.post(check, json=start, headers=a | key)).json()
                assert said["existing"] is False
                key["x-stack-reservation"] = f"new:{said['owner']}:{said['digest']}"
                assert await tell("refuse start") == "ok"
                other = key | {"idempotency-key": "0f8fad5b-d9cb-469f-a165-70867728950f"}
                refused = await http.post("/api/runs", json=start, headers=a | other)
                assert refused.status_code == 503 and (await tell("rows"))["runs"] == 1
                assert set((await tell("calls")).values()) == {0}
                run = (await http.post("/api/runs", json=start, headers=a | key)).json()
                where = f"/api/runs/{run['id']}"
                while run["status"] == "running":
                    await asyncio.sleep(0.05)
                    run = (await http.get(where, headers=a)).json()
                assert run["status"] == "done" and run["report"]["decision"]["pick"]

                used = await tell("calls")
                assert used["facts"] == 3 and used["explain"] == 1
                assert (await tell("delete a"))["did"] == "deleted"
                assert (await http.get(where, headers=a)).status_code == 503
                assert await tell("calls") == used
            out, err = await process.communicate()  # its input ends, so it stops
            assert process.returncode == 0 and not out, err.decode()
            shut = err.decode().splitlines()  # only from `refuse start`
            assert len(shut) == 1 and shut[0].startswith("this database is shut: NoLedger")
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
