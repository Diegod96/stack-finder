"""The price list and its daily job. Owner: worker B. Other folders import only from here."""

from ..db import Conn
from ..shapes import Category, Product


async def list_products(conn: Conn, category: Category | None = None) -> list[Product]:
    """The hand-kept tools with their published plans and facts."""
    raise NotImplementedError


async def refresh(conn: Conn, product_ids: list[str] | None = None) -> None:
    """Read prices again now. None means every tool. Used by the daily job and before a pick."""
    raise NotImplementedError
