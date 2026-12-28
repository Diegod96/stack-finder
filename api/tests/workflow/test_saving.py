"""A finished run was paid for, so whatever happens to the stories, its report is saved."""

import httpx
import pytest

from stack_finder import stories
from stack_finder.db import Conn
from stack_finder.shapes import Product, Story
from stack_finder.stories import hn, youtube

from ..conftest import start
from .conftest import World, finished, request, two_days_ago

REAL = stories.fetch_stories
ALL = ["alpha", "beta", "gamma"]


def _refuse(source: str, how: str) -> str:
    return f"""
    create function refuse() returns trigger language plpgsql as $$ begin {how} return new; end $$;
    create trigger refuse before insert on stories_cache for each row
    when (new.source = '{source}') execute function refuse();
    """


ERROR = "raise exception 'refused';"
HANG_UP = "perform pg_terminate_backend(pg_backend_pid()); perform pg_sleep(5);"


@pytest.mark.parametrize(
    ("broken", "kept"),
    [
        ("select 1", {"hacker_news", "youtube"}),
        ("drop table stories_cache", set[str]()),
        (_refuse("hacker_news", ERROR), {"youtube"}),
        (_refuse("youtube", ERROR), {"hacker_news"}),
        (_refuse("hacker_news", HANG_UP), set[str]()),
        (_refuse("youtube", HANG_UP), {"hacker_news"}),
    ],
    ids=["nothing", "query", "hn insert", "youtube insert", "hn hangs up", "youtube hangs up"],
)
async def test_a_database_error_in_the_stories_keeps_the_report(
    db: Conn,
    db_url: str,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    broken: str,
    kept: set[str],
) -> None:
    def story(product: Product, source: str) -> Story:
        return Story.model_validate(
            {
                "product_id": product.id,
                "source": source,
                "title": product.name,
                "url": "https://example.com/story",
                "published_at": two_days_ago(),
                "has_referral": False,
            }
        )

    async def search_hn(products: list[Product], *_: object) -> dict[str, list[Story]]:
        return {p.id: [story(p, "hacker_news")] for p in products}

    async def search_youtube(
        client: httpx.AsyncClient, key: str, products: list[Product], limit: int
    ) -> list[list[Story]]:
        return [[story(p, "youtube")] for p in products]

    monkeypatch.setenv("YOUTUBE_API_KEY", "fake")
    monkeypatch.setattr(stories, "fetch_stories", REAL)
    monkeypatch.setattr(hn, "_search_all", search_hn)
    monkeypatch.setattr(youtube, "_search_all", search_youtube)
    await db.execute(broken.encode())
    await db.commit()

    done = await finished(db, (await start(db, request(), db_url=db_url)).id)
    assert (done.status, done.error) == ("done", None)
    assert done.report and done.report.decision.pick == "beta/small"
    assert {s.source for s in done.report.stories} == kept
    assert done.report.stories_failed == ([] if len(kept) == 2 else ALL)
