"""Databases, app hosting and servers must keep giving the answers saved in same_answers.json.

The file was first written by the code from before the other categories were added. If a price
in the list or a rule for these three changes on purpose, write it again and read the diff:
    WRITE_ANSWERS=1 uv run pytest tests/projects/test_same_answers.py
"""

import hashlib
import json
import os
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from stack_finder.prices.vendors import listings
from stack_finder.projects import read_project
from stack_finder.rules import decide
from stack_finder.sample import demo_report, sample_report
from stack_finder.shapes import Category, DecisionInputs, Project, ProjectSource
from stack_finder.sizes import sizes_for

from .conftest import Web, github, shared_needs
from .test_audit import KUMA, ROOM, VAULT

SAVED = Path(__file__).with_name("same_answers.json")
OLD: tuple[Category, ...] = ("database", "app_hosting", "server")
DESCRIPTIONS = (
    "An app.",
    "A booking app for dentists. It uses Postgres and a session lock. We don't need Docker. "
    "Our budget is $25 a month.",
    "Celery background workers, websockets and a persistent disk. It runs in Docker, always on, "
    "and data must stay in the EU. Our budget is $40 per month.",
    "Moving from MySQL to Postgres with pgvector, LISTEN/NOTIFY and backups. Maybe SQLite.",
)


def digest(data: Any) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:16]


async def test_same_answers(web: Web, sample_files: dict[str, str]) -> None:
    projects: dict[str, Project] = {}
    for text in DESCRIPTIONS:
        projects[text] = await read_project(ProjectSource(kind="description", text=text))
    repos = {"invoice-bell": sample_files, "room": ROOM, "kuma": KUMA, "vaultwarden": VAULT}
    for name, files in repos.items():
        web.answer = github(files, name=f"example/{name}")
        link = f"https://github.com/example/{name}"
        projects[name] = await read_project(ProjectSource(kind="github", text=link))
    demo, sample = demo_report(), sample_report()
    projects |= {"the demo": demo.project, "the sample": sample.project}

    others = {id for id, x in listings().items() if x.product.category not in OLD}
    needs: dict[str, Any] = {}
    for name, project in projects.items():
        kept = shared_needs(project)
        rest = project.model_dump(mode="json", exclude={"id", "read_at", "needs", "memory"})
        rest["uses"] = [u for u in rest["uses"] if u["product_id"] not in others]
        needs[name] = {
            "needs": [f"{n.id}: {n.level}, {n.source}" for n in kept],
            "all of it": digest([rest, [n.model_dump(mode="json") for n in kept]]),
        }

    lists = {
        "demo": (demo.products, demo.created_at),
        "sample": (sample.products, sample.created_at),
        "vendors": ([x.product for x in listings().values()], datetime(2026, 12, 25, tzinfo=UTC)),
    }
    answers: dict[str, Any] = {}
    for listed, (products, now) in lists.items():
        for category in OLD:
            if all(p.category != category for p in products):
                continue
            sizes = sizes_for(category)
            for project, found in projects.items():
                for size in sizes:
                    inputs = DecisionInputs(category=category, needs=found.needs, size=size)
                    decision = decide(products, inputs, sizes, now)
                    # The saved answers are older than the open needs. tests/rules checks those.
                    whole = decision.model_dump(mode="json", exclude={"open_needs"})
                    whole["inputs"]["needs"] = [
                        n.model_dump(mode="json") for n in shared_needs(found)
                    ]
                    bills = [r.bill.usd for r in decision.results]
                    answers[f"{listed}, {category}, {project[:30]}, {size.name}"] = {
                        "pick": decision.pick or decision.tied,
                        "runner_up": decision.runner_up,
                        "bills": str(
                            sum((b for b in bills if b is not None), Decimal(0)).normalize()
                        ),
                        "flip": decision.flip and decision.flip.sentence,
                        "summary": decision.summary,
                        "all of it": digest(whole),
                    }

    now_said = {"needs": needs, "answers": answers}
    if os.environ.get("WRITE_ANSWERS"):
        SAVED.write_text(json.dumps(now_said, indent=1, ensure_ascii=False) + "\n")
    assert now_said == json.loads(SAVED.read_text())
