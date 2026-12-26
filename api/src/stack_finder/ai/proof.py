"""Does a quote prove the value? Plain rules with no AI. In doubt, the answer is no.

The question's own words matter here: it must name the feature, and the unit for a number.
"""

import re
from collections.abc import Iterator
from decimal import Decimal
from typing import Any, NamedTuple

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
    r"\b(?:soon|planned|roadmap|add-?ons?|optional|extra|additional|always|contact|request|only|except|unless|some|"
    r"limited|trial|deprecated|n/a)\b|\?|(?:^|\|)\s*(?:[-\u2013\u2014]+|0)\s*(?:\||$)",
    re.I,
)
_EVERY_PLAN = re.compile(r"\b(?:all|every|each|any|both)(?: of (?:our|the))? plans?\b", re.I)
_NOT_EVERY = re.compile(
    r"\bnot\b[^.|]*\b(?:all|every|each|both)\b|\b(?:except|but|only|other than)\b", re.I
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
    seen = _visible(quote)
    around, places = _around(quote, a.plan_name, page)
    if a.plan_name is None:
        if not _EVERY_PLAN.search(around):
            # Then it must hold for each plan, on that plan's own text.
            found: list[Any] = []
            for plan in plans:
                check = check_quote(quote, page, plan)
                one = a.model_copy(update={"plan_name": plan})
                found.append(
                    proves(quote, value, currency, one, page, check.section, plans)
                    if check.ok
                    else None
                )
            return found[0] if found and None not in found else None
        if _NOT_EVERY.search(around) or names_another_plan(around, "", plans):
            return None
    elif not _holds(seen, a.plan_name) and names_another_plan(around, a.plan_name, plans):
        return None  # "$50" alone, from "Pro costs $25, Team costs $50"
    word = value.strip().lower()
    if a.answer == "yes_no":
        return _yes_no(word, a, seen, around, section or "")
    if a.answer == "past_limit":
        said = word in _BEHAVIOR and re.search(_BEHAVIOR[word], seen, re.I)
        return word if said and _past_limit(around) == {word} else None
    if not re.fullmatch(r"\d+(\.\d+)?", word):
        return None
    if a.answer == "number":
        return _number(Decimal(word), a, seen, around or seen, places)
    return _money(Decimal(word), currency or "", a, seen, around or seen, places, page)


def names_another_plan(quote: str, plan: str, plans: set[str]) -> bool:
    """ "Pro costs $25 and Team costs $599" proves nothing about Pro. "Scale to zero" is fine."""
    names = "|".join(re.escape(n) for n in sorted((plans | {plan}) - {""}, key=len, reverse=True))
    after = r"plan|tier|is|has|costs?|includes?|gets?|adds?|offers?|starts?"
    found = re.findall(rf"(?<!\w)({names})(?!\w)(?=\s*(?:$|[^\w\s]|\d|(?:{after})\b))", quote)
    return any(name != plan for name in found)


# --- The text around a quote --------------------------------------------------


def _visible(markdown: str) -> str:
    """What a person sees, on one line, with "|" between cells. Link addresses are gone."""
    return " ".join(re.sub(r"[*`#~\\]", " ", plain(markdown)).split())


class _Place(NamedTuple):
    """A cell or part of a sentence, and what else says what it is about, nearest first."""

    text: str
    about: list[str]


def _around(quote: str, plan: str | None, page: Page) -> tuple[str, list[_Place]]:
    """The whole cells, sentences or paragraphs that hold the quote: "Backups" may be cut from
    "Backups are not included". Empty when no single one holds each part of the quote."""
    if len(page.sections) == 1 and is_json(page.sections[0].text):
        return _visible(quote), [_Place(_visible(quote), [])]
    parts = [part for part in quote.split("|") if tokens(part)]
    found: list[str] = []
    places: list[_Place] = []
    for section in page.sections:
        for lead, cells in _blocks(section.text):
            held = [[c for c in cells if _holds(c.text, part)] for part in parts]
            if not all(held) and cells and not cells[0].about:
                # "9.99, excl. VAT" only looks like two sentences. Use the whole paragraph.
                cells = [_Place(" ".join(c.text for c in cells), [])]
                held = [[c for c in cells if _holds(c.text, part)] for part in parts]
            if not all(held):
                continue
            row: list[str] = []
            for i, options in enumerate(held):
                for c in options:
                    # Another plan's cell can hold the same words. Keep this plan's.
                    whole = " | ".join([*parts[:i], c.text, *parts[i + 1 :]])
                    if check_quote(whole, page, plan).ok:
                        row.append(c.text)
                        text = _visible(c.text)
                        split = [text] if c.about else _clauses(text)
                        about = [*c.about, *([] if c.about else [f"{lead} {text}"])]
                        about.append(section.heading or "")
                        places += [_Place(x, about) for x in split]
            if row:
                found.append(" | ".join([lead, *row] if lead else row))
    return " | ".join(_visible(f) for f in dict.fromkeys(found)), places


def _clauses(text: str) -> list[str]:
    return re.split(r",(?!\d)|[;()]|\b(?:but|and|while|or|plus)\b", text)


def _holds(text: str, part: str) -> bool:
    have, want = tokens(text), tokens(part)
    return any(have[i : i + len(want)] == want for i in range(len(have) - len(want) + 1))


def _blocks(text: str) -> Iterator[tuple[str, list[_Place]]]:
    """Each table row as its cells, and each paragraph or bullet as its sentences. A bullet also
    gets the line that leads into its list, such as "Pro does not include:"."""
    lead = ""
    lines: list[str] = []
    header: list[str] | None = None

    def paragraph() -> Iterator[tuple[str, list[_Place]]]:
        nonlocal lead
        if not lines:
            return
        bullet = re.match(r"\s*(?:[-+*\u2022]|\d+[.)])\s", lines[0])
        whole = " ".join(lines)
        lines.clear()
        yield lead if bullet else "", [_Place(x, []) for x in re.split(r"(?<=[.!?])\s+", whole)]
        if not bullet:
            lead = whole if whole.rstrip(" *").endswith(":") else ""

    for line in text.splitlines():
        table = "|" in line
        if table or not line.strip() or re.match(r"\s*(?:#|[-+*\u2022>]\s|\d+[.)]\s)", line):
            yield from paragraph()
        if table:
            row = line.strip().removeprefix("|").removesuffix("|").split("|")
            header = header or row
            # Its column's title, then its row's label.
            titles = [*header, *[""] * len(row)]
            yield (
                "",
                [_Place(c, [f"{titles[i]} {row[0]}"]) for i, c in enumerate(row) if c.strip()],
            )
            continue
        header = None
        if line.lstrip().startswith("#"):
            lead = ""
        elif line.strip():
            lines.append(line)
    yield from paragraph()


# --- Yes or no, and what happens past a limit ----------------------------------


# Vendors' other words for the three things most plans limit.
_SAME = {"ram": "memory", "egres": "transfer", "bandwidth": "transfer"}
_SAME |= {"disk": "storag", "ssd": "storag", "nvme": "storag"}
_THINGS = {"memory", "transfer", "storag"}


def _stem(word: str) -> str:
    return re.sub(r"(?:ing|ed|es|e|s)$", "", word) if len(word) > 3 else word


def _stems(text: str) -> set[str]:
    return {_SAME.get(s, s) for t in tokens(text) if t.isalpha() for s in [_stem(t)]}


_PRICE_WORDS = _stems(
    "price pricing priced cost fee charge pay month monthly year yearly annual base"
)
_ASKING = _PRICE_WORDS | _stems(
    "are is was be does do can will has have had what which how much many the a an and or of for "
    "in on to it its this that there with per at any every all each plan tier include included "
    "by extra additional active available support supported offer offered provide get come "
    "allow use you your usd eur gbp"
)


def _topic(a: FactAsk) -> set[str]:
    """The words that say what is asked about: "Are daily backups included?" is daily, backup."""
    units = {w for w in re.findall(_UNIT, a.question) if _measure(_unit(w))}
    return _stems(a.question) - _ASKING - _stems(a.plan_name or "") - _stems(" ".join(units))


def _mentions(text: str, topic: set[str]) -> bool:
    return bool(topic) and 2 * len(topic & _stems(text)) >= len(topic)


def _is_about(place: _Place, topic: set[str]) -> bool:
    """In "2 GB RAM, 50 GB disk", 50 GB is not memory. A bare "512 MB" is what its column says."""
    for text in (place.text, *place.about):
        if not topic or _mentions(text, topic):
            return True
        if _stems(text) & _THINGS - topic:
            return False
    return False


def _yes_no(word: str, a: FactAsk, quote: str, around: str, section: str) -> bool | None:
    topic = _topic(a)
    text = _NO_CHARGE.sub(" ", around)
    if not around or not topic or not topic <= _stems(quote) or _MAYBE.search(text):
        return None
    if re.search(r"\binclud", a.question, re.I) and _charges(text):
        return None  # sold on top is not included
    if word == "yes":
        if around.startswith('"') and "true" not in tokens(around):  # a JSON field
            return None
        return None if _NO.search(text) or _NO.search(section) else True
    if word == "no" and any(_denies(clause, topic) for clause in _clauses(text)):
        return False
    return None


_DENIED = re.compile(
    r"(?:\bnot|n['\u2019]t|\bcannot|\bnever)\s+(?:\w+\s+)?"
    r"(?:includ|availab|support|offer|provid|allow|come)\w*"
    r"|\b(?:unavailable|unsupported|excluded|excludes|excluding|lacks?)\b"
    r"|[|:]\s*(?:no|none|false)\s*(?:\||$)|[\u2717\u2718\u274c\u2715]",
    re.I,
)


def _denies(clause: str, topic: set[str]) -> bool:
    """ "Backups are included with no retention limit" does not deny backups."""
    if not topic <= _stems(clause):
        return False
    after = re.findall(r"\b(?:no|without)\s+(\w+(?:\s+\w+)?)", clause, re.I)
    return bool(_DENIED.search(clause)) or any(topic & _stems(words) for words in after)


_LIMIT = (
    r"\b(?:limits?|quotas?|allowances?|exceed\w*|exceeds?|over|beyond|past|additional|extra|then|"
)
_LIMIT += r"after (?:that|the|your|you)|above|runs? out|used up|uses? up|reach(?:es|ed)?|hits?)\b"
_BEHAVIOR = {
    "pause": r"\b(?:paus|suspend)\w*",
    "cutoff": r"\b(?:refus|reject|block|stop|disabl|den(?:y|ied)|cut[- ]?off)\w*"
    r"|\bhard (?:limit|cap)\b|\b(?:must|need to|required to) upgrade\b",
    "pay_as_you_go": r"\bpay[- ]as[- ]you[- ]go\b|"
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
_NAMES |= {"percent": "%", "percentage": "%"}
_NAMES |= dict.fromkeys(["vcpu", "cpu", "core", "vcore", "processor"], "cpu")
_TIMES = "second|minute|hour|day|week|month|year"
_MEASURES = {*_POWER, *_TIMES.split("|"), "cpu", "bit", "%"}
# "GB-hours", "CU-hours" and "GB/s" are units of their own, not GB or hours.
_UNIT = (
    r"(?:(?:[KMGT]i?B|CU|v?CPU|core|compute units?)[\s-]?(?:hours?|hrs?)\b"
    r"|[KMGT]i?[Bb]/s|[A-Za-z]+|%)"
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


def _asked(a: FactAsk) -> str:
    """The question without "(for 1 GiB)" at its end, where the size is only a plan's name."""
    return re.sub(r"\s*\(for .*\)$", "", a.question)


def _number(
    value: Decimal, a: FactAsk, quote: str, around: str, places: list[_Place]
) -> Decimal | None:
    """The number asked for, in the unit asked for. 10 GiB of disk is 10.73741824 GB."""
    # "per month" is how often, not the unit asked for.
    asked = re.sub(
        rf"(?:\b(?:per|an?|each|every)\s+|/\s*)(?:{_TIMES})\b", " ", _asked(a), flags=re.I
    )
    wanted = {u: None for w in re.findall(_UNIT, asked) if _measure(u := _unit(w))}.keys()
    named = {_unit(w) for w in re.findall(_UNIT, quote)}
    topic = _topic(a)
    in_quote, on_page = _quantities(quote), _quantities(around)
    for n, unit in in_quote:
        if (n, unit) not in on_page:  # the quote cut "5 million" to "5"
            continue
        if _measure(unit):
            proven = next(
                (x for to in wanted if (x := _converted(value, n, unit, to, topic)) is not None),
                None,
            )
        elif len(in_quote) == 1 or (not wanted and _stem(unit) in topic):
            known = bool(wanted & named) if wanted else bool(topic)
            proven = value if value == n and known else None
        else:
            proven = None
        if proven is not None and any(
            (n, unit) in _quantities(p.text) and _is_about(p, topic) for p in places
        ):
            return proven
    return None


def _bytes(unit: str) -> Decimal:
    return Decimal(1024 if unit.endswith("ib") else 1000) ** _POWER[unit]


def _converted(value: Decimal, n: Decimal, unit: str, to: str, topic: set[str]) -> Decimal | None:
    """`n` of `unit` in `to`, when that is what `value` says. Only bytes convert.

    Memory is sold in powers of 1024 under either name, so there a GiB and a GB are the same.
    For anything else the page's unit decides, also when `value` mixed 1000 and 1024 up.
    """
    if unit == to:
        return n if value == n else None
    if unit not in _POWER or to not in _POWER:
        return None
    steps = _POWER[unit] - _POWER[to]
    sizes = (1024,) if unit[1:] == to[1:] == "ib" else (1000, 1024)
    loose = value in {n * Decimal(size) ** steps for size in sizes}
    if "memory" in topic:
        return value if loose else None
    exact = n * _bytes(unit) / _bytes(to)
    return exact if loose or value in (exact, round(exact, 2)) else None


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
    rf"|(?P<cents>{_NUMBER})\s?\u00a2"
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
    found: list[tuple[Decimal | None, str | None]] = []
    for m in _CHARGE.finditer(text):
        if m["cents"]:
            cents = _read(m["cents"])
            found.append((None if cents is None else cents / 100, "USD"))
            continue
        marks = " ".join(filter(None, (m["before"], m["after"], m["only"])))
        found.append((None if m["big"] else _read(m["a"] or m["b"]), _currency(marks)))
    return found


_PERIOD = re.compile(
    r"\s*(?:/|per\b|an?\b|each\b)?\s*(hour|hr|day|dai|week|month|mo\b|year|yr|annu)", re.I
)
_BARE_AMOUNT = re.compile(rf"({_NUMBER})\s*(?=$|/|per\b)")
_BARE_PERIOD = re.compile(
    r"(?:\s*(?:/|per\b)\s*(?:user|seat|person)\b)?" + _PERIOD.pattern + r"\w*", re.I
)
_OR_AMOUNT = re.compile(rf"\s*(?:,\s*)?\bor\s+({_NUMBER})", re.I)
_CELL_END = re.compile(r"\s*(?:\||$)")
_PER = re.compile(
    rf"\s*(?:/|\b(?:per|an?|each|every)\b)[\s-]*(?:additional\s+|extra\s+)?"
    rf"(?:({_NUMBER})[\s-]*)?([A-Za-z]+)",
    re.I,
)
_PERIODS = {"hr": "hour", "dai": "day", "mo": "month", "yr": "year", "annu": "year"}


def _periods(text: str) -> set[str]:
    found: list[str] = re.findall(r"\b(hour|hr|day|dai|week|month|mo\b|year|yr|annu)", text.lower())
    return {_PERIODS.get(p, p) for p in found}


def _wrong_period(charge: tuple[Decimal, str], question: str, around: str) -> bool:
    """ "$240/year" is not a monthly price."""
    asked = _periods(question)
    for m in _CHARGE.finditer(around):
        after = _PERIOD.match(around, m.end())
        if asked and after and charge in _charges(m[0]) and not _periods(after[1]) & asked:
            return True
    return False


def _bare_period_ok(quote: str, number: str, a: FactAsk, page: Page) -> bool:
    # Preserve the old fallback for plain amounts without a stated period.
    # An underscore-wrapped amount needs affirmative evidence of the rate.
    plain_amount = bool(_BARE_AMOUNT.search(quote))
    asked = _periods(a.question)
    if not asked:
        return plain_amount
    quote = quote.replace("_", " ")  # underscores separate tokens in check_quote
    suffix = _BARE_PERIOD.match(quote, quote.index(number) + len(number))
    if suffix:
        return bool(_periods(suffix[1]) & asked)

    # A shortened quote can omit the period and the table separators. Recheck
    # each extension under this plan so a support fee or another plan cannot
    # supply the period. An explicit suffix above picks just one alternative.
    matching: set[str] = set()
    conflicting: set[str] = set()
    for section in page.sections:
        text = _visible(section.text).replace("_", " ")
        for m in re.finditer(_NUMBER, text):
            if m[0] != number or not (period := _BARE_PERIOD.match(text, m.end())):
                continue
            if not _periods(period[1]) & asked:
                conflicting.add(period[0])
            elif not plain_amount and _CELL_END.match(text, period.end()):
                matching.add(period[0])
            other = _OR_AMOUNT.match(text, period.end())
            if (
                other
                and _read(other[1]) == _read(number)
                and (alternative := _BARE_PERIOD.match(text, other.end()))
                and not _periods(alternative[1]) & asked
            ):
                conflicting.add(text[m.end() : alternative.end()])

    def belongs(endings: set[str]) -> bool:
        return any(check_quote(f"{quote} {ending}", page, a.plan_name).ok for ending in endings)

    return not belongs(conflicting) and (plain_amount or belongs(matching))


def _wrong_size(charge: tuple[Decimal, str], question: str, place: _Place) -> bool:
    """ "$0.02 per GiB" and "$2 per 100 GB" are not prices per GB. A question that names no size
    means GB.

    The size right after the price decides, then one beside it, then its column or sentence."""
    named = {u for w in re.findall(_UNIT, question) if (u := _unit(w)) in _POWER} or {"gb"}
    asked = {(Decimal(1), u) for u in named} | set(_quantities(question))
    after = [
        m[0]
        for c in _CHARGE.finditer(place.text)
        if charge in _charges(c[0]) and (m := _PER.match(place.text, c.end()))
    ]
    for text in (*after, place.text, *place.about):
        if sizes := {
            (_read(n or "1"), u) for n, w in _PER.findall(text) if (u := _unit(w)) in _POWER
        }:
            return not sizes <= asked
    return False


def _money(
    amount: Decimal,
    currency: str,
    a: FactAsk,
    quote: str,
    around: str,
    places: list[_Place],
    page: Page,
) -> Money | None:
    charge = (amount, currency)
    charges = _charges(quote)
    if amount == 0 and re.search(r"\btrial\b", around, re.I):
        return None
    topic, asked = _topic(a), _asked(a)
    proven = (
        charge in charges
        and any(
            charge in _charges(p.text) and _is_about(p, topic) and not _wrong_size(charge, asked, p)
            for p in places
        )
        and not _wrong_period(charge, a.question, around)
    )
    if not charges:
        # "Price (USD) | 25": one bare number, and the quote itself names the currency.
        bare = _BARE_AMOUNT.findall(quote.replace("_", " "))
        proven = (
            len(re.findall(_NUMBER, quote)) == len(bare) == 1
            and _read(bare[0]) == amount
            and _currency(quote) == currency
            and _bare_period_ok(quote, bare[0], a, page)
            and (not topic or _mentions(quote, topic))
            and not _wrong_size(charge, asked, _Place(_visible(quote), []))
            and not any(_wrong_size(charge, asked, p) for p in places if bare[0] in p.text)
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
    if not topic:
        return _stems(text) <= _JUST_FREE | _stems(a.plan_name or "")
    # "Backups are free, storage is billed" says nothing free about storage.
    return _mentions(quote, topic) and any(
        _FREE.search(clause) and _mentions(clause, topic) for clause in _clauses(text)
    )


def _uses(page: Page, currency: str) -> bool:
    return any(c == currency for s in page.sections for _, c in _charges(_visible(s.text)))
