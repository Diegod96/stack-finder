"""Checks a fact in the price list against the vendor's own page, saved beside the tests."""

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from stack_finder.prices import read
from stack_finder.prices.vendors import Slot, facts, listings
from stack_finder.reader.text import split_sections
from stack_finder.shapes import AnyFact, Money, Page, Plan, ReaderSettings


def saved_pages(file: str) -> dict[str, Page]:
    """Each page starts with a line <!-- page: https://... -->. Keep only the lines we quote."""
    pages: dict[str, Page] = {}
    text = (Path(__file__).parent / file).read_text()
    for part in text.split("<!-- page: ")[1:]:
        url, body = part.split(" -->\n", 1)
        pages[url] = Page(
            url=url,
            settings=ReaderSettings(),
            status="ok",
            sections=split_sections(body),
            fetched_at=datetime(2026, 12, 24, tzinfo=UTC),
        )
    return pages


def _fact_at(plan: Plan, where: str) -> tuple[Slot, AnyFact]:
    """ "limit storage_gb" is the first limit on storage, what is included. "ceiling" is last."""
    part, _, key = where.partition(" ")
    if part in ("limit", "past", "ceiling"):
        found = [str(i) for i, x in enumerate(plan.limits) if x.metric == key]
        part, key = ("limit", found[-1]) if part == "ceiling" else (part, found[0])
    return Slot(part, key), dict(facts(plan))[Slot(part, key)]


def _chosen(product: str, plans: str) -> list[Plan]:
    """`plans` is empty for all of them."""
    ids = plans.split()
    every = listings()[product].product.plans
    assert set(ids) <= {p.id.partition("/")[2] for p in every}
    return [p for p in every if not ids or p.id.partition("/")[2] in ids]


def _check_proof(
    pages: dict[str, Page], product: str, plan: Plan, slot: Slot, fact: AnyFact, words: str
) -> None:
    assert any(words in e.quote for e in fact.evidence)
    assert {e.url for e in fact.evidence} <= pages.keys()
    assert read.still_there(fact, pages, listings()[product].under[plan.id, slot])


def check_note(
    pages: dict[str, Page], product: str, plans: str, where: str, note: str, words: str
) -> None:
    """The fact's note says `note`, and a quote with `words` is among its proof."""
    for plan in _chosen(product, plans):
        slot, fact = _fact_at(plan, where)
        assert note in (fact.note or "")
        _check_proof(pages, product, plan, slot, fact, words)


def check_fact(
    pages: dict[str, Page], product: str, plans: str, where: str, value: object, words: str
) -> None:
    """The list has `value` there, and a quote with `words` proves it on the saved page. `plans`
    is empty for all of them. A price is ("0.0025", 0.001): the amount and its units."""
    for plan in _chosen(product, plans):
        slot, fact = _fact_at(plan, where)
        ours: object = fact.value
        if isinstance(ours, Money):
            assert ours.currency == "USD"
            ours = ours.amount
        if isinstance(value, tuple):
            amount, units = value
            assert ours == Decimal(amount)
            assert next(p.units for p in plan.prices if p.id == slot.key) == units
        else:
            assert ours == value
        _check_proof(pages, product, plan, slot, fact, words)
