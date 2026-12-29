"""One key is one run, whatever is asked again, by whom and when. cloud/ sets a run of the day aside
in between the two calls, and is not here: `add` stands for what it says."""

import asyncio
from typing import Any
from uuid import uuid4

import pytest

from stack_finder import workflow
from stack_finder.app import digest_of
from stack_finder.db import Conn, connect
from stack_finder.shapes import METRICS, StartRequest
from stack_finder.workflow import runs

from .conftest import save_project, save_run, start
from .people import A_ID, B_ID, A, B, Clerk, acting_as
from .test_access import until, written
from .test_deletion import until_blocked
from .workflow.conftest import World, body, finished, request, world

__all__ = ["world"]  # a fixture

KEY = "0f8fad5b-d9cb-469f-a165-70867728950e"
DIGEST = digest_of(StartRequest.model_validate(body(request())))
NEW, PRIOR = f"new:{A_ID.hex}:{DIGEST}", f"prior:{A_ID.hex}:{DIGEST}"
MAYBE = {"detail": "This may have started already. Try again later."}
WAITING = {"detail": "A run may be about to start. Ask again."}


@pytest.fixture(autouse=True)
async def database(db_url: str, db: Conn, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", db_url)
    await save_project(db, request().project)


async def begin(
    how: str = NEW, key: str = KEY, sent: Any = None, client: Any = None
) -> tuple[int, Any]:
    given = {"idempotency-key": key, "x-stack-reservation": how}
    if client is None:
        async with acting_as(A) as client:
            return await begin(how, key, sent, client)
    answer = await client.post("/api/runs", json=sent or body(request()), headers=given)
    assert "x-no-capacity" not in answer.headers  # only cloud/ can say that
    return answer.status_code, answer.json()


async def check(key: str = KEY, sent: Any = None) -> tuple[int, Any]:
    async with acting_as(A) as client:
        given = {"idempotency-key": key}
        answer = await client.post(
            "/api/run-preflight", json=sent or body(request()), headers=given
        )
    return answer.status_code, answer.json()


async def unfinished() -> tuple[int, Any]:
    async with acting_as(None) as cloud:
        answer = await cloud.get("/api/unfinished-runs")
    return answer.status_code, answer.json()


async def age(db: Conn, how: str) -> None:
    await db.execute("update runs set created_at = now() - %s::interval", [how])
    await db.commit()


def did(world: World) -> tuple[int, ...]:
    return world.asked.total(), world.explained, world.pages_read, world.stories_read


# --- One key, one run ---------------------------------------------------------


async def test_the_check_says_who_and_what_and_saves_nothing(
    db: Conn, world: World, clerk: Clerk
) -> None:
    before = await written(db)
    said = {"owner": A_ID.hex, "digest": DIGEST, "existing": False}
    assert await check() == (200, said)
    assert await check() == (200, said) and clerk.asked["sess_a"] == 2  # it asks each time
    assert await written(db) == before and world.untouched()
    assert (await begin())[0] == 202
    assert await check() == (200, said | {"existing": True})


async def test_a_retry_finds_the_run_and_pays_for_nothing(db: Conn, world: World) -> None:
    status, first = await begin()  # and say that this answer was lost
    assert status == 202
    run = await finished(db, first["id"])
    before = await written(db), did(world)
    for how in (PRIOR, NEW):  # also when cloud/ does not remember it any more
        status, again = await begin(how)
        assert status == 200 and again == run.model_dump(mode="json") and again["report"]
    await age(db, "400 days")
    assert await check() == (200, {"owner": A_ID.hex, "digest": DIGEST, "existing": True})
    status, again = await begin()
    assert status == 200 and again["id"] == run.id
    assert (await written(db), did(world)) == before


async def test_the_same_key_many_times_at_once(db: Conn, world: World) -> None:
    async with acting_as(A) as client:
        answers = await asyncio.gather(*(begin(client=client) for _ in range(6)))
    assert sorted(status for status, _ in answers) == [200] * 5 + [202]
    assert len({said["id"] for _, said in answers}) == 1
    run = await finished(db, answers[0][1]["id"])
    assert run.status == "done" and did(world) == (3, 1, 3, 1)
    assert (await db.execute("select from runs")).rowcount == 1


@pytest.mark.parametrize("ends", ["saved", "undone"])
async def test_a_start_waits_for_the_same_one_that_is_being_saved(
    ends: str, db: Conn, db_url: str, world: World
) -> None:
    first = await workflow.save_run(db, request(), owner_id=A_ID, key=KEY, digest=DIGEST)
    assert first
    second = asyncio.create_task(begin())
    await until_blocked(db_url)
    assert not second.done()
    await (db.commit() if ends == "saved" else db.rollback())
    status, said = await second
    assert (status, said["id"] == first.id) == ((200, True) if ends == "saved" else (202, False))
    assert (await db.execute("select from runs")).rowcount == 1
    if ends == "saved":  # it only found it
        assert world.untouched() and said["status"] == "running"


async def test_the_same_key_for_something_else(db: Conn, world: World) -> None:
    status, run = await begin()
    assert status == 202
    await finished(db, run["id"])
    before = await written(db), did(world)
    other = body(request()) | {"product_ids": ["alpha"]}
    digest = digest_of(StartRequest.model_validate(other))
    assert digest != DIGEST
    said = {"detail": "This start was already used for something else. Start again."}
    assert await check(sent=other) == (409, said)
    for how in ("new", "prior"):
        assert await begin(f"{how}:{A_ID.hex}:{digest}", sent=other) == (409, said)
    assert (await written(db), did(world)) == before


async def test_amounts_that_this_kind_of_tool_does_not_use_change_nothing() -> None:
    sent = body(request())
    every = sent["size"]["usage"]
    only = {name: every[name] for name in METRICS[request().category]}
    assert only != every
    one, two = (
        digest_of(StartRequest.model_validate(sent | {"size": sent["size"] | {"usage": usage}}))
        for usage in (only, every)
    )
    assert one == two


async def test_the_same_key_of_someone_else_is_another_start(db: Conn, world: World) -> None:
    theirs = request()
    theirs.project.id = "p-b"
    await save_project(db, theirs.project, B_ID)
    status, mine = await begin()
    assert status == 202
    sent = body(theirs)
    digest = digest_of(StartRequest.model_validate(sent))
    async with acting_as(B) as client:
        given = {"idempotency-key": KEY}
        checked = await client.post("/api/run-preflight", json=sent, headers=given)
        assert checked.json() == {"owner": B_ID.hex, "digest": digest, "existing": False}
        assert await begin(f"prior:{B_ID.hex}:{digest}", sent=sent, client=client) == (503, MAYBE)
        status, other = await begin(f"new:{B_ID.hex}:{digest}", sent=sent, client=client)
        assert status == 202 and other["id"] != mine["id"]
        assert (await client.get(f"/api/runs/{mine['id']}")).status_code == 404


# --- What cloud/ must say -----------------------------------------------------


async def test_an_earlier_try_that_left_no_run_never_becomes_one(db: Conn, world: World) -> None:
    before = await written(db)
    for _ in range(2):
        assert await begin(PRIOR) == (503, MAYBE)
    assert await written(db) == before and world.untouched()


@pytest.mark.parametrize(
    "given",
    [
        None,
        "",
        "new",
        f"old:{A_ID.hex}:{DIGEST}",
        f"NEW:{A_ID.hex}:{DIGEST}",
        f"new:{A_ID}:{DIGEST}",
        f"{NEW}, {NEW}",
        [NEW, NEW],
        f"new:{B_ID.hex}:{DIGEST}",
        f"new:{A_ID.hex}:{'0' * 64}",
        f"prior:{B_ID.hex}:{DIGEST}",
    ],
    ids=str,
)
async def test_a_start_that_was_not_set_aside_for_exactly_this(
    given: Any, db: Conn, world: World
) -> None:
    before = await written(db)
    all = [("idempotency-key", KEY), ("content-type", "application/json")]
    all += [("x-stack-reservation", one) for one in (given if isinstance(given, list) else [given])]
    async with acting_as(A) as client:
        if given is None:
            client.event_hooks["request"] = []  # which would add it
            all.pop()
        content = StartRequest.model_validate(body(request())).model_dump_json()
        answer = await client.post("/api/runs", content=content, headers=all)
    assert (answer.status_code, answer.json()) == (
        400,
        {"detail": "This start was not checked first"},
    )
    assert await written(db) == before and world.untouched()


@pytest.mark.parametrize(
    "keys",
    [
        [],
        [""],
        [KEY, KEY],
        [f"{KEY}, {KEY}"],
        [KEY.upper()],
        [KEY.replace("-", "")],
        [f"{{{KEY}}}"],
        ["0f8fad5b-d9cb-169f-a165-70867728950e"],  # another version
        ["0f8fad5b-d9cb-469f-c165-70867728950e"],  # another variant
    ],
    ids=str,
)
async def test_a_start_without_one_good_key(keys: list[str], db: Conn, world: World) -> None:
    before = await written(db)
    all = [("x-stack-reservation", NEW), ("content-type", "application/json")]
    all += [("idempotency-key", key) for key in keys]
    async with acting_as(A) as client:
        client.event_hooks["request"] = []
        for url in ("/api/run-preflight", "/api/runs"):
            answer = await client.post(url, json=body(request()), headers=all)
            assert (answer.status_code, answer.json()) == (
                400,
                {"detail": "This start has no valid key"},
            )
    assert await written(db) == before and world.untouched()


# --- A run that was saved, and never accepted ---------------------------------


async def test_a_start_that_was_lost_halfway(db: Conn, world: World) -> None:
    """As when the process ends right after the run was saved. Nothing here knows of it then."""
    run = await workflow.save_run(db, request(), owner_id=A_ID, key=KEY, digest=DIGEST)
    await db.commit()
    assert run
    await age(db, "30 s")
    assert await unfinished() == (503, WAITING)  # it may still be on its way, in another process
    status, said = await begin(PRIOR)
    assert (status, said["id"], said["status"]) == (200, run.id, "running")
    await age(db, "61 s")
    assert await unfinished() == (200, [])
    for how in (PRIOR, NEW):
        status, said = await begin(how)
        assert (status, said["id"], said["status"]) == (200, run.id, "failed")
    assert "start a new run" in said["error"] and world.untouched()


async def test_reading_a_lost_run_ends_it_too(db: Conn, db_url: str, world: World) -> None:
    """Also when nobody ever asks for the unfinished ones again."""
    run = await save_run(db, request())
    await db.commit()
    url = f"/api/runs/{run.id}"
    async with acting_as(A) as mine, acting_as(B) as other:
        await age(db, "30 s")
        assert (await mine.get(url)).json()["status"] == "running"
        await age(db, "61 s")
        assert (await other.get(url)).status_code == 404
        async with connect(db_url) as conn:  # as `start_run` does, until it is accepted or not
            await conn.execute("select from runs for update")
            assert (await mine.get(url)).json()["status"] == "running"
        said = (await mine.get(url)).json()
        assert said["status"] == "failed" and "start a new run" in said["error"]
    await db.rollback()
    ended = await db.execute("select from runs where status = 'failed' and finished_at is not null")
    assert ended.rowcount == 1 and world.untouched()


async def test_reading_an_accepted_run_does_not_go_on_with_it(db: Conn, world: World) -> None:
    run = await save_run(db, request())
    await db.execute("update runs set session_id = %s, accepted_at = now()", [A.session])
    await age(db, "10 min")
    async with acting_as(A) as client:
        assert (await client.get(f"/api/runs/{run.id}")).json()["status"] == "running"
    assert world.untouched() and not runs._tasks  # pyright: ignore[reportPrivateUsage]
    assert await unfinished() == (200, [run.id])  # only this does
    assert (await finished(db, run.id)).status == "done"


async def test_there_is_no_empty_list_while_work_for_a_former_member_ends(
    db: Conn, db_url: str, world: World
) -> None:
    """Or cloud/ could stop the process in the middle of what is being paid for."""
    world.hang_on = {"beta"}
    run = await start(db, request(), db_url=db_url)
    await until(world.hanging.is_set)
    assert await unfinished() == (200, [run.id])
    await db.execute("update members set disabled_at = now() where id = %s", [A_ID])
    await db.commit()
    assert await unfinished() == (503, WAITING)
    await workflow.stop_background_runs()
    assert await unfinished() == (200, [])


async def test_a_member_who_was_removed_cannot_start_or_retry(db: Conn, world: World) -> None:
    status, run = await begin()
    assert status == 202
    await finished(db, run["id"])
    await db.execute("update members set disabled_at = now() where id = %s", [A_ID])
    await db.commit()
    before = await written(db), did(world)
    no = (403, {"detail": "You are not a member"})
    assert await check() == no and await begin(PRIOR) == no
    assert await begin(NEW, str(uuid4())) == no
    assert (await written(db), did(world)) == before
