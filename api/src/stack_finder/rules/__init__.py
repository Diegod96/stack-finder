"""Picks the winner. Owner: worker C. No AI, no network, no database, no clock."""

from datetime import datetime

from ..shapes import Decision, DecisionInputs, Product, Size


def decide(
    products: list[Product], inputs: DecisionInputs, sizes: list[Size], now: datetime
) -> Decision:
    """The same arguments always give the same Decision.

    `sizes` are the steps for the growth view. The one with the same name as `inputs.size`
    is swapped for `inputs.size`, so edits count.
    """
    raise NotImplementedError
