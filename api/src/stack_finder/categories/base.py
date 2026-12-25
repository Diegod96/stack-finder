"""What a category's file is made of. Plain data: the code that reads it is elsewhere."""

import re
from dataclasses import dataclass, field
from typing import Literal, NamedTuple

from ..shapes import CodeRef, Feature

type Level = Literal["must", "nice", "unknown"]


@dataclass
class Clue:
    """What was worked out about one feature, and how."""

    level: Literal["must", "nice", "not_needed", "unknown"]
    source: Literal["code", "guess", "person"]
    why: str
    evidence: list[CodeRef] = field(default_factory=list[CodeRef])
    question: str | None = None


class Packages(NamedTuple):
    """Packages that show a need. `names` has spaces between them, and `{}` in `why` is the one
    that was found."""

    names: str
    why: str
    level: Level = "must"
    question: str | None = None


class Sign(NamedTuple):
    """One line of code that shows a need. Comments are gone before it is looked for."""

    pattern: re.Pattern[str]
    why: str
    level: Level = "must"
    question: str | None = None
    files: re.Pattern[str] | None = None
    """Only in files whose path has this. None for all code and settings."""
    places: int = 1
    """How many lines must show it. More than 1 leaves out scripts and checks run by hand."""


@dataclass(frozen=True)
class Wanted:
    """One yes-or-no need, and every way to find it."""

    label: str
    offers: str
    """The vendors' usual words for it: "Does it offer passkeys?" A quote is proof only when it
    holds these words."""
    default: Clue
    """Shown when nothing was found, so it always has a level of `unknown` or `nice`."""
    said: str
    """What a person writes in a description when they need it, as a pattern."""
    hinted: str | None = None
    """The same, for words that can also mean something else. They only raise the question."""
    packages: tuple[Packages, ...] = ()
    signs: tuple[Sign, ...] = ()


class Generic(NamedTuple):
    """A product name that is also an everyday word. The name alone proves nothing."""

    query: str
    sites: tuple[str, ...]
    context: re.Pattern[str]
    """One of these beside the name in a title means the product."""


@dataclass(frozen=True)
class About:
    """Everything about one category that is not a vendor, a shape or an amount."""

    noun: str
    """ "login service". Also what is searched for beside a product's name."""
    wanted: dict[Feature, Wanted]
    """In the order they are shown. A run in this category shows them all."""
    read_first: re.Pattern[str]
    """Words in the path of a source file that most likely holds the signs."""
    used_packages: dict[str, str] = field(default_factory=dict[str, str])
    """Package name to product id, for a tool the project already uses."""
    used_code: dict[str, re.Pattern[str]] = field(default_factory=dict[str, re.Pattern[str]])
    """Product id to a line of code or settings that only its users have."""
    explain: str = ""
    """More instructions for the AI that explains the pick."""
    never_say: re.Pattern[str] | None = None
    """An explanation with this in it is thrown away."""
    generic: dict[str, Generic] = field(default_factory=dict[str, Generic])
    """Product name in small letters."""
