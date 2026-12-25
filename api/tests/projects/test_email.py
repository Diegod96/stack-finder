"""What the code says about the email it sends."""

import pytest

from stack_finder.shapes import Feature

from .conftest import Web
from .test_audit import package
from .test_github import need, read


@pytest.mark.parametrize(
    ("files", "feature", "level"),
    [
        ({"package.json": package("nodemailer")}, "smtp", "must"),
        ({"app/mail.py": "import smtplib"}, "smtp", "must"),
        ({"package.json": package("express")}, "smtp", "unknown"),
    ],
)
async def test_found_in_code(
    web: Web, files: dict[str, str], feature: Feature, level: str | None
) -> None:
    found = need(await read(web, files), feature)
    assert found and found.level == level
    assert bool(found.evidence) == (found.source == "code")
