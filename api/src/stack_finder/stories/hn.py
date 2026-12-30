"""Hacker News stories, from its public search. No key needed."""

import asyncio
import html
import logging
import re
from contextlib import AsyncExitStack
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlparse

import httpx
from psycopg.types.json import Jsonb

from ..categories import ABOUT, GENERIC
from ..db import Conn
from ..shapes import Product, Story
from .referrals import has_referral_link

log = logging.getLogger(__name__)

SEARCH_URL = "https://hn.algolia.com/api/v1/search"
KEEP_FOR = timedelta(hours=24)
OLDEST = timedelta(days=5 * 365)  # prices and limits have changed since, and links are dead
WAITS_S = (10, 5)  # for each try. A good answer can take 7 seconds
AT_ONCE = 5

_GENERIC = GENERIC | {k: v for about in ABOUT.values() for k, v in about.generic.items()}


async def fetch_hn(
    conn: Conn,
    products: list[Product],
    *,
    now: datetime | None = None,
    client: httpx.AsyncClient | None = None,
    limit_per_product: int = 3,
) -> tuple[list[Story], set[str]]:
    """Stories for each product, in the order of `products`, and the products whose search
    failed."""
    now = now or datetime.now(UTC)
    async with conn.transaction():
        rows = await conn.execute(
            "select product_id, stories from stories_cache "
            "where source = 'hacker_news' and product_id = any(%s) and expires_at > %s",
            [[p.id for p in products], now],
        )
        found = {id: [Story.model_validate(s) for s in saved] async for id, saved in rows}

    missing = [p for p in products if p.id not in found]
    if missing:
        fresh = await _search_all(missing, client, now)
        async with conn.transaction():
            for id, stories in sorted(fresh.items()):  # one order, so two runs never deadlock
                await conn.execute(
                    "insert into stories_cache "
                    "(product_id, source, stories, fetched_at, expires_at) "
                    "values (%s, 'hacker_news', %s, %s, %s) "
                    "on conflict (product_id, source) do update set stories = excluded.stories, "
                    "fetched_at = excluded.fetched_at, expires_at = excluded.expires_at",
                    [id, Jsonb([s.model_dump(mode="json") for s in stories]), now, now + KEEP_FOR],
                )
        found |= fresh
    stories = [s for p in products for s in found.get(p.id, [])[:limit_per_product]]
    return stories, {p.id for p in products if p.id not in found}


async def _search_all(
    products: list[Product], client: httpx.AsyncClient | None, now: datetime
) -> dict[str, list[Story]]:
    """Every relevant story by product id. A product whose search failed is left out."""
    slots = asyncio.Semaphore(AT_ONCE)
    async with AsyncExitStack() as stack:
        http = client or await stack.enter_async_context(httpx.AsyncClient(timeout=None))

        async def one(product: Product) -> list[Story] | None:
            async with slots:
                for wait in WAITS_S:
                    try:
                        async with asyncio.timeout(wait):
                            return await _search(http, product, now)
                    except (httpx.HTTPError, TimeoutError, ValueError) as error:
                        why = type(error).__name__
                        log.warning("Hacker News search failed for %s: %s", product.id, why)
                        if not isinstance(error, (httpx.TransportError, TimeoutError)):
                            break  # it did answer, so asking again is no use
            return None

        results = await asyncio.gather(*map(one, products))
    return {p.id: r for p, r in zip(products, results, strict=True) if r is not None}


async def _search(http: httpx.AsyncClient, product: Product, now: datetime) -> list[Story]:
    """Raises ValueError when the answer is not a list of stories."""
    generic = _GENERIC.get(product.name.lower())
    response = await http.get(
        SEARCH_URL,
        params={
            "query": generic.query if generic else product.name,
            "tags": "story",
            "restrictSearchableAttributes": "title,url",
            "numericFilters": f"created_at_i>{int((now - OLDEST).timestamp())}",
            "hitsPerPage": 30,
        },
    )
    response.raise_for_status()
    body = response.json()
    hits = body.get("hits") if isinstance(body, dict) else None
    if not isinstance(hits, list):
        raise ValueError("no list of hits")

    stories: list[Story] = []
    seen: set[str] = set()
    unreadable = 0
    for hit in hits:
        try:
            story = _story(hit, product.id)
        except (AttributeError, KeyError, OverflowError, OSError, TypeError, ValueError):
            unreadable += 1
            continue
        same = {story.url, story.title.lower()}  # people post the same link again
        if _is_about(product, story) and not seen & same:
            stories.append(story)
            seen |= same
    if hits and unreadable == len(hits):
        raise ValueError("no hit could be read")
    return stories


def _story(hit: dict[str, Any], product_id: str) -> Story:
    title = hit["title"]
    if b"\0" in title.encode():  # half a character raises ValueError here
        raise ValueError("Postgres cannot store this title")
    url = hit.get("url") or ""
    if not _is_link(url):  # Ask HN and other text posts
        url = f"https://news.ycombinator.com/item?id={int(hit['objectID'])}"
    seconds = hit.get("created_at_i")
    if isinstance(seconds, int) and not isinstance(seconds, bool):
        published = datetime.fromtimestamp(seconds, UTC)
    else:
        published = datetime.fromisoformat(hit["created_at"])
        if published.tzinfo is None:
            published = published.replace(tzinfo=UTC)
    return Story(
        product_id=product_id,
        source="hacker_news",
        title=title,
        url=url,
        published_at=published.astimezone(UTC),
        has_referral=has_referral_link(
            url, f"{title}\n{html.unescape(hit.get('story_text') or '')}"
        ),
    )


def _is_link(url: str) -> bool:
    try:
        url.encode()
        parsed = urlparse(url)
        _ = parsed.port  # raises when it is not a real port
        return (
            parsed.scheme in ("http", "https")
            and bool(parsed.hostname)
            and not re.search(r"[\x00-\x20]|%(?![0-9A-Fa-f]{2})", url)
        )
    except ValueError:  # such as "https://[broken"
        return False


def _is_about(product: Product, story: Story) -> bool:
    """The title or link names the product. An everyday word needs its site or context."""
    if _is_about_a_rival(product.name, story.title):
        return False
    first, *rest = product.name.split()
    if generic := _GENERIC.get(first.lower()):
        host = urlparse(story.url).hostname or ""
        on_site = any(
            host == site or host.endswith(f".{site}") or _has_word(site, story.title.lower())
            for site in generic.sites
        )
        # Case matters: "Render", not "how to render". "Render Postgres" has its own context.
        named = _has_word(first, story.title) and (rest or generic.context.search(story.title))
        if not (on_site or named):
            return False
        if not rest:
            return True
    text = f"{story.title} {story.url}".lower().replace("postgresql", "postgres")
    words = product.name.lower().replace("postgresql", "postgres").split()
    return all(_has_word(word, text) for word in words if word != "for")


def _is_about_a_rival(name: str, title: str) -> bool:
    """ "An open-source Auth0/Clerk alternative", "alternative to Mailgun", "Resend-style email".
    Not "Supabase, a Firebase alternative", which is about Supabase itself."""
    name = rf"(?<!\w){re.escape(name)}(?!\w)"
    other = r"(?:alternative|replacement)s?\b"
    return bool(
        re.search(
            rf"{name}(?:[ /]+(?!an?\b)\w[\w.-]*){{0,3}}[ /]+{other}"
            rf"|{other} (?:to|for) (?:[\w.-]+(?: ?/ ?|, | or | and ))*{name}"
            rf"|\blike (?:[\w.-]+ ?/ ?)*{name}"
            rf"|{name}-(?:style|like|compatible)\b",
            title,
            re.I,
        )
    )


def _has_word(word: str, text: str) -> bool:
    return bool(re.search(rf"(?<![A-Za-z0-9]){re.escape(word)}(?![A-Za-z0-9])", text))
