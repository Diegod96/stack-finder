from decimal import Decimal

import pytest

from stack_finder.projects import read_project
from stack_finder.shapes import BudgetTest, Need, ProjectSource

from .conftest import shared_needs


async def needs(text: str) -> dict[str, Need]:
    project = await read_project(ProjectSource(kind="description", text=text))
    shared = shared_needs(project)
    assert 5 <= len(shared) <= 8
    return {need.id: need for need in shared}


async def test_what_is_said_is_kept_and_the_rest_is_unknown() -> None:
    found = await needs(
        "A booking app for dentists. It uses Postgres and a session lock. "
        "We don't need Docker. Our budget is $25 a month."
    )
    assert {i: (n.level, n.source) for i, n in found.items()} == {
        "postgres": ("must", "person"),
        "session-locks": ("must", "person"),
        "docker": ("not_needed", "person"),
        "budget": ("must", "person"),
        "background-workers": ("unknown", "guess"),
        "backups": ("nice", "guess"),
        "always-on": ("unknown", "guess"),
    }
    assert found["budget"].test == BudgetTest(max_usd_per_month=Decimal(25))


@pytest.mark.parametrize(
    ("text", "need", "level"),
    [
        ("A blog.", "session-locks", "unknown"),
        ("Moving from MySQL to Postgres.", "mysql", "not_needed"),
        ("Moving from MySQL to Postgres.", "postgres", "must"),
        ("Postgres or MySQL.", "postgres", "unknown"),
        ("Maybe with Docker.", "docker", "unknown"),
        ("Docker is not needed.", "docker", "unknown"),
        ("We don't want Redis, websockets or Docker.", "docker", "unknown"),
        ("Transaction-level advisory locks only.", "session-locks", "unknown"),
        ("We need vector search in Elasticsearch.", "pgvector", "unknown"),
        ("We use SQLite in memory only.", "persistent-disk", "unknown"),
        ("Our customers spend $20 a month.", "budget", "unknown"),
        ("Our customers budget $20 a month for groceries.", "budget", "unknown"),
        ("We need pgvector for vector search.", "pgvector", "must"),
        ("We require a persistent disk for SQLite.", "persistent-disk", "must"),
        ("Customers pay $20 per month.", "budget", "unknown"),
        ("Our budget is €20 per month.", "budget", "unknown"),
        ("Our budget is $500 per year.", "budget", "unknown"),
    ],
)
async def test_plain_rules(text: str, need: str, level: str) -> None:
    found = (await needs(text))[need]
    assert found.level == level
    if level == "unknown":
        assert found.question


async def test_no_sqlite_says_nothing_about_a_disk() -> None:
    assert "persistent-disk" not in await needs("We do not use SQLite.")
