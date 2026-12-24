"""Turns clues about a project into 5 to 8 needs a person can edit."""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal

from ..shapes import BudgetTest, Category, CodeRef, Feature, FeatureTest, Need

MAX_NEEDS = 8


@dataclass
class Clue:
    """What was worked out about one feature, and how."""

    level: Literal["must", "nice", "not_needed", "unknown"]
    source: Literal["code", "guess", "person"]
    why: str
    evidence: list[CodeRef] = field(default_factory=list[CodeRef])
    question: str | None = None


# In the order they are shown. When there are too many, a must is kept before anything else.
FEATURES: dict[Feature, tuple[str, list[Category]]] = {
    "postgres": ("Postgres", ["database"]),
    "mysql": ("MySQL", ["database"]),
    "session_locks": ("Locks held for a whole session", ["database"]),
    "listen_notify": ("Live messages from the database (LISTEN/NOTIFY)", ["database"]),
    "pgvector": ("Vector search (pgvector)", ["database"]),
    "background_workers": ("A second process that is always running", ["app_hosting"]),
    "persistent_disk": ("A disk that survives restarts", ["app_hosting"]),
    "websockets": ("Live connections (WebSockets)", ["app_hosting"]),
    "eu_region": ("Hosted in Europe", ["database", "app_hosting", "server"]),
    "us_region": ("Hosted in the United States", ["database", "app_hosting", "server"]),
    "docker": ("Runs a Dockerfile", ["app_hosting", "server"]),
    "backups": ("Automatic backups", ["database"]),
    "always_on": ("Stays on all the time", ["database", "app_hosting"]),
}

# Asked about when nothing was found. The most useful question comes first.
DEFAULTS: dict[Feature, Clue] = {
    "postgres": Clue(
        "unknown", "guess", "It is not known which database it uses.", [], "Does it need Postgres?"
    ),
    "session_locks": Clue(
        "unknown",
        "guess",
        "No such lock was seen, but that does not prove there is none.",
        [],
        "Does it use a database lock so that only one copy of a job runs at a time?",
    ),
    "always_on": Clue(
        "unknown",
        "guess",
        "Some cheap plans sleep when nobody is using them, or expire.",
        [],
        "Must it stay on all the time, even when nobody is using it?",
    ),
    "backups": Clue(
        "nice",
        "guess",
        "Lost data is hard to replace, but nothing asks for backups.",
        [],
        "Would losing a day of data be a serious problem?",
    ),
    "background_workers": Clue(
        "unknown",
        "guess",
        "No separate worker was seen.",
        [],
        "Does it run jobs in the background, apart from the web app?",
    ),
}


def _either(names: list[str]) -> str:
    return " or ".join(filter(None, [", ".join(names[:-1]), names[-1]]))


def build_needs(
    clues: dict[Feature, Clue], budget: Decimal | None = None, sqlite: list[CodeRef] | None = None
) -> tuple[list[Need], list[str]]:
    """The needs, and a note for each thing that was found but did not fit on the list."""
    clues = dict(clues)
    names: dict[Feature, str] = {"postgres": "Postgres", "mysql": "MySQL/MariaDB"}
    servers: list[Feature] = [
        n for n in names if n in clues and (clues[n].level == "must" or clues[n].evidence)
    ]
    choices = ["SQLite"] * bool(sqlite) + [names[name] for name in servers]
    if len(choices) > 1:
        for name in servers:
            others = " and ".join(choice for choice in choices if choice != names[name])
            clues[name].level = "unknown"
            clues[name].question = f"Which one will you run, {_either(choices)}?"
            clues[name].why += f" It can also use {others}."
    if servers and all(clues[name].level != "must" for name in servers):
        for name in ("session_locks", "listen_notify", "pgvector"):
            if name in clues and clues[name].level == "must" and clues[name].source == "code":
                clues[name].level = "unknown"
                clues[name].question = "Is this still needed on the database you will run?"
    if sqlite:
        why = "The app can keep its data in a SQLite file."
        question = "Is a SQLite file where real data lives?"
        clues.setdefault("persistent_disk", Clue("unknown", "code", why, sqlite[:3], question))
        if not servers:
            question = "Will it stay on SQLite, or does it need Postgres?"
            clues["postgres"] = Clue("unknown", "code", why, sqlite[:3], question)

    room = MAX_NEEDS - 1  # The budget is always shown.
    found: list[Feature] = [n for n in FEATURES if n in clues and clues[n].level != "not_needed"]
    found.sort(key=lambda name: clues[name].level != "must")
    notes = [f"Also found, but left off the list: {FEATURES[n][0]}" for n in found[room:]]
    shown = {name: clues[name] for name in found[:room]}
    # What is not needed takes the place of a guess, and is the first thing left off.
    for name, clue in {**DEFAULTS, **clues}.items():
        needless = name == "postgres" and name not in clues and bool(servers)
        if len(shown) < room and name not in shown and not needless:
            shown[name] = clue

    needs = [
        Need(
            id=name.replace("_", "-"),
            label=label,
            categories=categories,
            test=FeatureTest(feature=name),
            level=shown[name].level,
            source=shown[name].source,
            evidence=shown[name].evidence,
            why=shown[name].why,
            question=shown[name].question,
        )
        for name, (label, categories) in FEATURES.items()
        if name in shown
    ]
    needs.append(
        Need(
            id="budget",
            label="Monthly budget",
            categories=["database", "app_hosting", "server"],
            # The amount is only a starting point for the person while the level is unknown.
            test=BudgetTest(max_usd_per_month=Decimal(50) if budget is None else budget),
            level="unknown" if budget is None else "must",
            source="guess" if budget is None else "person",
            why="No monthly budget was given." if budget is None else "You gave this budget.",
            question="What is the most you would pay each month?" if budget is None else None,
        )
    )
    return needs, notes
