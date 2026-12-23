"""Community stories (Hacker News, YouTube). Never affects the ranking.

Other folders import only from here.
"""

from datetime import datetime

from ..db import Conn
from ..shapes import Product, Story
from .referrals import has_referral_link

__all__ = ["cleanup_expired_stories", "fetch_stories", "has_referral_link"]


async def fetch_stories(
    conn: Conn, products: list[Product], *, now: datetime | None = None
) -> list[Story]:
    """Return recent community stories for these products. Never raises on source failures."""
    raise NotImplementedError


async def cleanup_expired_stories(conn: Conn, *, now: datetime | None = None) -> int:
    """Delete expired rows from `stories_cache`. Returns the number of deleted rows."""
    raise NotImplementedError
