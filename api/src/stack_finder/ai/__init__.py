"""The only folder that calls Claude. Other folders import only from here.

All but `spent` commit `conn`, so a call that was paid for is never forgotten.
"""

from .claude import AIError
from .explain import explain
from .facts import ABOUT_THE_PAGES, find_facts, fit_to_read
from .spending import (
    MayBePaid,
    TakenOver,
    close_price_calls,
    end_run_calls,
    may_be_paid,
    set_limit,
    spent,
    unsure_usd,
)

__all__ = [
    "ABOUT_THE_PAGES",
    "AIError",
    "MayBePaid",
    "TakenOver",
    "close_price_calls",
    "end_run_calls",
    "explain",
    "find_facts",
    "fit_to_read",
    "may_be_paid",
    "set_limit",
    "spent",
    "unsure_usd",
]
