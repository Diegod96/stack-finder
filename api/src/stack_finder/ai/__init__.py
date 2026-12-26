"""The only folder that calls Claude. Other folders import only from here.

All but `spent` commit `conn`, so a call that was paid for is never forgotten.
"""

from .claude import AIError
from .explain import explain
from .facts import ABOUT_THE_PAGES, find_facts, fit_to_read
from .spending import set_limit, spent

__all__ = [
    "ABOUT_THE_PAGES",
    "AIError",
    "explain",
    "find_facts",
    "fit_to_read",
    "set_limit",
    "spent",
]
