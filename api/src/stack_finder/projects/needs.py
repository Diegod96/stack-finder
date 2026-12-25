"""Turns clues about a project into needs a person can edit: 5 to 8 for databases, app hosting
and servers together, and all the needs of each other category."""

from dataclasses import replace
from decimal import Decimal

from ..categories import ABOUT, DEFAULTS, FEATURES, Clue
from ..shapes import BudgetTest, Category, CodeRef, Feature, FeatureTest, Need

MAX_NEEDS = 8


def _either(names: list[str]) -> str:
    return " or ".join(filter(None, [", ".join(names[:-1]), names[-1]]))


def build_needs(
    clues: dict[Feature, Clue],
    budget: Decimal | None = None,
    sqlite: list[CodeRef] | None = None,
    all_read: bool = True,
) -> tuple[list[Need], list[str]]:
    """The needs, and a note for each thing that was found but did not fit on the list."""
    separate = [need for category in ABOUT for need in _needs_of(category, clues, all_read)]
    clues = {name: clue for name, clue in clues.items() if name in FEATURES}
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
            shown[name] = clue if name in clues else _default(clue, all_read)

    needs = [
        _need(name, label, categories, shown[name])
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
    return [*needs, *separate], notes


def _need(name: Feature, label: str, categories: list[Category], clue: Clue) -> Need:
    return Need(
        id=name.replace("_", "-"),
        label=label,
        categories=categories,
        test=FeatureTest(feature=name),
        level=clue.level,
        source=clue.source,
        evidence=clue.evidence,
        why=clue.why,
        question=clue.question,
    )


def _default(clue: Clue, all_read: bool) -> Clue:
    """Not seen says less when some files were not read."""
    if all_read:
        return clue
    return replace(clue, why=clue.why.replace(" seen", " seen in the files that were read", 1))


def _needs_of(category: Category, clues: dict[Feature, Clue], all_read: bool) -> list[Need]:
    """Every need of a category that has its own list. These take no room from the others."""
    about = ABOUT[category]
    needs = [
        _need(name, wanted.label, [category], clues.get(name) or _default(wanted.default, all_read))
        for name, wanted in about.wanted.items()
    ]
    # A budget in the description is for hosting, or for everything together. Do not guess a share.
    budget = Need(
        id=f"budget-{category.replace('_', '-')}",
        label="Monthly budget",
        categories=[category],
        test=BudgetTest(max_usd_per_month=Decimal(50)),
        level="unknown",
        source="guess",
        why=f"No budget was given for the {about.noun} alone.",
        question=f"What is the most you would pay for the {about.noun} each month?",
    )
    return [*needs, budget]
