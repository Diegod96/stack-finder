"""Does a quote prove the value? Plain rules with no AI. In doubt, the answer is no.

The question's own words matter here: it must name the feature, and the unit for a number.
"""

import re
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

from ..reader import check_quote, is_json, plain, tokens
from ..shapes import FactAsk, Money, Page

_NUMBER = r"\d+(?:[.,]\d+)*+"
_BIG = {"k": 10**3, "thousand": 10**3, "m": 10**6, "million": 10**6, "b": 10**9, "billion": 10**9}

_NO_CHARGE = re.compile(r"\bno (?:extra |additional )?(?:charge|cost|fee)s?\b", re.I)
_NO = re.compile(
    r"\b(?:no|not|none|never|without|cannot|excluded|excludes|excluding|lacks?|unavailable|"
    r"unsupported|false|null)\b|n['\u2019]t\b|[\u2717\u2718\u274c\u2715]",
    re.I,
)
# Neither a clear yes nor a clear no.
_MAYBE = re.compile(
    r"\b(?:soon|planned|roadmap|add-?ons?|optional|extra|contact|request|only|except|unless|some|"
    r"limited|trial|deprecated|n/a)\b|\?|(?:^|\|)\s*(?:[-\u2013\u2014]+|0)\s*(?:\||$)",
    re.I,
)
_EVERY_PLAN = re.compile(r"\b(?:all|every|each|any|both)(?: of (?:our|the))? plans?\b", re.I)
_NOT_EVERY = re.compile(
    r"\bnot\b[^.|]*\b(?:all|every|each|both)\b|\b(?:except|but|other than)\b", re.I
)


def proves(
    quote: str,
    value: str,
    currency: str | None,
    a: FactAsk,
    page: Page,
    section: str | None,
    plans: set[str],
) -> Any:
    """The value if the quote proves it, else None. The quote has passed `check_quote`."""
    seen, around = _visible(quote), _around(quote, a.plan_name, page)
    if a.plan_name is None and not _for_every_plan(quote, around or seen, page, plans):
        return None
    word = value.strip().lower()
    if a.answer == "yes_no":
        return _yes_no(word, a, seen, around, section or "")
    if a.answer == "past_limit":
        said = word in _BEHAVIOR and re.search(_BEHAVIOR[word], seen, re.I)
        return word if said and _past_limit(around) == {word} else None
    if not re.fullmatch(r"\d+(\.\d+)?", word):
        return None
    if a.answer == "number":
        return _number(Decimal(word), a.question, seen, around or seen)
    return _money(Decimal(word), currency or "", a, seen, around or seen, page)


# --- The text around a quote --------------------------------------------------


def _visible(markdown: str) -> str:
    """What a person sees, on one line, with "|" between cells. Link addresses are gone."""
    return " ".join(re.sub(r"[*`#~\\]", " ", plain(markdown)).split())


def _around(quote: str, plan: str | None, page: Page) -> str:
    """The whole cells or sentences that hold the quote: "Backups" may be cut from "Backups are
    not included". Empty when the quote is not inside one cell or sentence for each part."""
    if len(page.sections) == 1 and is_json(page.sections[0].text):
        return _visible(quote)
    parts = [part for part in quote.split("|") if tokens(part)]
    found: list[str] = []
    for section in page.sections:
        for lead, cells in _blocks(section.text):
            held = [[c for c in cells if _holds(c, part)] for part in parts]
            if not all(held):
                continue
            row: list[str] = []
            for i, options in enumerate(held):
                # Another plan's cell can hold the same words. Keep those that are this plan's.
                wholes = [" | ".join([*parts[:i], c, *parts[i + 1 :]]) for c in options]
                row += [
                    c
                    for c, whole in zip(options, wholes, strict=True)
                    if check_quote(whole, page, plan).ok
                ]
            if row:
                found.append(" | ".join([lead, *row] if lead else row))
    return " | ".join(_visible(f) for f in dict.fromkeys(found))


def _holds(text: str, part: str) -> bool:
    have, want = tokens(text), tokens(part)
    return any(have[i : i + len(want)] == want for i in range(len(have) - len(want) + 1))


def _blocks(text: str) -> Iterator[tuple[str, list[str]]]:
    """Each table row as its cells, and each paragraph or bullet as its sentences. A bullet also
    gets the line that leads into its list, such as "Pro does not include:"."""
    lead = ""
    lines: list[str] = []

    def paragraph() -> Iterator[tuple[str, list[str]]]:
        nonlocal lead
        if not lines:
            return
        bullet = re.match(r"\s*(?:[-+*\u2022]|\d+[.)])\s", lines[0])
        whole = " ".join(lines)
        lines.clear()
        yield lead if bullet else "", re.split(r"(?<=[.!?])\s+", whole)
        if not bullet:
            lead = whole if whole.rstrip(" *").endswith(":") else ""

    for line in text.splitlines():
        table = "|" in line
        if table or not line.strip() or re.match(r"\s*(?:#|[-+*\u2022>]\s|\d+[.)]\s)", line):
            yield from paragraph()
        if table:
            yield "", [cell for cell in line.split("|") if cell.strip()]
        elif line.lstrip().startswith("#"):
            lead = ""
        elif line.strip():
            lines.append(line)
    yield from paragraph()


def _for_every_plan(quote: str, around: str, page: Page, plans: set[str]) -> bool:
    if _EVERY_PLAN.search(around):
        return not _NOT_EVERY.search(around)
    return bool(plans) and all(check_quote(quote, page, plan).ok for plan in plans)


# --- Yes or no, and what happens past a limit ----------------------------------


def _stem(word: str) -> str:
    return re.sub(r"(?:ing|ed|es|e|s)$", "", word) if len(word) > 3 else word


def _stems(text: str) -> set[str]:
    return {_stem(t) for t in tokens(text) if t.isalpha()}


_PRICE_WORDS = _stems(
    "price pricing priced cost fee charge pay month monthly year yearly annual base"
)
_ASKING = _PRICE_WORDS | _stems(
    "are is was be does do can will has have had what which how much many the a an and or of for "
    "in on to it its this that there with per at any every all each plan tier include included "
    "available support supported offer offered provide get come allow use you your usd eur gbp"
)


def _topic(a: FactAsk) -> set[str]:
    """The words that say what is asked about: "Are daily backups included?" is daily, backup."""
    return _stems(a.question) - _ASKING - _stems(a.plan_name or "")


def _mentions(text: str, topic: set[str]) -> bool:
    return bool(topic) and 2 * len(topic & _stems(text)) >= len(topic)


def _yes_no(word: str, a: FactAsk, quote: str, around: str, section: str) -> bool | None:
    topic = _topic(a)
    text = _NO_CHARGE.sub(" ", around)
    if not around or not _mentions(quote, topic) or _MAYBE.search(text):
        return None
    if word == "yes":
        if around.startswith('"') and "true" not in tokens(around):  # a JSON field
            return None
        return None if _NO.search(text) or _NO.search(section) else True
    if word == "no" and not re.search(r"\bnot (?:just|limited)\b", text, re.I):
        clauses = re.split(r"[,;]|\b(?:but|and|while)\b", text)
        if any(_NO.search(c) and _mentions(c, topic) for c in clauses):
            return False
    return None


_LIMIT = (
    r"\b(?:limits?|quotas?|allowances?|exceed\w*|exceeds?|over|beyond|past|additional|extra|then|"
)
_LIMIT += r"after (?:that|the|your|you)|above|runs? out|used up|uses? up|reach(?:es|ed)?|hits?)\b"
_BEHAVIOR = {
    "pause": r"\b(?:paus|suspend)\w*",
    "cutoff": r"\b(?:refus|reject|block|stop|disabl|den(?:y|ied)|cut[- ]?off)\w*"
    r"|\bhard (?:limit|cap)\b|\b(?:must|need to|required to) upgrade\b",
    "pay_as_you_go": r"\bpay[- ]as[- ]you[- ]go\b|\boverages?\b|"
    r"\b(?:charged|billed)\b|[$\u20ac\u00a3]\s*\d",
}


def _past_limit(text: str) -> set[str]:
    """What the text says happens past a limit. Empty if it is not clearly about a limit."""
    clear = re.search(rf"{_LIMIT}|\boverages?\b|\bpay[- ]as[- ]you[- ]go\b", text, re.I)
    if not clear or _NO.search(text) or re.search(r"\b(?:trial|inactiv\w*|idle)\b|\?", text, re.I):
        return set()
    return {name for name, words in _BEHAVIOR.items() if re.search(words, text, re.I)}


# --- Numbers with units --------------------------------------------------------

_POWER = {f"{letter}{i}b": n for n, letter in enumerate("kmgtp", 1) for i in ("", "i")}
_NAMES = {"kilobyte": "kb", "megabyte": "mb", "gigabyte": "gb", "terabyte": "tb", "petabyte": "pb"}
_NAMES |= {"sec": "second", "min": "minute", "hr": "hour"}
_NAMES |= dict.fromkeys(["vcpu", "cpu", "core", "vcore", "processor"], "cpu")
_TIMES = "second|minute|hour|day|week|month|year"
_MEASURES = {*_POWER, *_TIMES.split("|"), "cpu", "bit"}
# "GB-hours", "CU-hours" and "GB/s" are units of their own, not GB or hours.
_UNIT = (
    r"(?:(?:[KMGT]i?B|CU|v?CPU|core|compute units?)[\s-]?(?:hours?|hrs?)\b"
    r"|[KMGT]i?[Bb]/s|[A-Za-z]+)"
)
_QUANTITY = re.compile(
    rf"(?<![\d.,/])(?:(\d+)\s*/\s*(\d+)|({_NUMBER})(?:\s*([kKmMB]|thousand|million|billion)\b)?)"
    rf"(?:[\s-]*(?:(?:shared|dedicated|virtual)\s+)?({_UNIT}))?"
)


def _unit(word: str) -> str:
    if re.fullmatch(r"[KMGTP]b", word):
        return "bit"
    word = word.lower()
    if re.search(r"/s$|.[\s-]?(?:hours?|hrs?)$", word):
        return re.sub(r"[\s-]?(?:hours?|hrs?)$", "-hour", word)
    word = word if word in _POWER else word.removesuffix("s")
    return _NAMES.get(word, word)


def _measure(unit: str) -> bool:
    return unit in _MEASURES or unit.endswith(("-hour", "/s"))


def _read(number: str) -> Decimal | None:
    """ "1,500" is 1500. "5,49" is 5.49."""
    if re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", number):
        return Decimal(number.replace(",", ""))
    if re.fullmatch(r"(\d{1,3}(\.\d{3})+|\d+),\d{1,2}", number):
        return Decimal(number.replace(".", "").replace(",", "."))
    return Decimal(number) if re.fullmatch(r"\d+(\.\d+)?", number) else None


def _quantities(text: str) -> list[tuple[Decimal, str]]:
    """Every number that is not a price, with the unit or word right after it."""
    found: list[tuple[Decimal, str]] = []
    for top, bottom, number, big, unit in _QUANTITY.findall(_CHARGE.sub(" ; ", text)):
        if top:
            n = Decimal(top) / Decimal(bottom) if int(bottom) else None
        else:
            n = _read(number)
        if n is not None:
            found.append((n * _BIG.get(big.lower(), 1), _unit(unit)))
    return found


def _number(value: Decimal, question: str, quote: str, around: str) -> Decimal | None:
    # "per month" is how often, not the unit asked for.
    asked = re.sub(
        rf"(?:\b(?:per|an?|each|every)\s+|/\s*)(?:{_TIMES})\b", " ", question, flags=re.I
    )
    wanted = {u for w in re.findall(_UNIT, asked) if _measure(u := _unit(w))}
    named = {_unit(w) for w in re.findall(_UNIT, quote)}
    topic = _stems(question) - _ASKING
    in_quote, on_page = _quantities(quote), _quantities(around)
    for n, unit in in_quote:
        if (n, unit) not in on_page:  # the quote cut "5 million" to "5"
            continue
        if _measure(unit):
            proven = any(value in _converted(n, unit, to) for to in wanted)
        elif len(in_quote) == 1 or _stem(unit) in topic:
            proven = value == n and (bool(wanted & named) if wanted else _mentions(quote, topic))
        else:
            proven = False
        if proven:
            return value
    return None


def _converted(n: Decimal, unit: str, to: str) -> set[Decimal]:
    """Bytes convert, by 1000 or 1024. Nothing else does."""
    if unit == to:
        return {n}
    if unit in _POWER and to in _POWER:
        steps = _POWER[unit] - _POWER[to]
        return {n * Decimal(1000) ** steps, n * Decimal(1024) ** steps}
    return set()


# --- Money ---------------------------------------------------------------------

_SYMBOLS = {"$": "USD", "US$": "USD", "CA$": "CAD", "C$": "CAD", "A$": "AUD", "AU$": "AUD"}
_SYMBOLS |= {"\u20ac": "EUR", "\u00a3": "GBP", "\u20b9": "INR"}
_CODE = (
    r"\b(?:USD|EUR|GBP|CAD|AUD|NZD|SGD|HKD|CHF|JPY|CNY|INR|BRL|MXN|SEK|NOK|DKK|PLN|CZK|KRW|ZAR)\b"
)
_SYMBOL = r"(?:\b[A-Z]{1,2})?\$|[\u20ac\u00a3\u00a5\u20b9]"
_CHARGE = re.compile(
    rf"(?P<before>(?:{_CODE}\s*)?(?:{_SYMBOL})|{_CODE})\s*(?P<a>{_NUMBER})"
    rf"(?P<big>\s*(?:[kKmMB]|thousand|million|billion)\b)?(?P<after>\s*{_CODE}(?!\s*\d))?"
    rf"|(?P<b>{_NUMBER})\s*(?P<only>{_CODE}|[\u20ac\u00a3](?!\s*\d))"
)
_FREE = re.compile(r"\b(?:free|included|unlimited)\b", re.I)
_JUST_FREE = _PRICE_WORDS | _stems("free forever always plan tier is the per for no")


def _currency(marks: str) -> str | None:
    """ "$" is US dollars unless a code beside it says otherwise."""
    codes = set(re.findall(_CODE, marks))
    found = codes or {_SYMBOLS.get(s) for s in re.findall(_SYMBOL, marks)}
    return found.pop() if len(found) == 1 else None


def _charges(text: str) -> list[tuple[Decimal | None, str | None]]:
    """Each amount with the currency written beside it."""
    return [
        (
            None if m["big"] else _read(m["a"] or m["b"]),
            _currency(" ".join(filter(None, (m["before"], m["after"], m["only"])))),
        )
        for m in _CHARGE.finditer(text)
    ]


def _money(
    amount: Decimal, currency: str, a: FactAsk, quote: str, around: str, page: Page
) -> Money | None:
    charge = (amount, currency)
    charges = _charges(quote)
    if amount == 0 and re.search(r"\btrial\b", around, re.I):
        return None
    proven = charge in charges and charge in _charges(around)
    if not charges:
        # "Price (USD) | 25": one bare number, and the quote itself names the currency.
        bare = re.findall(rf"({_NUMBER})\s*(?=$|/|per\b)", quote)
        proven = (
            len(re.findall(_NUMBER, quote)) == len(bare) == 1
            and _read(bare[0]) == amount
            and _currency(quote) == currency
        ) or (amount == 0 and _is_free(a, quote, around) and _uses(page, currency))
    if not proven:
        return None
    return Money(amount=amount, currency=currency, usd=amount if currency == "USD" else None)


def _is_free(a: FactAsk, quote: str, around: str) -> bool:
    """ "Transfer | Unlimited" makes transfer free. "100 GB included" is an allowance."""
    text = _NO_CHARGE.sub("free", around)
    if not _FREE.search(text) or re.search(r"\d", text) or _NO.search(text) or _MAYBE.search(text):
        return False
    topic = _topic(a)
    return (
        _mentions(quote, topic) if topic else _stems(text) <= _JUST_FREE | _stems(a.plan_name or "")
    )


def _uses(page: Page, currency: str) -> bool:
    return any(c == currency for s in page.sections for _, c in _charges(_visible(s.text)))
