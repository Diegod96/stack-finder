"""Reads a live site or a written description. Neither shows how a database is used."""

import re
from datetime import UTC, datetime
from decimal import Decimal
from html.parser import HTMLParser
from uuid import uuid4

from ..shapes import Feature, Project, ProjectSource
from .needs import FEATURES, Clue, build_needs
from .net import get_public_page

MAX_PAGE_BYTES = 2_000_000


class _Head(HTMLParser):
    """The title and descriptions of a page. Nothing else on it is used."""

    def __init__(self) -> None:
        super().__init__()
        self.found: dict[str, str] = {}
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "title" and "title" not in self.found:
            self._in_title = True
        elif tag == "meta":
            name = (values.get("name") or values.get("property") or "").lower()
            self.found.setdefault(name, values.get("content") or "")

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.found["title"] = self.found.get("title", "") + data

    def first(self, *names: str) -> str:
        texts = (" ".join(self.found.get(name, "").split()) for name in names)
        return next((text[:300] for text in texts if text), "")


async def read_site(source: ProjectSource) -> Project:
    link = source.text.strip()
    url, html = await get_public_page(link if "://" in link else f"https://{link}", MAX_PAGE_BYTES)
    head = _Head()
    head.feed(html)
    title = head.first("og:title", "title")
    about = head.first("description", "og:description")
    needs, notes = build_needs({})
    unknowns = [
        "Which database it uses and how",
        "How it is hosted, and whether it runs background jobs",
        "How much data the project stores and sends",
        *notes,
    ]
    if not title and not about:
        unknowns.insert(0, "What the app does, because the page has no title or description")
    return Project(
        id=uuid4().hex,
        source=source,
        name=head.first("og:site_name") or title or url.host,
        summary=about or title or f"A site at {url.host}.",
        needs=needs,
        unknowns=unknowns,
        read_at=datetime.now(UTC),
    )


_KEYWORDS: dict[Feature, str] = {
    "postgres": r"postgres(?:ql)?",
    "mysql": r"mysql|mariadb",
    "session_locks": r"session[- ](?:level[- ])?locks?|pg_advisory_lock",
    "listen_notify": r"listen\s*(?:/|and)\s*notify|pg_notify",
    "pgvector": r"pgvector",
    "background_workers": r"background (?:workers?|process(?:es)?)|worker process|celery|sidekiq",
    "persistent_disk": r"persistent (?:disk|volume|storage)",
    "websockets": r"web ?sockets?",
    "eu_region": r"(?:hosted|stored|stays?|servers?|region|data) (?:must )?(?:be |stay )?"
    r"(?:in|within) (?:the )?(?:eu|europe)",
    "us_region": r"(?:hosted|stored|stays?|servers?|region|data) (?:must )?(?:be |stay )?"
    r"(?:in|within) (?:the )?(?:us|usa|united states)",
    "docker": r"docker(?:file)?",
    "backups": r"backups?|backed up",
    "always_on": r"always[- ]on|never sleeps?|24/7",
}
# These can mean something else, so they only raise the question, and only when nothing clearer
# was said.
_HINTS: dict[Feature, str] = {
    "session_locks": r"advisory[- ]locks?",
    "pgvector": r"vector search",
    "background_workers": r"background (?:jobs?|tasks?)",
    "persistent_disk": r"sqlite",
}
_NOT = re.compile(
    r"\b(?:no|not|without|never|avoid|don'?t|doesn'?t|isn'?t|instead of|rather than)"
    r"(?: [\w'/-]+){0,3} $"
    r"|\b(?:off|leaving|replacing|(?:away|migrating|moving|switching) from)"
    r"(?: (?!to |with )[\w'/-]+){0,3} $"
)
_NOT_FAR = re.compile(r"\b(?:no|not|without|never|avoid|don't|doesn't)\b")
_AFTER = re.compile(
    r"^(?: [\w'/-]+)?(?: (?:is|are|would be) (?:not|optional|unnecessary|nice)| (?:isn't|aren't))\b"
)
_MAYBE = re.compile(
    r"\b(?:maybe|perhaps|might|may|could|possibly|not sure|unsure|considering|if|whether)\b"
)
_BUDGET = re.compile(
    r"(?:\b(?:our|my) (?:(?:monthly|total|hosting|maximum|max) )?budget|(?:^|[.;:!?] )budget"
    r"|\b(?:we|i) (?:can|want to) (?:only )?spend)\b"
    r"[^.\n$€£\d]{0,30}\$ ?(\d{1,6}(?:,\d{3})*(?:\.\d+)?)(k?)"
    r" ?(?:usd|dollars)? ?(?:/|per|a|each|every)? ?(?:mo|month|monthly)\b"
)


def _find(words: str | None, text: str) -> list[re.Match[str]]:
    return list(re.finditer(rf"(?<![\w-])(?:{words})(?![\w-])", text, re.I)) if words else []


def read_description(source: ProjectSource) -> Project:
    text = " ".join(source.text.replace("\u2019", "'").split())
    clues: dict[Feature, Clue] = {}
    for feature, words in _KEYWORDS.items():
        clear = _find(words, text)
        for match in clear or _find(_HINTS.get(feature), text):
            # Only the words of the same sentence, before the match, can change its meaning.
            before = re.split(r"[.!?;]\s|\bbut\b", text[: match.start()].lower())[-1]
            name = FEATURES[feature][0]
            after = text[match.end() : match.end() + 80].lower()
            refused = _NOT.search(before)
            if refused and not clear:
                continue  # No SQLite does not mean no disk.
            if (
                _MAYBE.search(before)
                or not clear
                or _AFTER.match(after)
                or (_NOT_FAR.search(before) and not refused)
            ):
                clue = Clue(
                    "unknown",
                    "person",
                    f'You mentioned "{match[0]}", but it is not clear that you need it.',
                    question=f"Is this a must: {name}?",
                )
            elif refused:
                clue = Clue("not_needed", "person", f'You said it is not needed: "{match[0]}".')
            else:
                clue = Clue("must", "person", f'You mentioned "{match[0]}".')
            # When a description says two things about one need, ask.
            if feature in clues and clues[feature].level != clue.level:
                clue = Clue(
                    "unknown",
                    "person",
                    f'The description says different things about "{match[0]}".',
                    question=f"Is this a must: {name}?",
                )
            clues[feature] = clue

    amounts = {
        Decimal(m[1].replace(",", "")) * (1000 if m[2] else 1)
        for m in _BUDGET.finditer(text.lower())
    }
    needs, notes = build_needs(clues, amounts.pop() if len(amounts) == 1 else None)
    first = re.split(r"(?<=[.!?])\s", text)[0]
    return Project(
        id=uuid4().hex,
        source=source,
        name="Your project",
        summary=first if len(first) <= 300 else f"{first[:297]}...",
        needs=needs,
        unknowns=[
            "Anything the description does not say",
            "How much data the project stores and sends",
            *notes,
        ],
        read_at=datetime.now(UTC),
    )
