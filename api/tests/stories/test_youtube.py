"""A stand-in for YouTube's API. Nothing goes online."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from stack_finder.db import Conn
from stack_finder.shapes import Product
from stack_finder.stories import cleanup_expired_stories
from stack_finder.stories.youtube import YOUTUBE_TTL, fetch_youtube

NOW = datetime(2026, 12, 2, tzinfo=UTC)
KEY = "secret-key"


def product(id: str) -> Product:
    return Product(
        id=id,
        name=id.title(),
        vendor="Acme",
        category="database",
        url="https://acme.example.com",
        sources=[],
        plans=[],
    )


def video(id: str, title: str = "A video", description: str = "") -> dict[str, Any]:
    return {
        "id": {"kind": "youtube#video", "videoId": id},
        "snippet": {
            "publishedAt": "2026-11-01T10:30:00Z",
            "title": title,
            "description": description,
        },
    }


class YouTube:
    """Answers each search with `reply`, and remembers what it was asked."""

    def __init__(self) -> None:
        self.asked: list[httpx.Request] = []
        self.reply: Callable[[httpx.Request], httpx.Response] = lambda _: videos(video("new"))
        self.client = httpx.AsyncClient(
            transport=httpx.MockTransport(self._answer), follow_redirects=True
        )

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request)
        return self.reply(request)


def videos(*items: dict[str, Any]) -> httpx.Response:
    return httpx.Response(200, json={"items": list(items)})


@pytest.fixture
def youtube(monkeypatch: pytest.MonkeyPatch) -> YouTube:
    monkeypatch.setenv("YOUTUBE_API_KEY", KEY)
    return YouTube()


async def saved(conn: Conn) -> set[tuple[str, str]]:
    rows = await (await conn.execute("select product_id, source from stories_cache")).fetchall()
    return {(row[0], row[1]) for row in rows}


async def save(conn: Conn, id: str, source: str, expires_at: datetime) -> None:
    await conn.execute(
        "insert into stories_cache values (%s, %s, '[]', %s, %s)",
        [id, source, expires_at - timedelta(days=1), expires_at],
    )


async def test_a_video_becomes_a_story(db: Conn, youtube: YouTube) -> None:
    youtube.reply = lambda _: videos(
        video("a", "Tom &amp; Jerry&#39;s database"),
        video("b", description="This video is sponsored by Acme."),
        video("c", description="Try it: https://acme.example.com/?plan=1&amp;ref=tom"),
    )
    stories, _ = await fetch_youtube(db, [product("acme")], now=NOW, client=youtube.client)

    assert [s.url for s in stories] == [f"https://www.youtube.com/watch?v={id}" for id in "abc"]
    assert stories[0].title == "Tom & Jerry's database"
    assert [s.has_referral for s in stories] == [False, True, True]
    for story in stories:
        assert (story.product_id, story.source) == ("acme", "youtube")
        assert story.published_at == datetime(2026, 11, 1, 10, 30, tzinfo=UTC)
        assert story.published_at.utcoffset() == timedelta(0)


@pytest.mark.parametrize("key", [None, ""])
async def test_no_key_means_no_search(
    db: Conn, youtube: YouTube, monkeypatch: pytest.MonkeyPatch, key: str | None
) -> None:
    await fetch_youtube(db, [product("saved")], now=NOW, client=youtube.client)
    await save(db, "old", "youtube", NOW)
    youtube.asked.clear()
    if key is None:
        monkeypatch.delenv("YOUTUBE_API_KEY")
    else:
        monkeypatch.setenv("YOUTUBE_API_KEY", key)

    other = [product("other")]
    assert await fetch_youtube(db, other, now=NOW, client=youtube.client) == ([], set())
    products = [product("saved"), product("old")]
    stories, failed = await fetch_youtube(db, products, now=NOW, client=youtube.client)
    assert [s.product_id for s in stories] == ["saved"] and not failed
    assert youtube.asked == []
    assert await saved(db) == {("saved", "youtube")}


async def test_saved_videos_are_used_until_they_expire(db: Conn, youtube: YouTube) -> None:
    assert YOUTUBE_TTL <= timedelta(days=30)
    products = [product("acme")]
    first = await fetch_youtube(db, products, now=NOW, client=youtube.client)
    youtube.reply = lambda _: videos(video("newer"))

    last_moment = NOW + YOUTUBE_TTL - timedelta(seconds=1)
    assert await fetch_youtube(db, products, now=last_moment, client=youtube.client) == first
    assert len(youtube.asked) == 1

    expired = NOW + YOUTUBE_TTL
    second, _ = await fetch_youtube(db, products, now=expired, client=youtube.client)
    assert [s.url for s in second] == ["https://www.youtube.com/watch?v=newer"]
    row = await (await db.execute("select fetched_at, expires_at from stories_cache")).fetchone()
    assert row == (expired, expired + YOUTUBE_TTL)


async def test_no_videos_found_is_saved_too(db: Conn, youtube: YouTube) -> None:
    youtube.reply = lambda _: videos()
    for _ in range(2):
        found = await fetch_youtube(db, [product("acme")], now=NOW, client=youtube.client)
        assert found == ([], set())
    assert len(youtube.asked) == 1


def timed_out(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("too slow", request=request)


@pytest.mark.parametrize(
    "failure",
    [
        lambda _: httpx.Response(403, json={"error": {"message": "quotaExceeded"}}),
        lambda _: httpx.Response(500),
        lambda _: httpx.Response(200, text="not json"),
        lambda _: httpx.Response(200, json={"items": [{"id": {}}]}),
        lambda _: httpx.Response(200, json=[]),
        lambda _: httpx.Response(200, json={"items": {}}),
        lambda _: httpx.Response(200, json={"items": [video("") | {"id": {"videoId": None}}]}),
        lambda _: videos(video(" ")),
        lambda _: videos(video("a") | {"snippet": video("a")["snippet"] | {"description": {}}}),
        timed_out,
    ],
    ids=[
        "quota",
        "server error",
        "not json",
        "odd item",
        "odd shape",
        "no list",
        "no id",
        "blank id",
        "odd description",
        "timeout",
    ],
)
async def test_a_failed_search_gives_nothing_and_is_not_saved(
    db: Conn,
    db_url: str,
    youtube: YouTube,
    caplog: pytest.LogCaptureFixture,
    failure: Callable[[httpx.Request], httpx.Response],
) -> None:
    caplog.set_level(logging.DEBUG)
    products = [product("acme"), product("fine")]
    await fetch_youtube(db, products[:1], now=NOW, client=youtube.client)

    def reply(request: httpx.Request) -> httpx.Response:
        return failure(request) if "Acme" in request.url.params["q"] else videos(video("ok"))

    youtube.reply = reply
    later = NOW + timedelta(days=31)
    stories, failed = await fetch_youtube(db, products, now=later, client=youtube.client)
    assert failed == {"acme"}
    assert [s.product_id for s in stories] == ["fine"]
    assert "no YouTube videos for acme" in caplog.text
    assert "key=hidden" in caplog.text  # httpx logs the link of every answer
    assert KEY not in caplog.text
    async with await Conn.connect(db_url) as other:  # The old videos are gone for everyone.
        assert await saved(other) == {("fine", "youtube")}


async def test_the_key_goes_only_to_google(db: Conn, youtube: YouTube) -> None:
    youtube.reply = lambda _: httpx.Response(
        302, headers={"location": f"https://elsewhere.example.com/?key={KEY}"}
    )
    found = await fetch_youtube(db, [product("acme")], now=NOW, client=youtube.client)
    assert found == ([], {"acme"})
    [request] = youtube.asked
    assert str(request.url).startswith("https://www.googleapis.com/youtube/v3/search?")
    params = dict(request.url.params)
    assert params.pop("q") == "Acme database review"
    assert params == {"part": "snippet", "type": "video", "maxResults": "3", "key": KEY}


async def test_cleanup_deletes_only_expired_rows(db: Conn, db_url: str) -> None:
    await save(db, "a", "youtube", NOW - timedelta(days=1))
    await save(db, "b", "hacker_news", NOW)
    await save(db, "c", "youtube", NOW + timedelta(seconds=1))
    assert await cleanup_expired_stories(db, now=NOW) == 2
    async with await Conn.connect(db_url) as other:
        assert await saved(other) == {("c", "youtube")}
    assert await cleanup_expired_stories(db, now=NOW) == 0
