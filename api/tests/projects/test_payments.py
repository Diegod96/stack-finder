"""What the code says about how money is taken."""

import pytest

from stack_finder.shapes import Feature

from .conftest import Web
from .test_audit import package
from .test_github import need, read


@pytest.mark.parametrize(
    ("files", "feature", "level"),
    [
        ({"src/pay.ts": 'create({ mode: "subscription" })'}, "subscriptions", "must"),
        ({"src/pay.ts": '// mode: "subscription"'}, "subscriptions", "unknown"),
        ({"package.json": package("express")}, "merchant_of_record", "unknown"),
    ],
)
async def test_found_in_code(
    web: Web, files: dict[str, str], feature: Feature, level: str | None
) -> None:
    found = need(await read(web, files), feature)
    assert found and found.level == level
    assert bool(found.evidence) == (found.source == "code")
