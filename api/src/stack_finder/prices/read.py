"""Reads one fact again from a page that changed, without AI."""

import re
from decimal import Decimal
from hashlib import sha256
from typing import NamedTuple

from ..reader import check_quote
from ..shapes import AnyFact, Evidence, MoneyFact, Page, Section
from .vendors import Rates, money

_NUMBER = r"\d+(?:,\d{3})*(?:\.\d+)?"
# A price is a number after a currency sign, or after a price field in JSON.
_PRICE = re.compile(
    rf'(?P<mark>[$€£]\s?|"(?:hourly|monthly|monthly_cost|hourly_cost)"\s*:\s*)(?P<n>{_NUMBER})'
)
_SIGNS = {"$": "USD", "€": "EUR", "£": "GBP"}
_CODE = re.compile(r"\b(?:USD|EUR|GBP)\b")
_CODE_FIRST = re.compile(rf"\b(USD|EUR|GBP)\s*({_NUMBER})")
_CODE_LAST = re.compile(rf"({_NUMBER})\s*(USD|EUR|GBP)\b")
_CENTS = re.compile(rf"({_NUMBER})\s?¢")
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
    """Does the quote give this amount, in this currency?"""
    codes = set(_CODE.findall(quote))
    found = {(_amount(n), code) for code, n in _CODE_FIRST.findall(quote)}
    found |= {(_amount(n), code) for n, code in _CODE_LAST.findall(quote)}
    found |= {(_amount(n) / 100, "USD") for n in _CENTS.findall(quote)}
    for price in _PRICE.finditer(quote):
        # A price field in JSON has no sign. It is in dollars unless the quote names a currency.
        sign = _SIGNS.get(price["mark"][0])
        if sign or len(codes) < 2:
            found.add((_amount(price["n"]), sign or next(iter(codes), "USD")))
    return (amount, currency) in found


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
