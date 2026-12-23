"""Reads vendor pages and checks quotes. Owner: worker A. Other folders import only from here."""

from ..db import Conn
from ..shapes import Page, PageRequest, QuoteCheck


async def read_pages(
    conn: Conn, requests: list[PageRequest], *, max_age_hours: float = 24
) -> list[Page]:
    """One Page for each request, in order. Never raises for a page that fails.

    Pages are fetched one at a time, at most 5 at once. `max_age_hours=0` skips the cache.
    """
    raise NotImplementedError


def check_quote(quote: str, page: Page, plan_name: str | None) -> QuoteCheck:
    """Is this quote on the page, and under this plan? `plan_name=None` checks only the page."""
    raise NotImplementedError
