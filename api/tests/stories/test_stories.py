from datetime import UTC, datetime

import pytest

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
