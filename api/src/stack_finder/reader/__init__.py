"""Reads vendor pages and checks quotes. Owner: worker A. Other folders import only from here."""

from .pages import read_pages
from .quotes import check_quote
from .text import is_json, plain, tokens

__all__ = ["check_quote", "is_json", "plain", "read_pages", "tokens"]
