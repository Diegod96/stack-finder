"""Reads vendor pages and checks quotes. Other folders import only from here."""

from .pages import read_pages
from .quotes import check_quote, table_quote_tails
from .text import is_json, plain, tokens

__all__ = ["check_quote", "is_json", "plain", "read_pages", "table_quote_tails", "tokens"]
