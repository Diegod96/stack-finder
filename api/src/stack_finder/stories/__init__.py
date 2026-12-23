"""Community stories (Hacker News, YouTube). Never affects the ranking.

Other folders import only from here.
"""

import logging
from datetime import datetime

from ..db import Conn
from ..shapes import Product, Story
from .hn import fetch_hn
from .referrals import has_referral_link
from .youtube import cleanup_expired, fetch_youtube

__all__ = ["cleanup_expired_stories", "fetch_stories", "has_referral_link"]

log = logging.getLogger(__name__)


async def fetch_stories(
    conn: Conn, products: list[Product], *, now: datetime | None = None
) -> list[Story]:
    """Return recent community stories for these products. Never raises on source failures."""
    if not products:
        return []
    found: list[Story] = []
    for name, fetcher in (("hacker_news", fetch_hn), ("youtube", fetch_youtube)):
        try:
            found.extend(await fetcher(conn, products, now=now))
        except Exception as error:
            log.warning("could not fetch %s stories: %s", name, error)
    return found


async def cleanup_expired_stories(conn: Conn, *, now: datetime | None = None) -> int:
    """Delete expired rows from `stories_cache`. Returns the number of deleted rows."""
    return await cleanup_expired(conn, now=now)
