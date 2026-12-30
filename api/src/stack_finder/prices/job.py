"""The daily job. It reads the vendors' pages again and decides what to publish or hold.

A page whose section is the same costs nothing. On a changed page, code looks for each old quote,
then for the same quote with a new price in it. Only what is left goes to the AI.
"""

import asyncio
import logging
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import NamedTuple

import psycopg

from .. import ai
from ..categories import OFFERS, WANTED
from ..db import Conn
from ..logs import broke, kind_of
from ..permission import NotAllowed
from ..reader import check_quote, read_pages
from ..shapes import (
    CEILINGS,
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
from .vendors import PRICE_PARTS, Listing, Rates, Slot, facts, listings, money, shown, with_facts

AI_LIMIT_USD = Decimal("0.25")  # for a whole day, so about $8 a month at most
DOCS_EVERY = timedelta(days=7)
BIG_MOVE = Decimal("0.25")
RATES_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"

NOT_CHECKED = "could not be checked"  # `prices run` looks for this in the lines

log = logging.getLogger(__name__)

# Short on purpose: the AI's quote must hold at least half of a question's own words.
_METRIC_WORDS: dict[Metric, str] = {
    "memory_gb": "memory in GB",
    "vcpu": "vCPU",
    "storage_gb": "storage in GB",
    "transfer_gb": "outbound transfer in GB per month",
    "active_hours": "running hours per month",
    "monthly_users": "monthly active users",
    "teams": "organizations",
    "sso_connections": "SSO connections",
    "sso_users": "SSO monthly active users",
    "payments": "payments per month",
    "payment_usd": "payment amount",
    "emails": "emails per month",
    "emails_per_day": "emails per day",
    "input_mtok": "millions of input tokens per month",
    "output_mtok": "millions of output tokens per month",
    "prompt_ktok": "context window in thousands of tokens",
}
_OFFERS = OFFERS | {feature: wanted.offers for feature, wanted in WANTED.items()}


async def run(conn: Conn, product_ids: list[str] | None = None) -> list[str]:
    """Read prices again now, and say what happened, a line for each thing.

    None means every tool. Used by the daily job and before a pick.
    """
    known = listings()
    if unknown := set(product_ids or []) - set(known):
        raise ValueError(f"not on the price list: {', '.join(sorted(unknown))}")
    chosen = [x for id, x in known.items() if product_ids is None or id in product_ids]
    said: list[str] = []
    due: dict[str, list[PageRequest]] = {}
    for x in chosen:
        try:
            await store.adopt_file(conn, x)
            due[x.product.id] = await _due(conn, x)
        except Exception as error:  # one odd product must not stop the others
            said.append(await _not_checked(conn, x, error))

    requests = {(r.url, r.settings.model_dump_json()): r for rs in due.values() for r in rs}
    if any(_foreign(plan) for x in chosen for plan in x.product.plans):
        requests[RATES_URL, ""] = PageRequest(url=RATES_URL)
    pages = dict(
        zip(requests, await read_pages(conn, [*requests.values()], max_age_hours=0), strict=True)
    )
    await conn.commit()

    rates = _rates(pages.get((RATES_URL, "")), said)
    for x in chosen:
        if x.product.id not in due:
            continue
        mine = [pages[r.url, r.settings.model_dump_json()] for r in due[x.product.id]]
        try:
            async with _one_check_at_a_time(conn, x.product.id) as waited:
                good = {p.url: p for p in mine if p.status == "ok"}
                # What was saved while we waited is newer than our pages: ask nothing about those.
                if waited and await _read_since(conn, x.product.id, good):
                    await conn.commit()
                    said.append(f"{x.product.id}: skipped, another run read newer pages")
                else:
                    said += await _check(conn, x, mine, rates)
        except NotAllowed:
            raise
        except Exception as error:
            said.append(await _not_checked(conn, x, error))
    return said


@asynccontextmanager
async def _one_check_at_a_time(conn: Conn, id: str) -> AsyncIterator[bool]:
    """Of one tool, so that no check asks the AI what another is about to save the answer to. All
    that a check decides from is read once it has this. Postgres lets go when a holder dies.

    Asking again and again, as a statement that waits would block the index build in LangGraph's
    setup. ponytail: no deadline of its own, a run that waits has the run's."""
    name = [f"checking:{id}"]
    waited = False
    while True:
        rows = await conn.execute("select pg_try_advisory_lock(hashtextextended(%s, 0))", name)
        row = await rows.fetchone()
        await conn.commit()
        if row and row[0]:
            break
        waited = True
        await asyncio.sleep(0.1)
    try:
        yield waited
    finally:
        if not conn.closed:
            await conn.rollback()
            await conn.execute("select pg_advisory_unlock(hashtextextended(%s, 0))", name)
            await conn.commit()


async def _not_checked(conn: Conn, listing: Listing, error: Exception) -> str:
    log.error("could not check %s: %s", listing.product.id, broke(error))
    why = kind_of(error)
    if conn.closed:  # and so cannot be rolled back
        why = f"the database connection was lost, {why}"
    else:
        await conn.rollback()
        if isinstance(error, psycopg.Error):
            why = f"the database refused it, {why}"
    return f"{listing.product.id}: {NOT_CHECKED}: {why}"


async def _due(conn: Conn, listing: Listing) -> list[PageRequest]:
    """Price pages every time. Docs when the last good read is a week old, or a plan is held."""
    rows = await conn.execute(
        "select url from source_checks where product_id = %s and last_checked_at > %s",
        [listing.product.id, datetime.now(UTC) - DOCS_EVERY],
    )
    recent = {url for (url,) in await rows.fetchall()}
    if {p.id for p in listing.product.plans} & set(await store.held(conn)):
        recent = set[str]()
    return [
        PageRequest(url=s.url, settings=s.settings)
        for s in listing.product.sources
        if s.covers == "prices" or s.url not in recent
    ]


class _Lost(NamedTuple):
    plan: Plan
    slot: Slot
    fact: AnyFact  # what is published
    last: AnyFact  # the last one with a quote


async def _check(conn: Conn, x: Listing, pages: list[Page], rates: Rates) -> list[str]:
    id = x.product.id
    said = [f"{id}: {p.failure}, kept the last facts: {p.url}" for p in pages if p.failure]
    good = {p.url: p for p in pages if p.status == "ok"}
    price_urls = {s.url for s in x.product.sources if s.covers == "prices"}
    holds = await store.held(conn)
    versions = await store.published(conn, id)
    in_file = {p.id: dict(facts(p)) for p in x.product.plans}
    failed = {p.url for p in pages if p.failure}
    # What is held came from a page that failed today: wait until it can be read again.
    waiting = {
        plan_id
        for plan_id in holds.keys() & in_file
        if _held_from(versions[plan_id], holds[plan_id], in_file[plan_id]) & failed
    }
    plans = {plan_id: versions[plan_id] for plan_id in in_file if plan_id not in waiting}
    for version in plans.values():
        rates = _saved_rates(version.plan) | rates

    changed = await _changed(conn, id, good, x, [v.plan for v in versions.values()])
    new: dict[str, dict[Slot, AnyFact]] = {plan_id: {} for plan_id in plans}
    lost: list[_Lost] = []
    decided: dict[str, list[_Lost]] = {}
    for plan_id, version in plans.items():
        for slot, fact in facts(version.plan):
            # A price that was approved as unknown can come back: look for its last known quote.
            last = fact if fact.evidence else in_file[plan_id].get(slot, fact)
            if not _urls(last) & set(good):
                continue
            if now := read.still_there(last, good, x.under.get((plan_id, slot))):
                new[plan_id][slot] = now
            elif not _urls(last) & changed:
                # The page is as it was when this was held, and perhaps rejected. Do not ask again.
                decided.setdefault(plan_id, []).append(_Lost(version.plan, slot, fact, last))
            elif now := read.new_price(last, good, x.under.get((plan_id, slot)), rates):
                new[plan_id][slot] = now
            else:
                lost.append(_Lost(version.plan, slot, fact, last))

    problems: dict[str, list[str]] = {}
    unanswered = set(waiting)
    missing = {
        item.plan.id for item in lost if item.slot.part == "price" and _is_gone(x, item, good)
    }
    used = set[int]()  # the AI calls whose answers this check reads
    try:
        answers = await _ask(conn, x, [i for i in lost if i.plan.id not in missing], good, used)
        read_in_full = True
    except NotAllowed:
        raise
    except Exception as error:  # no key, no money left, or no answer: try again tomorrow
        await conn.rollback()
        why = "AI limit reached" if isinstance(error, SpendLimitReached) else kind_of(error)
        # One that did not fit any more is also a TakenOver, and was certainly not sent.
        if not isinstance(error, SpendLimitReached) and isinstance(
            error, ai.MayBePaid | ai.TakenOver
        ):
            why = "An earlier AI call may have been charged, and it was not sent again"
        off = await conn.execute(
            "select 1 from month_limits where bucket = 'prices' and limit_usd = 0"
        )
        if isinstance(error, SpendLimitReached) and await off.fetchone():
            why = "This month's AI budget is not available: it is switched off on purpose"
        said.append(f"{id}: the AI could not read a changed page, kept the last facts. {why}")
        answers, read_in_full = {}, False
    if await _read_since(conn, id, good):
        await conn.commit()
        return [*said, f"{id}: skipped, another run read newer pages"]
    for item in lost:
        plan_id, slot = item.plan.id, item.slot
        answer = answers.get((plan_id, slot))
        if plan_id in missing:
            answer = type(item.last)(status="unknown", note="The plan left the page")
            because = "the plan is not on the page any more"
        else:
            because = f"the quote for {name_of(item.plan, slot)} is gone and no new one was found"
        if answer is None or answer.status == "failed":
            unanswered.add(plan_id)
        elif answer.status == "verified":
            new[plan_id][slot] = answer
        elif item.fact.status == "verified" or item.fact.evidence:
            problems.setdefault(plan_id, []).append(because)
            new[plan_id][slot] = answer

    all_saved = True
    for plan_id, version in plans.items():
        if plan_id in unanswered:
            continue
        old = version.plan
        listed = next(p for p in x.product.plans if p.id == plan_id)
        plan = _with_rates(with_facts(old, new[plan_id]), rates)
        cited = {url for _, f in facts(old) for url in _urls(f)}
        doubted = {url for item in decided.get(plan_id, []) for url in _urls(item.last)}
        proof = cited & price_urls
        if proof and proof <= set(good) - doubted:
            plan.prices_checked_at = min(good[url].fetched_at for url in proof)
        moved = _moved(old, plan)
        why = problems.get(plan_id, [])
        if (moved or why) and plan_id in holds and plan_id in decided:
            # Something else changed. What was held already stays in the new version to decide on.
            before = dict(facts(holds[plan_id].plan))
            slots = [i.slot for i in decided[plan_id] if i.slot in before]
            plan = with_facts(plan, {slot: before[slot] for slot in slots})
            why = [*why, *holds[plan_id].because.split("; ")]
            moved = _moved(old, plan)
        _first_steps(plan, listed)
        why = why + _odd_prices(old, plan)
        if moved and version.set_by_person:
            why.insert(0, "a person set this plan")
        if why:
            because = "; ".join(dict.fromkeys(why))
            saved = await store.hold(conn, plan, because, instead_of=version)
            done = f"held, {because}"
        elif moved:
            saved = await store.publish(conn, plan, replacing=version)
            done = f"published, {', '.join(moved)}"
        else:
            as_published = plan_id in holds and plan_id not in decided and cited <= set(good)
            saved = await store.save_dates(conn, version, plan, drop_hold=as_published)
            done = "not held any more, the page is as published" if as_published else None
        if not saved:
            unanswered.add(plan_id)  # so that tomorrow's run looks at the page again
            all_saved = False
            done = "not saved, it was changed at the same time"
        if done:
            said.append(f"{plan_id}: {done}")

    after = [v.plan for v in (await store.published(conn, id)).values()]
    for page in pages:
        # Without a new fingerprint, tomorrow's run looks at the page again.
        await _save_check(conn, id, page, None if unanswered else _fingerprint(page, x, after))
    if read_in_full and all_saved:  # otherwise what was answered is kept, and not paid for again
        await ai.close_price_calls(conn, used)  # their answers are in what this saves
    await conn.commit()
    return said


def _held_from(version: store.Version, hold: store.Held, in_file: dict[Slot, AnyFact]) -> set[str]:
    """The pages of the facts that a person has to decide on."""
    waiting = dict(facts(hold.plan))
    return {
        url
        for slot, fact in facts(version.plan)
        if slot in waiting and _differs(slot, fact, waiting[slot])
        for url in _urls(fact if fact.evidence else in_file.get(slot, fact))
    }


def _urls(fact: AnyFact) -> set[str]:
    return {e.url for e in fact.evidence}


# --- Did the page change? -----------------------------------------------------


def _fingerprint(page: Page, x: Listing, plans: list[Plan]) -> str:
    cited = {
        e.section
        for p in [*x.product.plans, *plans]
        for _, f in facts(p)
        for e in f.evidence
        if e.url == page.url
    }
    return read.fingerprint(page, cited)


async def _changed(
    conn: Conn, id: str, good: dict[str, Page], x: Listing, plans: list[Plan]
) -> set[str]:
    rows = await conn.execute(
        "select url, content_hash from source_checks where product_id = %s", [id]
    )
    last = dict(await rows.fetchall())
    return {url for url, page in good.items() if last.get(url) != _fingerprint(page, x, plans)}


async def _read_since(conn: Conn, id: str, good: dict[str, Page]) -> bool:
    """Another run, such as a person's comparison, saved a newer copy of one of these pages.

    Until the next commit, no other run can save this product.
    """
    await conn.execute("select pg_advisory_xact_lock(hashtextextended(%s, 0))", [f"prices:{id}"])
    rows = await conn.execute(
        "select url, greatest(last_checked_at, "
        "case when last_failure is null then last_tried_at end) "
        "from source_checks where product_id = %s",
        [id],
    )
    return any(
        url in good and at is not None and at > good[url].fetched_at
        for url, at in await rows.fetchall()
    )


async def _save_check(conn: Conn, id: str, page: Page, content_hash: str | None) -> None:
    settled = page.status == "ok" and content_hash is not None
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
            content_hash if settled else None,
            page.fetched_at if settled else None,
            page.fetched_at,
            page.failure,
        ],
    )


def _is_gone(x: Listing, item: _Lost, good: dict[str, Page]) -> bool:
    """Every page this price came from was read, and none names the plan. A price that is not
    under its plan's name is still there while one of its quotes is."""
    under = x.under.get((item.plan.id, item.slot))
    signs = [under] if under else [item.plan.name, *(e.quote for e in item.last.evidence)]
    urls = _urls(item.last)
    return urls <= good.keys() and not any(
        check_quote(sign, good[url], None).ok for url in urls for sign in signs
    )


# --- What code could not read -------------------------------------------------


async def _ask(
    conn: Conn, x: Listing, lost: list[_Lost], good: dict[str, Page], used: set[int]
) -> dict[tuple[str, Slot], AnyFact]:
    """Asks the AI once for each different question, also when several plans share the answer."""
    if not lost:
        return {}
    asks: dict[tuple[str | None, str], FactAsk] = {}
    asked: dict[tuple[str, Slot], tuple[str | None, str]] = {}
    for plan, slot, _, fact in lost:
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
    urls = {url for item in lost for url in _urls(item.last)}
    scope = f"prices:{datetime.now(UTC).date()}"
    await ai.set_limit(conn, scope, AI_LIMIT_USD)
    await conn.commit()
    pages = [page for url, page in good.items() if url in urls]
    found = await ai.find_facts(conn, scope, x.product, pages, [*asks.values()], used=used)
    return {
        where: found[asks[key].id].model_copy(update={"note": item.last.note})
        if (found[asks[key].id]).status == "verified"
        else found[asks[key].id]
        for (where, key), item in zip(asked.items(), lost, strict=True)
    }


def _question(plan: Plan, slot: Slot) -> str:
    if slot.part == "price":
        price = next(p for p in plan.prices if p.id == slot.key)
        where = f" In {plan.region}." if plan.region else ""
        # The label of a plan's only fixed price is the plan's name, which is asked for already.
        if price.kind != "usage" and sum(p.kind != "usage" for p in plan.prices) == 1:
            return f"What is the price per {price.per}?{where}"
        per = f" Per {price.per}." if price.kind != "usage" else ""
        return f"What is the price of: {price.label}?{where}{per}"
    if slot.part in PRICE_PARTS:
        price = next(p for p in plan.prices if p.id == slot.key)
        words = _METRIC_WORDS[price.metric] if price.metric else ""
        return {
            "percent": f"What percentage is the price of: {price.label}?",
            "above": f"How many {words} does this price start above: {price.label}?",
            "up_to": f"Up to how many {words} does this price apply: {price.label}?",
            "sold_in": f"What increments of {words} can you buy?",
        }[slot.part]
    if slot.part == "first_paid":
        return "What is the monthly price of the cheapest paid plan?"
    if slot.part == "free_up_to":
        return "How much usage is free each month?"
    if slot.part == "good_to_know":
        return f"Is this still true? {plan.good_to_know[int(slot.key)].note}"
    if slot.part == "feature":
        return f"Does it offer {_OFFERS.get(slot.key, slot.key.replace('_', ' '))}?"
    limit = plan.limits[int(slot.key)]
    words = _METRIC_WORDS[limit.metric]
    if slot.part == "past":
        return f"What happens past the limit of {words}?"
    # A plan can have an included amount and then a ceiling for the same thing.
    second = limit.metric in {x.metric for x in plan.limits[: int(slot.key)]}
    if second or (limit.past_limit and limit.past_limit.value in CEILINGS):
        return f"What is the maximum {words}?"
    return f"How much {words} is included?"


# --- Publish or hold? ---------------------------------------------------------


def name_of(plan: Plan, slot: Slot) -> str:
    if slot.part == "limit":
        return plan.limits[int(slot.key)].metric
    if slot.part == "past":
        return f"what happens past {plan.limits[int(slot.key)].metric}"
    if slot.part in PRICE_PARTS:
        return {
            "percent": f"the percentage of {slot.key}",
            "above": f"where {slot.key} starts",
            "up_to": f"where {slot.key} ends",
            "sold_in": f"the steps {slot.key} is sold in",
        }[slot.part]
    whole_plan = {
        "first_paid": "the first paid price",
        "free_up_to": "how much is free",
        "good_to_know": "what is good to know",
    }
    return whole_plan.get(slot.part, slot.key)


def _amount(fact: AnyFact) -> object:
    """The vendor's own value. A new exchange rate is not a new price."""
    if isinstance(fact, MoneyFact) and fact.value:
        return fact.value.amount, fact.value.currency
    return fact.status, fact.value


def _differs(slot: Slot, a: AnyFact, b: AnyFact) -> bool:
    """For steps and what is free, the words of the quote decide the bill too."""
    words = slot.part in ("sold_in", "free_up_to") and _quotes(a) != _quotes(b)
    return words or _amount(a) != _amount(b)


def _moved(old: Plan, new: Plan) -> list[str]:
    before = dict(facts(old))
    return [
        f"{name_of(new, slot)} {shown(before[slot])} -> {shown(fact)}"
        for slot, fact in facts(new)
        if _amount(fact) != _amount(before[slot])
    ]


def _first_steps(plan: Plan, listed: Plan) -> None:
    """A smaller first step comes from the list's own quote, so it goes and returns with it."""
    ours = {p.id: p for p in listed.prices if p.sold_in}
    for price in plan.prices:
        if price.sold_in and (own := ours.get(price.id)) and own.sold_in:
            changed = _differs(Slot("sold_in", price.id), price.sold_in, own.sold_in)
            price.smallest_step = None if changed else own.smallest_step


def _quotes(fact: AnyFact) -> list[str]:
    return [e.quote for e in fact.evidence]


def _odd_prices(old: Plan, new: Plan) -> list[str]:
    """Prices that moved a lot, and any change to the steps one is sold in, to where it starts or
    ends, or to what is free."""
    before = dict(facts(old))
    why = [
        f"{name_of(new, Slot('sold_in', b.id))} changed"
        for a, b in zip(old.prices, new.prices, strict=True)
        if (a.units, a.smallest_step, a.sold_in and _amount(a.sold_in))
        != (b.units, b.smallest_step, b.sold_in and _amount(b.sold_in))
    ]
    for slot, fact in facts(new):
        was = before[slot]
        if slot.part == "free_up_to" and _quotes(fact) != _quotes(was):
            # Its quotes also say that past it everything is charged. New ones may not.
            why.append(f"the quote for {name_of(new, slot)} changed")
        if slot.part in ("above", "up_to") and _amount(fact) != _amount(was):
            why.append(f"{name_of(new, slot)} changed")
        if (
            slot.part == "percent"
            and isinstance(fact.value, Decimal)
            and isinstance(was.value, Decimal)
            and abs(fact.value - was.value) > was.value * BIG_MOVE
        ):
            why.append(f"{name_of(new, slot)} moved more than 25%, {shown(was)} to {shown(fact)}")
        if not (isinstance(fact, MoneyFact) and isinstance(was, MoneyFact)):
            continue
        if fact.value is None or was.value is None:
            continue
        a, b = was.value, fact.value
        if a.currency != b.currency:
            why.append(f"{name_of(new, slot)} changed currency, {a.currency} to {b.currency}")
        elif abs(b.amount - a.amount) > a.amount * BIG_MOVE:
            why.append(f"{name_of(new, slot)} moved more than 25%, {shown(was)} to {shown(fact)}")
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
