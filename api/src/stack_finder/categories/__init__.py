"""One file for each kind of tool: its needs, how to find them, and its words.

To work on one kind, edit its file here, its list in prices/lists/ and its words in
web/src/categories/. The amounts, the features' names and the price shapes are in shapes.py.
"""

from ..shapes import Category, Feature, Metric
from . import ai_models, email, logins, payments
from .base import About, Clue, Level, Packages, Sign, Wanted
from .infrastructure import (
    DEFAULTS,
    FEATURES,
    GENERIC,
    HINTS,
    KEYWORDS,
    OFFERS,
    PACKAGE_FACTS,
    SUPPORTS,
    USED_FILES,
    USED_PACKAGES,
)

__all__ = [
    "ABOUT",
    "DEFAULTS",
    "FEATURES",
    "GENERIC",
    "HINTS",
    "KEYWORDS",
    "LABELS",
    "OFFERS",
    "PACKAGE_FACTS",
    "SLIDERS",
    "SUPPORTS",
    "USED_FILES",
    "USED_PACKAGES",
    "WANTED",
    "Clue",
    "Level",
    "Packages",
    "Sign",
    "noun",
]

# Databases, app hosting and servers are not here: they share the tables in infrastructure.py.
ABOUT: dict[Category, About] = {
    "logins": logins.ABOUT,
    "payments": payments.ABOUT,
    "email": email.ABOUT,
    "ai_models": ai_models.ABOUT,
}
# The amounts with a slider on the page, the same as in web/src/categories/.
_INFRASTRUCTURE: tuple[Metric, ...] = ("memory_gb", "storage_gb", "transfer_gb")
SLIDERS: dict[Category, tuple[Metric, ...]] = {
    "database": _INFRASTRUCTURE,
    "app_hosting": _INFRASTRUCTURE,
    "server": _INFRASTRUCTURE,
    "logins": ("monthly_users", "teams"),
    "payments": ("payments", "payment_usd"),
    "email": ("emails", "emails_per_day"),
    "ai_models": ("input_mtok", "output_mtok", "prompt_ktok"),
}
WANTED: dict[Feature, Wanted] = {
    feature: wanted for about in ABOUT.values() for feature, wanted in about.wanted.items()
}
LABELS: dict[Feature, str] = {
    **{name: label for name, (label, _) in FEATURES.items()},
    **{name: wanted.label for name, wanted in WANTED.items()},
}


def noun(category: Category) -> str:
    return ABOUT[category].noun if category in ABOUT else category.replace("_", " ")
