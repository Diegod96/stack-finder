"""Videos about a product, from the official YouTube Data API. No scores.

YouTube's terms: saved results must be refreshed or deleted within 30 days.
"""

import asyncio
import html
import logging
import os
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import httpx
from psycopg.types.json import Jsonb

from ..categories import noun
from ..db import Conn
from ..shapes import Product, Story
from .referrals import has_referral_link

SEARCH_URL = "https://www.googleapis.com/youtube/v3/search"
# A day under YouTube's limit, so a daily cleanup still deletes in time.
YOUTUBE_TTL = timedelta(days=29)

log = logging.getLogger(__name__)


def _hide_key(record: logging.LogRecord) -> bool:
    """httpx logs every link it asks for, and ours has the key in it."""
    if isinstance(record.args, tuple):
        record.args = tuple(
            arg.copy_set_param("key", "hidden")
            if isinstance(arg, httpx.URL) and "key" in arg.params
            else arg
            for arg in record.args
        )
    return True


logging.getLogger("httpx").addFilter(_hide_key)


async def fetch_youtube(
    conn: Conn,
    products: list[Product],
    *,
    now: datetime | None = None,
    client: httpx.AsyncClient | None = None,
    limit_per_product: int = 3,
) -> tuple[list[Story], set[str]]:
    """Saved videos, and new ones where none are saved. And the products whose search failed:
    without a key nothing is searched, so nothing fails."""
    now = now or datetime.now(UTC)
    wanted = {p.id: p for p in products}
    await conn.execute(
        "delete from stories_cache where source = 'youtube' and expires_at <= %s", [now]
    )
    rows = await (
        await conn.execute(
            "select product_id, stories from stories_cache "
            "where source = 'youtube' and product_id = any(%s)",
            [list(wanted)],
        )
    ).fetchall()
    await conn.commit()
    found = {id: [Story.model_validate(s) for s in stories] for id, stories in rows}

    failed: set[str] = set()
    missing = [p for id, p in wanted.items() if id not in found]
    key = os.environ.get("YOUTUBE_API_KEY")
    if key and missing:
        if client:
            results = await _search_all(client, key, missing, limit_per_product)
        else:
            async with httpx.AsyncClient(timeout=10, trust_env=False) as own:
                results = await _search_all(own, key, missing, limit_per_product)
        for product, stories in zip(missing, results, strict=True):
            if stories is None:
                failed.add(product.id)
                continue
            found[product.id] = stories
            await conn.execute(
                "insert into stories_cache (product_id, source, stories, fetched_at, expires_at) "
                "values (%s, 'youtube', %s, %s, %s) on conflict (product_id, source) do update "
                "set stories = excluded.stories, fetched_at = excluded.fetched_at, "
                "expires_at = excluded.expires_at",
                [
                    product.id,
                    Jsonb([s.model_dump(mode="json") for s in stories]),
                    now,
                    now + YOUTUBE_TTL,
                ],
            )
            await conn.commit()
    return [s for id in wanted for s in found.get(id, [])[:limit_per_product]], failed


async def cleanup_expired(conn: Conn, *, now: datetime | None = None) -> int:
    """Delete every expired row, from any source. Returns how many."""
    deleted = await conn.execute(
        "delete from stories_cache where expires_at <= %s", [now or datetime.now(UTC)]
    )
    await conn.commit()
    return deleted.rowcount


async def _search_all(
    client: httpx.AsyncClient, key: str, products: list[Product], limit: int
) -> list[list[Story] | None]:
    return await asyncio.gather(*(_search(client, key, p, limit) for p in products))


async def _search(
    client: httpx.AsyncClient, key: str, product: Product, limit: int
) -> list[Story] | None:
    """None when the search failed, so the failure is never saved."""
    try:
        response = await client.get(
            SEARCH_URL,
            params={
                "part": "snippet",
                "type": "video",
                "maxResults": limit,
                # The category keeps "Render" and "Neon" from finding unrelated videos.
                "q": f"{product.name} {noun(product.category)} review",
                "key": key,
            },
            follow_redirects=False,  # The key goes to Google only.
        )
        response.raise_for_status()
        items = response.json()["items"]
        if not isinstance(items, list):
            raise TypeError("items is not a list")
        return [_story(product.id, item) for item in cast(list[dict[str, Any]], items)]
    except httpx.HTTPStatusError as error:
        # Never log the error itself: its text has the link, and the link has the key.
        reason = f"HTTP {error.response.status_code}"
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
        reason = type(error).__name__
    log.warning("no YouTube videos for %s: %s", product.id, reason)
    return None


def _story(product_id: str, item: dict[str, Any]) -> Story:
    snippet, video_id = item["snippet"], item["id"]["videoId"]
    if not (isinstance(video_id, str) and video_id.strip()):
        raise ValueError("no video id")
    if not isinstance(snippet["description"], str):
        raise TypeError("description is not text")
    title = html.unescape(snippet["title"])
    description = html.unescape(snippet["description"])
    url = f"https://www.youtube.com/watch?v={video_id}"
    return Story(
        product_id=product_id,
        source="youtube",
        title=title,
        url=url,
        published_at=datetime.fromisoformat(snippet["publishedAt"]),
        has_referral=has_referral_link(url, f"{title} {description}"),
    )
