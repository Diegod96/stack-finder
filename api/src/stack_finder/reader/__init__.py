"""Reads vendor pages and checks quotes. Owner: worker A. Other folders import only from here."""

from .pages import read_pages
from .quotes import check_quote

__all__ = ["check_quote", "read_pages"]
