"""What an explanation may say, and what is said without proof."""

import json
from decimal import Decimal
from typing import Any

import pytest
from conftest import Claude, message

from stack_finder.ai import explain, set_limit
from stack_finder.ai.claude import CHEAP, STRONG
from stack_finder.categories import LABELS
from stack_finder.db import Conn
from stack_finder.rules import PROVEN
from stack_finder.sample import sample_report
from stack_finder.shapes import Category, Feature, FeatureTest, Need, YesNoFact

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
    conn: Conn,
    ai: Claude,
    category: Category,
    levels: dict[Feature, Any],
    words: str,
    field: str,
    other: Feature | None = None,
    summary: str = "",
) -> list[str]:
    """`other` is a must for another kind of tool."""
    asked: dict[Feature, Any] = {**levels, **({other: "must"} if other else {})}
    report = sample_report()
    decision = report.decision
    name = next(p.name for p in report.products for x in p.plans if x.id == decision.pick)
    needs = [
        Need(
            id=feature,
            label=LABELS[feature],
            categories=["server" if feature == other else category],
            test=FeatureTest(feature=feature),
            level="nice" if level == "guess" else level,
            source="guess" if level == "guess" else "person",
            why="Why.",
        )
        for feature, level in asked.items()
    ]
    decision.inputs = decision.inputs.model_copy(update={"category": category, "needs": needs})
    decision.summary = summary
    good = {"why": f"{name} was picked.", "setup_tip": "Start.", "setup_tip_url": None}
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
        (
            "database",
            {"backups": "guess"},
            ("It does not need automatic backups.", "The app can do without backups."),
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
            "database",
            {"backups": "guess"},
            (
                "It makes automatic backups, which the project does not strictly need.",
                "Automatic backups are not a must.",
                "There is no confirmed need for automatic backups.",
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


async def test_a_must_is_the_only_one_only_when_the_project_has_no_other(
    conn: Conn, ai: Claude
) -> None:
    levels: dict[Feature, Any] = {"subscriptions": "must"}
    for words, fine in {
        # The first three are from saved runs.
        "Subscriptions is the only must-have need in this project.": False,
        "It offers subscriptions, the one need this project must have.": False,
        "No need for this project is marked as a must, so the price decided.": False,
        "The one must is subscriptions.": False,
        "Subscriptions is the only must for the payment service.": True,
        "It offers subscriptions, which are a must.": True,
        "There is no need to add a tool, but you must switch it on.": True,
        "You only need to switch it on.": True,
    }.items():
        models = await _models(conn, ai, "payments", levels, words, "why", other="postgres")
        assert models == ([CHEAP] if fine else [CHEAP, STRONG]), words
        assert await _models(conn, ai, "payments", levels, words, "why") == [CHEAP], words


async def test_nothing_is_said_about_the_plan_the_project_has_now(conn: Conn, ai: Claude) -> None:
    for words, fine in {
        # The first two are from saved runs.
        "The project already uses OpenAI, and its current plan there is not known.": False,
        "The project already uses it, so this is a change of plan rather than a new tool.": False,
        "The project is already on the Starter plan.": False,
        "The project already uses it, and this plan costs nothing.": True,
        "New accounts start on another plan, so switch to this plan first.": True,
    }.items():
        models = await _models(conn, ai, "database", {}, words, "why")
        assert models == ([CHEAP] if fine else [CHEAP, STRONG]), words


async def test_the_cheapest_only_of_the_plans_proven_to_fit(conn: Conn, ai: Claude) -> None:
    # As for openship: a plan at $5 was left out only because one need had no proof.
    for summary in ("", f"It costs the least of the plans {PROVEN}."):
        for words, fine in {
            "It is the cheapest option that meets the must-have needs.": False,
            "It costs the least of the plans that fit.": False,
            "It costs the least of the plans proven to fit.": True,
            "It gives at least 1 GB.": True,
        }.items():
            models = await _models(conn, ai, "database", {}, words, "why", summary=summary)
            assert models == ([CHEAP] if fine or not summary else [CHEAP, STRONG]), words


async def test_the_link_shows_the_names_in_the_tip(conn: Conn, ai: Claude) -> None:
    # As for databasement: the plan's page has only the code of the one place that sells it.
    report = sample_report()
    pick = report.decision.pick
    product, plan = next((p, x) for p in report.products for x in p.plans if x.id == pick)
    assert plan.prices[0].price
    first = plan.prices[0].price.evidence[0]
    plans, places = (
        first.model_copy(update={"quote": quote, "url": f"https://a.example.com/{page}"})
        for quote, page in (('"locations":["ewr"]', "plans"), ("ewr is New Jersey", "places"))
    )
    plan.good_to_know = [
        YesNoFact(status="verified", value=True, evidence=[plans, places], note="New Jersey only")
    ]
    for tip, url, kept in (
        ("Choose New Jersey, the only place that sells it.", plans.url, False),
        ("Choose the location ewr, the only one that sells it.", plans.url, True),
        ("Choose New Jersey.", places.url, True),
    ):
        why = f"{product.name} was picked."
        ai.replies = [message({"why": why, "setup_tip": tip, "setup_tip_url": url})]
        said = await explain(conn, "run", report.project, report.products, report.decision)
        assert (said.setup_tip, said.setup_tip_url) == (tip, url if kept else None)


@pytest.mark.parametrize(
    ("note", "tip", "fine"),
    [
        # Those with "saved" are from saved runs.
        ("Paid by card", "Before launch, switch on subscriptions in your account.", 0),  # saved
        ("Paid by card", "Enable subscriptions.", 0),
        ("Paid by card", "You must turn subscriptions on first.", 0),
        ("Backups are an extra you switch on", "Switch on subscriptions.", 0),
        ("Backups are an extra you switch on", "Switch on backups before launch.", 1),
        ("Backups are an extra you switch on", "Backups cost more. Turn them on if you can.", 1),
        (
            "It trains on data until you turn that off",
            "Before use, disable the training toggle.",
            1,
        ),
        ("Up to 3 kinds of account", "Choose which accounts you switch on, up to 3.", 1),  # saved
        ("Allows 15 and keeps up to 6", "The plan allows 15 and keeps 6 for itself.", 0),  # saved
        ("Allows 15 and keeps at least 3", "It allows 15 and keeps three of them.", 0),  # saved
        ("Allows 15 and keeps up to 6", "The plan allows 15 and keeps up to 6 for itself.", 1),
        ("It keeps up to 6, and on this plan it keeps 6", "The plan keeps 6 for itself.", 1),
        ("Up to 3 kinds of account", "Use no more than 3 kinds of account.", 1),  # saved
        ("Up to 3 kinds of account", "Past 3 kinds you pay more.", 1),
        ("Up to 3 kinds of account", "It covers all three needs.", 1),
        ("At most 1,000 emails", "Send 1,000 emails or fewer.", 1),
        ("At most 1,000 emails", "You get 1,000 emails.", 0),
    ],
)
async def test_a_tip_says_no_more_than_its_facts(
    conn: Conn, ai: Claude, note: str, tip: str, fine: int
) -> None:
    report = sample_report()
    pick = report.decision.pick
    product, plan = next((p, x) for p in report.products for x in p.plans if x.id == pick)
    assert plan.prices[0].price
    proof = plan.prices[0].price.evidence[0].model_copy(update={"quote": "As the page says"})
    plan.features = {}
    plan.good_to_know = [YesNoFact(status="verified", value=True, evidence=[proof], note=note)]
    good = {"why": f"{product.name} was picked.", "setup_tip": "Start.", "setup_tip_url": None}
    ai.replies = [message(good | {"setup_tip": tip}), message(good)]
    await explain(conn, "run", report.project, report.products, report.decision)
    assert ai.models == ([CHEAP] if fine else [CHEAP, STRONG])


@pytest.mark.parametrize(
    ("levels", "words", "fine"),
    [
        # The first two are from saved runs.
        ({"backups": "guess"}, "It makes automatic backups, which the project marked as nice.", 0),
        ({}, "It can run the app from its own Dockerfile.", 0),
        ({"backups": "guess"}, "The project wants Postgres, locks and automatic backups.", 0),
        ({"backups": "guess"}, "Automatic backups fit the project's nice-to-have need.", 0),
        ({"backups": "guess"}, "It makes backups, as requested by the project.", 0),
        ({"websockets": "unknown"}, "The app uses WebSockets.", 0),
        ({}, "Point it at your Dockerfile.", 0),
        ({}, "It stays within the project's budget.", 0),
        ({"backups": "guess"}, "It makes automatic backups, which would only help.", 1),
        ({"backups": "guess"}, "We assume the project wants automatic backups.", 1),
        ({"postgres": "must"}, "The project needs Postgres, and it also makes backups.", 1),
        (
            {"backups": "guess", "postgres": "must"},
            "It offers automatic backups and Postgres, which the project needs.",
            1,
        ),
        ({}, "It can run a Dockerfile.", 1),
        ({"websockets": "unknown"}, "Nobody has said whether the app uses WebSockets.", 1),
        ({"websockets": "unknown"}, "Its WebSockets work without extra setup.", 1),
        # Once a person or the code has said so, the same words are true.
        ({"backups": "nice"}, "It makes automatic backups, which the project marked as nice.", 1),
        ({"docker": "must"}, "It can run the app from its own Dockerfile.", 1),
        ({"websockets": "nice"}, "The app uses WebSockets.", 1),
    ],
)
async def test_nothing_is_told_about_the_project_that_nothing_shows(
    conn: Conn, ai: Claude, levels: dict[Feature, Any], words: str, fine: int
) -> None:
    for field in ("why", "setup_tip"):
        models = await _models(conn, ai, "app_hosting", levels, words, field)
        assert models == ([CHEAP] if fine else [CHEAP, STRONG])


async def test_the_ai_is_told_where_a_need_comes_from(conn: Conn, ai: Claude) -> None:
    await _models(conn, ai, "database", {"backups": "guess", "postgres": "must"}, "", "why")
    sent = json.loads(ai.asked[0]["messages"][0]["content"][0]["text"])
    needs = sent["project"]["needs_from_this_tool"]
    assert [n["from"] for n in needs] == ["our guess", "a person"]
    marked = {f["about"]: "in_project" in f for f in sent["pick"]["facts"]}
    assert marked[LABELS["postgres"]] is False and marked["session_locks"] is True
