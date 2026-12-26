"""Turning a page into sections, and Markdown into the words a person would see."""

import html
import json
import re
from functools import lru_cache

from ..shapes import Section

_HEADING = re.compile(r" {0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_FENCE = re.compile(r" {0,3}(```|~~~)")
# Server names that vendors print as a bare line above each card, such as CPX22.
_CARD_NAME = re.compile(r"([A-Z]{2,6})-?\d{1,4}[a-z]?")
_CARD_LEVEL = 7

_IMAGE = re.compile(r"!\[([^\[\]]*)\]\([^()]*(?:\([^()]*\)[^()]*)*\)")
_LINK = re.compile(r"\[([^\[\]]*)\]\([^()]*(?:\([^()]*\)[^()]*)*\)")
_TAG = re.compile(r"</?[a-zA-Z][^<>]*>")
_BULLET = re.compile(r"^\s*(?:[-+*•]|>)\s+", re.MULTILINE)
TABLE_RULE = re.compile(r"^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$")
_TOKEN = re.compile(r"\d+(?:[.,]\d+)*|[^\W\d_]+|[^\w\s]")
_FORMATTING = set("*`|#~\\")
_SAME = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2011": "-"})


def plain(markdown: str) -> str:
    """Without link addresses, tags or bullets. Bold marks and pipes are dropped in `tokens`."""
    text = _LINK.sub(r"\1", _IMAGE.sub(r"\1", markdown))
    return _BULLET.sub("", html.unescape(_TAG.sub(" ", text)))


def _token_text(markdown: str) -> str:
    lines = (li for li in markdown.splitlines() if not ("|" in li and TABLE_RULE.match(li)))
    return plain("\n".join(lines)).translate(_SAME).casefold()


@lru_cache(maxsize=1024)
def tokens(markdown: str) -> tuple[str, ...]:
    """Words, whole numbers and symbols. "$5" is never found inside "$50" or "$5.25"."""
    return tuple(t for t in _TOKEN.findall(_token_text(markdown)) if t not in _FORMATTING)


def price_tokens(markdown: str, start: int, stop: int | None = None) -> str:
    """Keep attached currency prefixes intact. An article in "a $5 plan" is a separate word."""
    text = _token_text(markdown)
    matches = [m for m in _TOKEN.finditer(text) if m[0] not in _FORMATTING]
    parts: list[str] = []
    for i, token in enumerate(matches[start:stop], start):
        if (
            token[0] == "$"
            and i
            and matches[i - 1][0] not in {"or", "vs"}
            and re.fullmatch("[a-z]{1,2}", matches[i - 1][0])
        ):
            gap = text[matches[i - 1].end() : token.start()]
            if not gap.strip("*_~`"):
                if parts:
                    parts.pop()
                parts.append(matches[i - 1][0] + "$")
                continue
        parts.append(token[0])
    return " ".join(parts)


def is_json(text: str) -> bool:
    if not text.lstrip().startswith(("{", "[")):
        return False
    try:
        json.loads(text)
    except ValueError:
        return False
    return True


def split_sections(markdown: str) -> list[Section]:
    """Split by heading. The sections joined together are the page, character for character."""
    if is_json(markdown):
        return [Section(heading=None, text=markdown)]
    lines = markdown.splitlines(keepends=True)
    cards = _card_lines(lines)
    sections: list[Section] = []
    above: list[tuple[int, str]] = []
    start = 0

    def close(end: int) -> None:
        if end > start:
            names = [name for _, name in above]
            sections.append(
                Section(
                    heading=names[-1] if names else None,
                    parents=names[:-1],
                    text="".join(lines[start:end]),
                )
            )

    fence: str | None = None
    for i, line in enumerate(lines):
        if mark := _FENCE.match(line):
            fence = mark[1] if fence is None else None if fence == mark[1] else fence
            continue
        match = None if fence else _HEADING.match(line)
        level = _CARD_LEVEL if i in cards else len(match[1]) if match else 0
        name = " ".join(re.sub(r"[*`]", "", plain(match[2] if match else line)).split())
        if level and name:
            close(i)
            start = i
            above = [*[a for a in above if a[0] < level], (level, name)]
    close(len(lines))
    return sections


def _card_lines(lines: list[str]) -> set[int]:
    """Lines that are only a server name, when the page has at least two of that family."""
    found: dict[str, dict[int, str]] = {}
    for i, line in enumerate(lines):
        alone = (i == 0 or not lines[i - 1].strip()) and not "".join(lines[i + 1 : i + 2]).strip()
        if alone and (match := _CARD_NAME.fullmatch(line.strip())):
            found.setdefault(match[1], {})[i] = match[0]
    return {i for family in found.values() if len(set(family.values())) > 1 for i in family}
