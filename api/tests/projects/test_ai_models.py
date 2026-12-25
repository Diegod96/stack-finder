"""What the code says about the AI models it calls."""

import pytest

from stack_finder.shapes import Feature

from .conftest import Web
from .test_audit import package
from .test_github import need, read


@pytest.mark.parametrize(
    ("files", "feature", "level"),
    [
        ({"src/ask.ts": '[{ type: "image_url", image_url: { url } }]'}, "image_input", "must"),
        ({"src/ask.py": "ask(tools=tools, tool_choice=choice)"}, "tool_use", "must"),
        ({"src/ask.py": "ask(response_format=Answer)"}, "structured_output", "must"),
        ({"package.json": package("express")}, "no_training", "unknown"),
    ],
)
async def test_found_in_code(
    web: Web, files: dict[str, str], feature: Feature, level: str | None
) -> None:
    found = need(await read(web, files), feature)
    assert found and found.level == level
    assert bool(found.evidence) == (found.source == "code")
