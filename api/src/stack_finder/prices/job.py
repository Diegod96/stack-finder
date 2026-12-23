"""The daily job. It reads the vendors' pages again and decides what to publish or hold.

A page whose section is the same costs nothing. On a changed page, code looks for each old quote,
then for the same quote with a new price in it. Only what is left goes to the AI.
"""

import logging
import re
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import NamedTuple

from .. import ai
from ..db import Conn
from ..reader import check_quote, read_pages
from ..shapes import (
    AnyFact,
    FactAsk,
    Metric,
    MoneyFact,
    NumberFact,
    Page,
    PageRequest,
    PastLimitFact,
    Plan,
    SpendLimitReached,
    YesNoFact,
)
from . import read, store
from .vendors import Listing, Rates, Slot, facts, listings, money, shown, with_facts

AI_LIMIT_USD = Decimal(1)  # for a whole day
DOCS_EVERY = timedelta(days=7)
BIG_MOVE = Decimal("0.25")
RATES_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"

log = logging.getLogger(__name__)

_METRIC_WORDS: dict[Metric, str] = {
    "memory_gb": "memory (RAM), in GB",
    "vcpu": "processors (vCPU)",
    "storage_gb": "storage included, in GB",
    "transfer_gb": "outbound data transfer included each month, in GB",
    "active_hours": "running hours included each month",
}
_FEATURE_WORDS = {
    "session_locks": "session-level advisory locks, on at least one kind of connection",
    "listen_notify": "LISTEN/NOTIFY, on at least one kind of connection",
    "always_on": "running all the time, without sleeping when idle",
    "us_region": "a region in the United States",
    "eu_region": "a region in the European Union",
}


async def refresh(conn: Conn, product_ids: list[str] | None = None) -> None:
    """Read prices again now. None means every tool. Used by the daily job and before a pick."""
    await run(conn, product_ids)


async def run(conn: Conn, product_ids: list[str] | None = None) -> list[str]:
    """Does the work of `refresh`, and says what happened, a line for each thing."""
    known = listings()
    if unknown := set(product_ids or []) - set(known):
        raise ValueError(f"not on the price list: {', '.join(sorted(unknown))}")
    chosen = [x for id, x in known.items() if product_ids is None or id in product_ids]
    due: dict[str, list[PageRequest]] = {}
    for x in chosen:
        await store.adopt_file(conn, x)
        due[x.product.id] = await _due(conn, x)

    requests = {(r.url, r.settings.model_dump_json()): r for rs in due.values() for r in rs}
    if any(_foreign(plan) for x in chosen for plan in x.product.plans):
        requests[RATES_URL, ""] = PageRequest(url=RATES_URL)
    pages = dict(
        zip(requests, await read_pages(conn, [*requests.values()], max_age_hours=0), strict=True)
    )
    await conn.commit()

    said: list[str] = []
    rates = _rates(pages.get((RATES_URL, "")), said)
    for x in chosen:
        mine = [pages[r.url, r.settings.model_dump_json()] for r in due[x.product.id]]
        try:
            said += await _check(conn, x, mine, rates)
        except Exception as error:  # one odd product must not stop the others
            await conn.rollback()
            log.exception("could not check %s", x.product.id)
            said.append(f"{x.product.id}: could not be checked: {error!r}")
    return said


async def _due(conn: Conn, listing: Listing) -> list[PageRequest]:
    """Price pages every time. Docs when the last good read is a week old."""
    rows = await conn.execute(
        "select url from source_checks where product_id = %s and last_checked_at > %s",
        [listing.product.id, datetime.now(UTC) - DOCS_EVERY],
    )
    recent = {url for (url,) in await rows.fetchall()}
    return [
        PageRequest(url=s.url, settings=s.settings)
        for s in listing.product.sources
        if s.covers == "prices" or s.url not in recent
    ]


class _Lost(NamedTuple):
    plan: Plan
    slot: Slot
    fact: AnyFact


async def _check(conn: Conn, x: Listing, pages: list[Page], rates: Rates) -> list[str]:
    id = x.product.id
    said = [f"{id}: {p.failure}, kept the last facts: {p.url}" for p in pages if p.failure]
    good = {p.url: p for p in pages if p.status == "ok"}
    price_urls = {s.url for s in x.product.sources if s.covers == "prices"}
    waiting = await store.held(conn)
    versions = await store.published(conn, id)
    # A plan that waits for a person is left alone until they decide.
    plans = {p.id: versions[p.id] for p in x.product.plans if p.id not in waiting}

    changed = await _changed(conn, id, good, [v.plan for v in versions.values()])
    new: dict[str, dict[Slot, AnyFact]] = {plan_id: {} for plan_id in plans}
    lost: list[_Lost] = []
    for version in plans.values():
        rates = _saved_rates(version.plan) | rates
    for plan_id, version in plans.items():
        for slot, fact in facts(version.plan):
            if not any(e.url in good for e in fact.evidence):
                continue
            under = x.under.get((plan_id, slot))
            if not any(e.url in changed for e in fact.evidence):
                now = _with_dates(fact, good)
            else:
                now = read.still_there(fact, good, under) or read.new_price(
                    fact, good, under, rates
                )
            if now:
                new[plan_id][slot] = now
            else:
                lost.append(_Lost(version.plan, slot, fact))

    problems: dict[str, list[str]] = {}
    unanswered: set[str] = set()
    missing = {
        item.plan.id
        for item in lost
        if item.slot.part == "price" and _is_gone(x, item, [good[u] for u in changed])
    }
    for plan_id in missing:
        problems[plan_id] = ["the plan is not on the page any more"]
    try:
        answers = await _ask(conn, x, [i for i in lost if i.plan.id not in missing], good)
    except Exception as error:  # no key, no money left, or no answer: try again tomorrow
        await conn.rollback()
        why = "AI limit reached" if isinstance(error, SpendLimitReached) else repr(error)
        said.append(
            f"{id}: a page changed and the AI could not read it, kept the last facts. {why}"
        )
        answers = {}
    for item in lost:
        plan_id, slot, old = item.plan.id, item.slot, item.fact
        answer = answers.get((plan_id, slot))
        if plan_id in missing:
            new[plan_id][slot] = type(old)(status="unknown", note="The plan left the page")
        elif answer is None or answer.status == "failed":
            unanswered.add(plan_id)
        else:
            if answer.status != "verified":
                problems.setdefault(plan_id, []).append(
                    f"the quote for {_name(item.plan, slot)} is gone and no new one was found"
                )
            new[plan_id][slot] = answer

    for plan_id, version in plans.items():
        if plan_id in unanswered:
            continue
        old = version.plan
        plan = _with_rates(with_facts(old, new[plan_id]), rates)
        cited = {e.url for _, f in facts(old) for e in f.evidence} & price_urls
        if cited and cited <= set(good):
            plan.prices_checked_at = min(good[url].fetched_at for url in cited)
        moved = _moved(old, plan)
        why = problems.get(plan_id, []) + _odd_prices(old, plan)
        if moved and version.set_by_person:
            why.insert(0, "a person set this plan")
        if why:
            because = "; ".join(dict.fromkeys(why))
            if await store.hold(conn, plan, because, instead_of=version):
                said.append(f"{plan_id}: held, {because}")
        elif not moved:
            await store.save_dates(conn, version, plan)
        elif await store.publish(conn, plan, replacing=version):
            said.append(f"{plan_id}: published, {', '.join(moved)}")

    # Without a new fingerprint, tomorrow's run looks at the page again.
    settled = not unanswered and len(plans) == len(x.product.plans)
    after = [v.plan for v in (await store.published(conn, id)).values()]
    for page in pages:
        await _save_check(conn, id, page, after if settled else None)
    await conn.commit()
    return said


# --- Did the page change? -----------------------------------------------------


def _fingerprint(page: Page, plans: Iterable[Plan]) -> str:
    cited = {e.section for p in plans for _, f in facts(p) for e in f.evidence if e.url == page.url}
    return read.fingerprint(page, cited)


async def _changed(conn: Conn, id: str, good: dict[str, Page], plans: list[Plan]) -> set[str]:
    rows = await conn.execute(
        "select url, content_hash from source_checks where product_id = %s", [id]
    )
    last = dict(await rows.fetchall())
    return {url for url, page in good.items() if last.get(url) != _fingerprint(page, plans)}


async def _save_check(conn: Conn, id: str, page: Page, plans: list[Plan] | None) -> None:
    ok = page.status == "ok"
    await conn.execute(
        "insert into source_checks "
        "(product_id, url, content_hash, last_checked_at, last_tried_at, last_failure) "
        "values (%s, %s, %s, %s, %s, %s) on conflict (product_id, url) do update set "
        "content_hash = coalesce(excluded.content_hash, source_checks.content_hash), "
        "last_checked_at = coalesce(excluded.last_checked_at, source_checks.last_checked_at), "
        "last_tried_at = excluded.last_tried_at, last_failure = excluded.last_failure",
        [
            id,
            page.url,
            _fingerprint(page, plans) if ok and plans is not None else None,
            page.fetched_at if ok and plans is not None else None,
            page.fetched_at,
            page.failure,
        ],
    )


def _with_dates(fact: AnyFact, good: dict[str, Page]) -> AnyFact:
    evidence = [
        e.model_copy(update={"checked_at": good[e.url].fetched_at}) if e.url in good else e
        for e in fact.evidence
    ]
    return fact.model_copy(update={"evidence": evidence})


def _is_gone(x: Listing, item: _Lost, pages: list[Page]) -> bool:
    """The page that had this price does not name the plan at all."""
    name = x.under.get((item.plan.id, item.slot)) or item.plan.name
    cited = {e.url for e in item.fact.evidence}
    return not any(check_quote(name, page, None).ok for page in pages if page.url in cited)


# --- What code could not read -------------------------------------------------


async def _ask(
    conn: Conn, x: Listing, lost: list[_Lost], good: dict[str, Page]
) -> dict[tuple[str, Slot], AnyFact]:
    """Asks the AI once for each different question, also when several plans share the answer."""
    if not lost:
        return {}
    asks: dict[tuple[str | None, str], FactAsk] = {}
    asked: dict[tuple[str, Slot], tuple[str | None, str]] = {}
    for plan, slot, fact in lost:
        under = x.under.get((plan.id, slot))
        question = _question(plan, slot)
        kind = {
            MoneyFact: "money",
            NumberFact: "number",
            YesNoFact: "yes_no",
            PastLimitFact: "past_limit",
        }[type(fact)]
        # A quote that names no plan may still be about one, so say which.
        if under is None and slot.part != "feature":
            question += f" (for {plan.name})"
        key = (under, question)
        asks.setdefault(
            key,
            FactAsk.model_validate(
                {"id": f"q{len(asks)}", "plan_name": under, "question": question, "answer": kind}
            ),
        )
        asked[plan.id, slot] = key
    urls = {e.url for item in lost for e in item.fact.evidence}
    scope = f"prices:{datetime.now(UTC).date()}"
    await ai.set_limit(conn, scope, AI_LIMIT_USD)
    pages = [page for url, page in good.items() if url in urls]
    found = await ai.find_facts(conn, scope, x.product, pages, [*asks.values()])
    return {
        where: found[asks[key].id].model_copy(update={"note": fact.note})
        if (found[asks[key].id]).status == "verified"
        else found[asks[key].id]
        for (where, key), (_, _, fact) in zip(asked.items(), lost, strict=True)
    }


def _question(plan: Plan, slot: Slot) -> str:
    if slot.part == "price":
        price = next(p for p in plan.prices if p.id == slot.key)
        what = f"What is the price of: {price.label}?"
        where = f" In {plan.region}." if plan.region else ""
        return what + where + (f" Per {price.per}." if price.kind != "usage" else "")
    if slot.part == "first_paid":
        return "What is the monthly price of the cheapest paid plan?"
    if slot.part == "feature":
        return f"Does it offer {_FEATURE_WORDS.get(slot.key, slot.key.replace('_', ' '))}?"
    words = _METRIC_WORDS[plan.limits[int(slot.key)].metric]
    if slot.part == "past":
        return f"What happens when a project goes past this limit: {words}?"
    return f"How much does the plan give: {words}?"


# --- Publish or hold? ---------------------------------------------------------


def _name(plan: Plan, slot: Slot) -> str:
    if slot.part == "limit":
        return plan.limits[int(slot.key)].metric
    if slot.part == "past":
        return f"what happens past {plan.limits[int(slot.key)].metric}"
    return "the first paid price" if slot.part == "first_paid" else slot.key


def _amount(fact: AnyFact) -> object:
    """The vendor's own value. A new exchange rate is not a new price."""
    if isinstance(fact, MoneyFact) and fact.value:
        return fact.value.amount, fact.value.currency
    return fact.status, fact.value


def _moved(old: Plan, new: Plan) -> list[str]:
    before = dict(facts(old))
    return [
        f"{_name(new, slot)} {shown(before[slot])} -> {shown(fact)}"
        for slot, fact in facts(new)
        if _amount(fact) != _amount(before[slot])
    ]


def _odd_prices(old: Plan, new: Plan) -> list[str]:
    before = dict(facts(old))
    why: list[str] = []
    for slot, fact in facts(new):
        was = before[slot]
        if not (isinstance(fact, MoneyFact) and isinstance(was, MoneyFact)):
            continue
        if fact.value is None or was.value is None:
            continue
        a, b = was.value, fact.value
        if a.currency != b.currency:
            why.append(f"{_name(new, slot)} changed currency, {a.currency} to {b.currency}")
        elif abs(b.amount - a.amount) > a.amount * BIG_MOVE:
            why.append(f"{_name(new, slot)} moved more than 25%, {shown(was)} to {shown(fact)}")
    return why


# --- Exchange rates -----------------------------------------------------------


def _foreign(plan: Plan) -> bool:
    return any(
        isinstance(f, MoneyFact) and f.value is not None and f.value.currency != "USD"
        for _, f in facts(plan)
    )


def _rates(page: Page | None, said: list[str]) -> Rates:
    """Dollars for one euro. Empty when it could not be read, and old rates stay."""
    if page is None:
        return {}
    text = "".join(s.text for s in page.sections)
    day = re.search(r"time=['\"](\d{4}-\d\d-\d\d)['\"]", text)
    usd = re.search(r"currency=['\"]USD['\"]\s+rate=['\"](\d+\.\d+)['\"]", text)
    if not day or not usd:
        said.append(f"exchange rate: could not be read, kept the last one: {page.url}")
        return {}
    return {"EUR": (Decimal(usd[1]), date.fromisoformat(day[1]))}


async def refresh_rates(conn: Conn) -> Rates:
    return _rates((await read_pages(conn, [PageRequest(url=RATES_URL)]))[0], [])


def _saved_rates(plan: Plan) -> Rates:
    """The rates the plan was last converted with, for a day when no new one could be read."""
    values = [f.value for _, f in facts(plan) if isinstance(f, MoneyFact) and f.value]
    return {
        v.currency: (v.usd_rate, v.usd_rate_date) for v in values if v.usd_rate and v.usd_rate_date
    }


def _with_rates(plan: Plan, rates: Rates) -> Plan:
    new: dict[Slot, AnyFact] = {}
    for slot, fact in facts(plan):
        if isinstance(fact, MoneyFact) and fact.value and fact.value.currency in rates:
            value = money(fact.value.amount, fact.value.currency, rates)
            new[slot] = fact.model_copy(update={"value": value})
    return with_facts(plan, new)
