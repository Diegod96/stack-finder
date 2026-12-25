"""What an explanation may say about a need that is open, and about one that is settled."""

from decimal import Decimal
from typing import Any

import pytest
from conftest import Claude, message

from stack_finder.ai import explain, set_limit
from stack_finder.ai.claude import CHEAP, STRONG
from stack_finder.categories import LABELS
from stack_finder.db import Conn
from stack_finder.sample import sample_report
from stack_finder.shapes import Category, Feature, FeatureTest, Need

OPEN = "Nobody has said yet whether the project needs passkeys, a second sign-in step, or company "
OPEN += "sign-in"
LOGINS: dict[Feature, Any] = {
    "social_login": "nice",
    "passkeys": "unknown",
    "mfa": "unknown",
    "organizations": "not_needed",
    "enterprise_sso": "unknown",
}
HOSTING: dict[Feature, Any] = {
    "background_workers": "not_needed",
    "websockets": "nice",
    "docker": "must",
    "always_on": "unknown",
}
EMAIL: dict[Feature, Any] = {
    "smtp": "must",
    "email_webhooks": "unknown",
    "inbound_email": "not_needed",
    "marketing_email": "unknown",
}


@pytest.fixture
async def conn(db: Conn) -> Conn:
    await set_limit(db, "run", Decimal(5))
    return db


async def _models(
    conn: Conn, ai: Claude, category: Category, levels: dict[Feature, Any], words: str, field: str
) -> list[str]:
    report = sample_report()
    decision = report.decision
    name = next(p.name for p in report.products for x in p.plans if x.id == decision.pick)
    needs = [
        Need(
            id=feature,
            label=LABELS[feature],
            categories=[category],
            test=FeatureTest(feature=feature),
            level=level,
            source="guess",
            why="Why.",
        )
        for feature, level in levels.items()
    ]
    decision.inputs = decision.inputs.model_copy(update={"category": category, "needs": needs})
    good = {"why": f"{name} costs least.", "setup_tip": "Start.", "setup_tip_url": None}
    ai.asked.clear()
    ai.replies = [message(good | {field: f"{good[field]} {words}"}), message(good)]
    await explain(conn, "run", report.project, report.products, decision)
    return ai.models


@pytest.mark.parametrize(
    ("category", "levels", "wrong"),
    [
        (
            "logins",
            LOGINS,
            (
                f"{OPEN}, so those are not yet needed.",  # notion-clone, as it was written
                f"{OPEN}. They aren't needed yet.",
                f"{OPEN}, so it can do without them.",
                "Nobody has said whether it needs fingerprints, so they are not needed for now.",
                "Passkeys aren\u2019t needed yet.",
                "A second sign-in step is not needed for now.",
                "The project can do without two-factor authentication.",
                "The code does not call for company sign-in.",
                "Passkeys are optional here.",
                "SAML is unnecessary.",
                "The app needs no passkeys.",
                "No passkeys, second step or company sign-in is needed.",
                "It needs neither passkeys nor SAML.",
                "The project does not seem to need passkeys.",
                "It has no need for passkeys.",
                "Clerk sells passkeys, which the project does not need.",
                "The other needs are optional for now.",
                "Teams are not needed, but nor are passkeys needed.",
            ),
        ),
        (
            "app_hosting",
            HOSTING,
            ("The app does not need to stay on.", "An always-on server is not required."),
        ),
        (
            "email",
            EMAIL,
            ("Newsletters are not needed yet.", "It does not need to hear when emails bounce."),
        ),
    ],
)
async def test_an_open_need_is_never_called_not_needed(
    conn: Conn, ai: Claude, category: Category, levels: dict[Feature, Any], wrong: tuple[str, ...]
) -> None:
    for words in wrong:
        for field in ("why", "setup_tip"):
            models = await _models(conn, ai, category, levels, words, field)
            assert models == [CHEAP, STRONG], words
    # Once somebody has said no, the same words are true.
    settled = dict.fromkeys(levels, "not_needed")
    for words in wrong:
        assert await _models(conn, ai, category, settled, words, "why") == [CHEAP], words


@pytest.mark.parametrize(
    ("category", "levels", "right"),
    [
        (
            "logins",
            LOGINS,
            (
                f"{OPEN}.",
                f"{OPEN}, so they did not decide the pick.",
                "It is not known if the project needs passkeys.",
                "The project is not known to need passkeys.",
                "The other needs are not yet answered, so they were not counted as requirements.",
                "If you do not need passkeys, this plan is enough.",
                "The project does not need teams.",
                "Nobody has said if it needs passkeys, and it does not need teams.",
                "Google sign-in is offered, which the project does not strictly need.",
                "It offers passkeys, so you do not need another tool.",
                "Passkeys are an optional add-on.",
                "Nothing else is needed to switch on passkeys.",
                "You do not need a card to start.",
            ),
        ),
        (
            "app_hosting",
            HOSTING,
            (
                "The app does not need a background worker.",
                "The app can do without WebSockets.",
                "This plan does not stay on all the time.",
            ),
        ),
        (
            "email",
            EMAIL,
            (
                "The project does not need to receive email.",
                "Marketing email was not confirmed, so it did not decide this pick.",
            ),
        ),
        (
            "ai_models",
            {"tool_use": "unknown", "no_training": "unknown"},
            (
                "This plan does not call for another tool.",
                "No need for this project is marked as a must, so the price decided.",
            ),
        ),
    ],
)
async def test_true_words_about_needs_pass(
    conn: Conn, ai: Claude, category: Category, levels: dict[Feature, Any], right: tuple[str, ...]
) -> None:
    for words in right:
        for field in ("why", "setup_tip"):
            assert await _models(conn, ai, category, levels, words, field) == [CHEAP], words
