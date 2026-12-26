"""Is a quote really on the page, and about the right plan?

When it is not clear whose quote it is, the answer is no. A fact is then unknown, not wrong.
"""

import re
from collections.abc import Iterator

from ..shapes import Page, QuoteCheck, Section
from .text import TABLE_RULE, is_json, tokens

Tokens = tuple[str, ...]

_PLAN_WORDS = {"plan", "plans", "tier"}
# What may follow a plan's name in a heading or cell. Any other word can make it another plan:
# "Pro Plus", "Pro+", "Pro (legacy)".
_AFTER_NAME = {":", "\u2013", "\u2014", "$", "\u20ac", "\u00a3"}
_LEAD_IN = {"on", "the", "with", "in", "under", "our"}
_AFTER_SUBJECT = (
    _PLAN_WORDS
    | _AFTER_NAME
    | set("is costs includes has starts offers gives gets comes supports".split())
)
# A smaller heading under a plan's own is still about that plan only if it is made of these.
_DESCRIBES = set(
    "limits limit features feature included includes include pricing price prices cost costs "
    "storage compute memory transfer bandwidth network backups support details overview specs "
    "usage resources quotas billing overages regions".split()
)
_FILLER = set("what s ' is are and & the your in of for with : ?".split())
_PARAGRAPH = re.compile(r"\s*(?:$|#|[-+*\u2022>]\s|\d+[.)]\s)")
_PLAN_COLUMN = {"plan", "plans", "tier"}
# Columns that can name what a row is about, besides the first one, when none says "Plan".
_NAME_COLUMNS = set("id name plan tier type sku instance size model server product".split())
_NAME_KEYS = {"id", "name", "label", "title", "slug", "plan", "sku", "displayname", "display_name"}
_NAME_KEYS |= {"tier", "planname", "plan_name"}
_JSON_PART = re.compile(r'"((?:[^"\\]|\\.)*)"|[{}\[\],:]')


def check_quote(quote: str, page: Page, plan_name: str | None) -> QuoteCheck:
    """Is this quote on the page, and under this plan? `plan_name=None` checks only the page.

    In a table with a column for each plan, quote the plan's own cell, or the row's label and
    then that cell: "Storage 10 GB". A whole row holds every plan's value, so it is refused.
    """
    want = tokens(quote)
    if not any(t.isalnum() or t[0].isdigit() for t in want):
        return QuoteCheck(ok=False, problem="not_on_page")
    plan = _strip_plan_words(tokens(plan_name)) if plan_name is not None else None
    on_page = False
    for section in page.sections:
        there = _has(tokens(section.text), want)
        on_page = on_page or there
        if there if plan is None else bool(plan) and _under_plan(section, want, plan):
            return QuoteCheck(ok=True, section=section.heading)
    return QuoteCheck(ok=False, problem="wrong_plan" if on_page else "not_on_page")


def _find(text: Tokens, want: Tokens) -> list[int]:
    n = len(want)
    return [i for i in range(len(text) - n + 1) if text[i] == want[0] and text[i : i + n] == want]


def _has(text: Tokens, want: Tokens) -> bool:
    return bool(_find(text, want))


def _strip_plan_words(name: Tokens) -> Tokens:
    while len(name) > 1 and name[-1] in _PLAN_WORDS:
        name = name[:-1]
    return name


def _names(text: Tokens, plan: Tokens) -> bool | None:
    """True: this heading or cell is the plan's name. False: it is a different or longer name
    that contains it. None: it does not mention the plan."""
    if text[:1] in (("the",), ("our",)):
        text = text[1:]
    if text[: len(plan)] == plan:
        rest = text[len(plan) :]
        while rest and rest[0] in _PLAN_WORDS:
            rest = rest[1:]
        return not rest or rest[0] in _AFTER_NAME
    return False if _has(text, plan) else None


def _under_plan(section: Section, want: Tokens, plan: Tokens) -> bool:
    if section.heading is None and is_json(section.text):
        return any(_has(tokens(part), want) for part in _json_objects(section.text, plan))
    under_heading = _under_heading(section, plan)
    prose, tables = _split_tables(section.text)
    if any(_in_table(table, want, plan, under_heading) for table in tables):
        return True
    return (under_heading or _is_about(want, plan)) and any(
        _in_prose(block, want, plan, under_heading) for block in prose
    )


def _under_heading(section: Section, plan: Tokens) -> bool:
    # The closest heading that mentions the plan decides.
    for heading in [section.heading, *reversed(section.parents)]:
        words = tokens(heading or "")
        named = _names(words, plan)
        rest = set(words) - _FILLER
        if named is not None or not rest or not rest <= _DESCRIBES:
            return bool(named)
    return False


def table_quote_tails(quote: str, page: Page, plan_name: str) -> Iterator[str]:
    """Words and symbols after the quote in the very same plan-owned table cell."""
    want, plan = tokens(quote), _strip_plan_words(tokens(plan_name))
    if not want or not plan:
        return
    for section in page.sections:
        _, tables = _split_tables(section.text)
        for table in tables:
            for tail in _table_tails(table, want, plan, _under_heading(section, plan)):
                yield " ".join(tail)


def _in_prose(block: str, want: Tokens, plan: Tokens, under_heading: bool) -> bool:
    # A sentence can run over a line break, but not into the next paragraph, bullet or heading.
    words: list[tuple[str, int]] = []
    paragraph = 0
    after_heading = False
    for line in block.splitlines():
        paragraph += bool(after_heading or _PARAGRAPH.match(line))
        after_heading = line.lstrip().startswith("#")
        words += [(word, paragraph) for word in tokens(line)]
    text = tuple(word for word, _ in words)

    def new_sentence(i: int) -> bool:
        return i in (0, len(text)) or text[i - 1] in ".!?" or words[i - 1][1] != words[i][1]

    for start in _find(text, want):
        end = start + len(want)
        if not (under_heading or new_sentence(start) or text[start - 1] in ";:"):
            continue
        while not new_sentence(start):
            start -= 1
        while not new_sentence(end):
            end += 1
        # "Pro Plus costs $50" can be in the text about Pro.
        sentence = text[start:end]
        after = {
            sentence[i + len(plan)] for i in _find(sentence, plan) if i + len(plan) < len(sentence)
        }
        if all(word in _AFTER_SUBJECT | _DESCRIBES or word in ".!?,;" for word in after):
            return True
    return False


def _is_about(want: Tokens, plan: Tokens) -> bool:
    """A sentence that opens with the plan: "On the Pro plan, ..." or "Pro includes ..."."""
    while want and want[0] in _LEAD_IN:
        want = want[1:]
    after = want[len(plan) : len(plan) + 1]
    return want[: len(plan)] == plan and bool(after) and after[0] in _AFTER_SUBJECT


def _in_table(rows: list[list[Tokens]], want: Tokens, plan: Tokens, under_heading: bool) -> bool:
    return next(_table_tails(rows, want, plan, under_heading), None) is not None


def _row_tails(row: list[Tokens], want: Tokens) -> Iterator[Tokens]:
    """A quote may span cells. Only the last cell can complete it."""
    for start in _find(tuple(t for cell in row for t in cell), want):
        end = start + len(want)
        for cell in row:
            if end <= len(cell):
                yield cell[end:]
                break
            end -= len(cell)


def _table_tails(
    rows: list[list[Tokens]], want: Tokens, plan: Tokens, under_heading: bool
) -> Iterator[Tokens]:
    header = rows[0]
    columns = [i for i, cell in enumerate(header) if _names(cell, plan)]
    if columns:
        for row in rows:
            if row is not header and not row[-1]:
                continue  # a merged cell can shift the row, so its columns prove nothing
            for i in columns:
                cell = row[i] if i < len(row) else ()
                label = row[0] if i else ()
                # The label alone proves nothing: "Backups" can be there with a "No".
                if cell:
                    for j in _find(label + cell, want):
                        end = j + len(want) - len(label)
                        if end > 0:
                            yield cell[end:]
        return
    named = [row for row in rows[1:] if _row_names(row, header, plan)]
    if named:
        for row in named:
            yield from _row_tails(row, want)
        return
    titles = {word for cell in header for word in cell}
    if (
        len(header) > 2  # its columns could be other plans
        or titles & _PLAN_COLUMN
        or any(_names(cell, plan) is False for cell in [*header, *(row[0] for row in rows)])
    ):
        return  # the table is about other plans, whatever the heading above it says
    if under_heading:
        yield from _row_tails([cell for row in rows for cell in row], want)


def _row_names(row: list[Tokens], header: list[Tokens], plan: Tokens) -> bool:
    """The plan's name fills one cell, or cells side by side: "PS-10" and "arm64"."""
    # A cell merged with the row above is missing here, which moves the others left.
    shift = 0
    while shift < len(row) and not row[-1 - shift]:
        shift += 1
    plan_columns = [i for i, title in enumerate(header) if _PLAN_COLUMN & set(title)]
    if plan_columns:
        return any(i < len(row) and _names(row[i], plan) for i in plan_columns)
    for i in range(len(row)):
        titles = {t for j in (i, i + shift) if j < len(header) for t in header[j]}
        # With no header, only a code like "2c-8g" is clearly a name. "Free" can be a price.
        code = not any(header) and len(plan) > 3 and _has_digit([plan])
        if i and not titles & _NAME_COLUMNS and not code:
            continue
        if _names(row[i], plan):
            return True
        name = row[i]
        for j in range(i + 1, len(row)):
            if name != plan[: len(name)]:
                break
            name += row[j]
            if name == plan:
                return True
    return False


def _split_tables(text: str) -> tuple[list[str], list[list[list[Tokens]]]]:
    lines = text.splitlines()
    prose: list[str] = []
    tables: list[list[list[Tokens]]] = []
    start = i = 0
    while i < len(lines):
        if i > start and "|" in lines[i] and "|" in lines[i - 1] and TABLE_RULE.match(lines[i]):
            end = i + 1
            while end < len(lines) and "|" in lines[end]:
                end += 1
            prose.append("\n".join(lines[start : i - 1]))
            rows = [_cells(line) for line in [lines[i - 1], *lines[i + 1 : end]]]
            # A blank header may have the real one below it. A row with numbers is not one.
            if len(rows) > 1 and not any(rows[0]) and not _has_digit(rows[1]):
                rows.pop(0)
            tables.append(rows)
            start = i = end
        else:
            i += 1
    prose.append("\n".join(lines[start:]))
    return prose, tables


def _has_digit(row: list[Tokens]) -> bool:
    return any(t[0].isdigit() for cell in row for t in cell)


def _cells(line: str) -> list[Tokens]:
    line = line.strip().removeprefix("|")
    if line.endswith("|") and not line.endswith("\\|"):
        line = line[:-1]
    return [tokens(cell) for cell in re.split(r"(?<!\\)\|", line)]


class _Object:
    def __init__(self, start: int, ours: bool) -> None:
        self.start = start
        self.ours = ours
        self.named = False
        self.others: list[tuple[int, int]] = []  # objects inside it with a name of their own


def _json_objects(text: str, plan: Tokens) -> list[str]:
    """The source text of every object that is named after the plan, or stored under its name.

    Objects inside it that have another name are left out, such as a region or an upgrade.
    """
    found: list[str] = []
    stack: list[_Object] = []
    word, key = "", ""
    for part in _JSON_PART.finditer(text):
        mark = part[0]
        if mark == ":":
            key = word
        elif mark in "{[":
            stack.append(_Object(part.start(), mark == "{" and _is_plan(key, plan)))
            key = ""
        elif mark in "}]":
            closed = stack.pop()
            if closed.ours:
                start = closed.start
                for other_start, other_end in [*closed.others, (part.end(), 0)]:
                    found.append(text[start:other_start])
                    start = other_end
            if stack and closed.named and not closed.ours:
                stack[-1].others.append((closed.start, part.end()))
            elif stack:
                stack[-1].others += closed.others
            key = ""
        elif mark == ",":
            key = ""
        else:
            word = part[1]
            if key.casefold() in _NAME_KEYS:
                stack[-1].named = True
                stack[-1].ours = stack[-1].ours or _is_plan(word, plan)
    return found


def _is_plan(name: str, plan: Tokens) -> bool:
    return _strip_plan_words(tokens(name)) == plan
