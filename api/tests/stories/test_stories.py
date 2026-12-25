from datetime import UTC, datetime, timedelta

import pytest
from psycopg.types.json import Jsonb

from stack_finder import stories
from stack_finder.db import Conn
from stack_finder.sample import sample_report
from stack_finder.shapes import Product, Story


def _story(product_id: str, source: str) -> Story:
    return Story(
        product_id=product_id,
        source=source,  # type: ignore[arg-type]
        title=f"Story about {product_id}",
        url="https://example.com/post",
        published_at=datetime(2026, 12, 20, tzinfo=UTC),
        has_referral=False,
    )


async def test_fetch_stories_combines_sources_and_isolates_failures(
    db: Conn, monkeypatch: pytest.MonkeyPatch
) -> None:
    products = sample_report().products[:2]
    pid, other = (p.id for p in products)

    async def ok_hn(
        conn: Conn, prods: list[Product], *, now: datetime | None = None
    ) -> tuple[list[Story], set[str]]:
        return [_story(pid, "hacker_news")], set()

    async def ok_yt(
        conn: Conn, prods: list[Product], *, now: datetime | None = None
    ) -> tuple[list[Story], set[str]]:
        return [_story(pid, "youtube")], {other}

    async def broken_hn(
        conn: Conn, prods: list[Product], *, now: datetime | None = None
    ) -> tuple[list[Story], set[str]]:
        raise RuntimeError("boom")

    monkeypatch.setattr(stories, "fetch_hn", ok_hn)
    monkeypatch.setattr(stories, "fetch_youtube", ok_yt)
    combined = await stories.fetch_stories(db, products)
    assert [s.source for s in combined.stories] == ["hacker_news", "youtube"]
    assert combined.failed == [other]

    monkeypatch.setattr(stories, "fetch_hn", broken_hn)
    partial = await stories.fetch_stories(db, products)
    assert [s.source for s in partial.stories] == ["youtube"]
    assert partial.failed == [pid, other]


async def test_cleanup_expired_stories_deletes_only_expired(db: Conn) -> None:
    now = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
    s = _story("neon", "youtube")
    for pid, expires in (
        ("old-tool", now - timedelta(minutes=1)),
        ("fresh-tool", now + timedelta(days=10)),
    ):
        await db.execute(
            "insert into stories_cache (product_id, source, stories, fetched_at, expires_at) "
            "values (%s, 'youtube', %s, %s, %s)",
            [pid, Jsonb([s.model_dump(mode="json")]), now - timedelta(days=30), expires],
        )
    await db.commit()
    assert await stories.cleanup_expired_stories(db, now=now) == 1
    rows = await (await db.execute("select product_id from stories_cache")).fetchall()
    assert rows == [("fresh-tool",)]
