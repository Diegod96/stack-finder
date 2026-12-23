"""The only folder that calls Claude. Owner: worker A. Other folders import only from here."""

from decimal import Decimal

from ..db import Conn
from ..shapes import AnyFact, Decision, Explanation, FactAsk, Page, Product, Project


async def set_limit(conn: Conn, scope: str, limit_usd: Decimal) -> None:
    """Set the most this scope may spend. Call before any AI call in it."""
    raise NotImplementedError


async def spent(conn: Conn, scope: str) -> Decimal:
    """Actual cost where known, plus the full estimate for every other call."""
    raise NotImplementedError


async def find_facts(
    conn: Conn, scope: str, product: Product, pages: list[Page], asks: list[FactAsk]
) -> dict[str, AnyFact]:
    """Answer every ask, by ask id. Each quote has passed `check_quote`.

    Not stated is `unknown`. If every page failed, the answers are `failed`.
    Raises SpendLimitReached instead of going past the limit.
    """
    raise NotImplementedError


async def explain(
    conn: Conn, scope: str, project: Project, products: list[Product], decision: Decision
) -> Explanation:
    """Put a decision that is already made into words."""
    raise NotImplementedError
