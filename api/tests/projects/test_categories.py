"""What every category with its own file must have, and how its needs are found. The tests of what
one category finds are in its own file, such as test_logins.py."""

import re
from decimal import Decimal

import pytest

from stack_finder.categories import ABOUT, FEATURES, SUPPORTS, WANTED
from stack_finder.projects import github as reader
from stack_finder.projects import read_project
from stack_finder.shapes import METRICS, BudgetTest, Category, Project, ProjectSource
from stack_finder.sizes import SIZES, sizes_for

from .conftest import Web, shared_needs
from .test_github import need, read


def in_category(project: Project, category: Category) -> list[str]:
    return [n.id for n in project.needs if category in n.categories]


def test_every_category_file_is_complete() -> None:
    assert set(METRICS) == {"database", "app_hosting", "server", *ABOUT}
    assert not WANTED.keys() & (FEATURES.keys() | SUPPORTS.keys())
    assert len(WANTED) == sum(len(about.wanted) for about in ABOUT.values())  # in one file only
    for about in ABOUT.values():
        for name, wanted in about.wanted.items():
            assert wanted.default.source == "guess" and wanted.default.level != "must", name
            assert wanted.default.question or wanted.default.level != "unknown", name
            re.compile(f"{wanted.said}|{wanted.hinted}")
    for size in SIZES:
        assert set(size.usage) == {m for metrics in METRICS.values() for m in metrics}
    for category, metrics in METRICS.items():
        assert [tuple(s.usage) for s in sizes_for(category)] == [metrics] * 3


async def test_a_category_shows_all_its_needs_and_takes_no_room(web: Web) -> None:
    text = "Postgres, MySQL, pgvector, websockets, Docker, Celery, backups, a persistent disk, SAML"
    project = await read_project(ProjectSource(kind="description", text=text))
    assert len(shared_needs(project)) == 8
    assert "budget" in in_category(project, "database")
    for category, about in ABOUT.items():
        names = [name.replace("_", "-") for name in about.wanted]
        assert in_category(project, category) == [*names, f"budget-{category.replace('_', '-')}"]
    assert (found := need(project, "enterprise_sso")) and found.level == "must"


async def test_a_budget_for_everything_is_not_a_budget_for_one_more_service() -> None:
    source = ProjectSource(kind="description", text="An app. Our budget is $25 a month.")
    budgets = {n.id: n for n in (await read_project(source)).needs if n.test.type == "budget"}
    assert budgets.pop("budget").level == "must"
    assert len(budgets) == len(ABOUT)
    for budget in budgets.values():
        assert (budget.level, budget.source) == ("unknown", "guess")
        assert budget.test == BudgetTest(max_usd_per_month=Decimal(50)) and budget.question


async def test_more_files_are_read_and_change_no_other_need(
    web: Web, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = {
        "src/server.ts": 'import x from "x"',
        "src/deep/er/passkey.ts": "navigator.credentials.create({ publicKey: options })",
        "src/deep/er/other.ts": "navigator.credentials.create({ publicKey: options })",
        # The files read for one kind of tool say nothing about the others.
        "src/deep/er/login.ts": 'await db.query("SELECT pg_advisory_lock(1)")',
    }
    monkeypatch.setitem(reader.MAX_FILES, "source", 1)
    project = await read(web, files)
    found = need(project, "passkeys")
    assert found and (found.level, found.source) == ("must", "code")
    assert [e.path for e in found.evidence] == ["src/deep/er/passkey.ts"]
    assert not any("other.ts" in url for url in web.urls)
    lock = need(project, "session_locks")
    assert lock and lock.source == "guess"
    assert "3 of 4 code files were not read, to stay quick" in project.unknowns
