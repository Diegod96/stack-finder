"""Reads one fact again from a page that changed, without AI."""

import re
from collections.abc import Iterator
from decimal import Decimal
from hashlib import sha256
from typing import NamedTuple

from ..reader import check_quote, plain, quote_locations, tokens
from ..shapes import AnyFact, Evidence, MoneyFact, Page, Section
from .vendors import Rates, money

_NUMBER = r"\d+(?:,\d{3})*(?:\.\d+)?"
# A price is a number after a currency sign, or after a price field in JSON.
_PRICE = re.compile(
    rf'(?P<mark>[$€£]\s?|"(?:hourly|monthly|monthly_cost|hourly_cost)"\s*:\s*)(?P<n>{_NUMBER})'
)
_SIGNS = {"$": "USD", "€": "EUR", "£": "GBP", "₹": "INR"}
_DOLLARS = {
    "us": "USD",
    "ca": "CAD",
    "c": "CAD",
    "a": "AUD",
    "au": "AUD",
    "nz": "NZD",
    "hk": "HKD",
    "sg": "SGD",
}
_CODES = set(
    "usd eur gbp cad aud nzd sgd hkd chf jpy cny inr brl mxn sek nok dkk pln czk krw zar".split()
)
_FIELDS = {'" monthly " :', '" hourly " :', '" monthly cost " :', '" hourly cost " :'}
_JSON_STRING = re.compile(r'"(?:[^"\\]|\\.)*"')
_JSON_CURRENCY = re.compile(r'" currency(?: ?code)? " : " ([a-z]{3}) "')
_QUANTITY_UNIT = re.compile(
    r"[kmgtp]?i?b|v?cpus?|v?cores?|gpus?|seats?|users?|requests?|projects?|instances?|"
    r"nodes?|units?|credits?|hours?|days?|months?|years?|%"
)
_WORD = re.compile(r"\w+|[^\w\s]")
_NOT_TEXT = re.compile(r"[*`|#~\\]|^\s*[-+•]\s+|^[\s|:-]+$", re.MULTILINE)
_LINK = re.compile(r"!?\[([^\[\]]*)\]\([^()\s]*\)")


class _Part(NamedTuple):
    text: str
    is_price: bool


def fingerprint(page: Page, headings: set[str | None]) -> str:
    """Of the sections our facts come from. Of the whole page when one of them is gone."""
    ours = [s for s in page.sections if s.heading in headings]
    if {s.heading for s in ours} != headings:
        ours = page.sections
    text = "\n".join(" ".join(s.text.split()) for s in ours)
    return sha256(text.encode()).hexdigest()


def still_there(fact: AnyFact, pages: dict[str, Page], under: str | None) -> AnyFact | None:
    """The same fact with today's date, or None when one of its quotes is gone."""
    evidence: list[Evidence] = []
    for old in fact.evidence:
        if page := pages.get(old.url):
            found = check_quote(old.quote, where_it_was(page, old), under)
            if not found.ok:
                return None
            old = Evidence(
                quote=old.quote, url=old.url, section=found.section, checked_at=page.fetched_at
            )
        evidence.append(old)
    return fact.model_copy(update={"evidence": evidence})


def where_it_was(page: Page, old: Evidence) -> Page:
    """Only the old quote's section, when the page still has it. One page can sell two products
    whose plans have the same names."""
    same = [s for s in page.sections if s.heading == old.section]
    return page.model_copy(update={"sections": same}) if same else page


def new_price(
    fact: AnyFact, pages: dict[str, Page], under: str | None, rates: Rates
) -> AnyFact | None:
    """The fact when only prices changed inside its quote. None when that is not clear."""
    if len(fact.evidence) != 1 or not (page := pages.get(fact.evidence[0].url)):
        return None
    old = fact.evidence[0]
    parts = _split(old.quote)
    prices = [p.text for p in parts if p.is_price]
    ours = None
    if isinstance(fact, MoneyFact):
        if fact.value is None:
            return None
        ours_at = [i for i, n in enumerate(prices) if _amount(n) == fact.value.amount]
        if len(ours_at) != 1:
            return None
        ours = ours_at[0]
    if not prices:
        return None

    pattern = re.compile(
        r"\s*".join(
            rf"({_NUMBER})(?![\d.,]*\d)" if p.is_price else _loose(p.text)
            for p in parts
            if p.text.strip()
        )
    )
    found: dict[tuple[str, ...], AnyFact] = {}
    page = where_it_was(page, old)
    for match in (m for s in page.sections for m in pattern.finditer(_plain(s))):
        numbers = iter(match.groups())
        quote = "".join(next(numbers) if p.is_price else p.text for p in parts)
        check = check_quote(quote, page, under)
        if not check.ok:
            continue
        proof = Evidence(
            quote=quote, url=page.url, section=check.section, checked_at=page.fetched_at
        )
        change: dict[str, object] = {"evidence": [proof]}
        if ours is not None and isinstance(fact, MoneyFact) and fact.value:
            amount = _amount(match.groups()[ours])
            change["value"] = money(amount, fact.value.currency, rates)
        found[match.groups()] = fact.model_copy(update=change)
    return next(iter(found.values())) if len(found) == 1 else None


def says(quote: str, amount: Decimal, currency: str) -> bool:
    """Each amount has one set of marks. A bare dollar sign defaults to USD."""
    return next(_quoted_prices(quote, amount, currency), None) is not None


def _quoted_prices(quote: str, amount: Decimal, currency: str) -> Iterator[int]:
    for i, word in enumerate(tokens(quote)):
        if re.fullmatch(_NUMBER, word) and _matches(quote, i, amount, currency):
            yield i


def _matches(text: str, i: int, amount: Decimal, currency: str) -> bool:
    words = tokens(text)
    if i >= len(words) or not re.fullmatch(_NUMBER, words[i]):
        return False
    before, after = words[:i], words[i + 1 :]
    cents = bool(after) and after[0] == "¢"
    if _amount(words[i]) / (100 if cents else 1) != amount:
        return False
    marks: set[str] = set()
    sign = before[-1] if before and before[-1] in _SIGNS else None
    if sign:
        before = before[:-1]
        if sign == "$" and before and before[-1] in _DOLLARS:
            # Tokens fold case and whitespace. Only an attached prefix like A$ counts.
            prefix = before[-1]
            left = plain(text).split("$")[before.count("$")]
            if left.rstrip("*_`~\\").endswith(prefix.upper()):
                marks.add(_DOLLARS[prefix])
                before = before[:-1]
        elif sign != "$":
            marks.add(_SIGNS[sign])
    # In "$30 CAD 8 GB", CAD belongs to the price, not the capacity.
    if before and before[-1] in _CODES and (sign or not _quantity(words, i)):
        marks.add(before[-1].upper())
    if cents:
        after = after[1:]
    suffix = next(iter(after), "")
    if suffix in _CODES and (len(after) == 1 or not after[1][0].isdigit() or _quantity(after, 1)):
        marks.add(suffix.upper())
    field = any(" ".join(before[-5:]).endswith(key) for key in _FIELDS)
    if not (marks or sign or cents or field):
        return False
    if "currency" in words or "currencycode" in words:
        marks.update(_object_currencies(text, i))
    return (marks or {"USD"}) == {currency}


def _quantity(words: tuple[str, ...], i: int) -> bool:
    return i + 1 < len(words) and bool(_QUANTITY_UNIT.fullmatch(words[i + 1]))


def _object_currencies(text: str, price: int) -> set[str]:
    """The price's direct object only. A quote can start inside that object."""
    # Keep token indices stable without treating braces in descriptions as structure.
    words = tokens(_JSON_STRING.sub(lambda m: m[0].replace("{", "(").replace("}", ")"), text))
    stack: list[set[str]] = [set()]
    owner = stack[0]
    for i, word in enumerate(words):
        if i == price:
            owner = stack[-1]
        if word == "{":
            stack.append(set())
        elif word == "}":
            if stack.pop() is owner and i > price:
                break
            if not stack:
                stack.append(set())
        elif word in {"currency", "currencycode"}:
            for size in (7, 8):
                code = _JSON_CURRENCY.fullmatch(" ".join(words[i - 1 : i - 1 + size]))
                if code:
                    stack[-1].add(code[1].upper())
    return owner


def source_says(quote: str, amount: Decimal, currency: str, page: Page, under: str | None) -> bool:
    """Every occurrence of the selected quoted price must agree in its original context."""
    for offset in _quoted_prices(quote, amount, currency):
        found = False
        for text, i in quote_locations(quote, page, under, offset):
            if not _matches(text, i, amount, currency):
                break
            found = True
        else:
            if found:
                return True
    return False


def _amount(number: str) -> Decimal:
    return Decimal(number.replace(",", ""))


def _split(quote: str) -> list[_Part]:
    parts: list[_Part] = []
    at = 0
    for match in _PRICE.finditer(quote):
        parts += [_Part(quote[at : match.start("n")], False), _Part(match["n"], True)]
        at = match.end()
    return [*parts, _Part(quote[at:], False)]


def _loose(text: str) -> str:
    """Matches the text with any spacing, and without its table and code marks."""
    return r"\s*".join(re.escape(w) for w in _WORD.findall(_NOT_TEXT.sub(" ", text)))


def _plain(section: Section) -> str:
    """The text, then each table cell again after its row's label: "Storage $0.35/GB"."""
    text = _LINK.sub(r"\1", section.text)
    rows = [line.strip().strip("|").split("|") for line in text.splitlines() if "|" in line]
    cells = [f"{row[0]} {cell}" for row in rows for cell in row[1:]]
    return _NOT_TEXT.sub(" ", "\n".join([text, *cells]))
