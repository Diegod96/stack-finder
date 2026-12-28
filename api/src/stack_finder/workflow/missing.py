"""Works out which facts a project needs that the price list does not have, and fills them in.
Remembers which of them the vendor's pages do not state.
"""

import json
import logging
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from .. import ai, rules
from ..categories import SUPPORTS, WANTED
from ..db import Conn
from ..logs import broke
from ..shapes import (
    AnyFact,
    DecisionInputs,
    FactAsk,
    Feature,
    FeatureTest,
    Limit,
    Metric,
    MoneyFact,
    NumberFact,
    Page,
    PastLimitFact,
    Plan,
    Price,
    Product,
    RunRequest,
    YesNoFact,
)
from ..sizes import sizes_for

# By plan id, then "feature/docker", "price/base", "limit/0" or "past/0". Plain JSON.
type Found = dict[str, dict[str, Any]]

log = logging.getLogger(__name__)

_NOT_STATED = "The page does not say"  # the price list's own words for it

_METRICS: dict[Metric, str] = {
    "memory_gb": "Memory in GB",
    "vcpu": "vCPU",
    "storage_gb": "Storage in GB",
    "transfer_gb": "Outbound transfer in GB per month",
    "active_hours": "Running hours per month",
    "monthly_users": "Monthly active users",
    "teams": "Organizations",
    "sso_connections": "SSO connections",
    "sso_users": "SSO monthly active users",
    "payments": "Payments per month",
    "payment_usd": "Payment amount",
    "emails": "Emails per month",
    "emails_per_day": "Emails per day",
    "input_mtok": "Millions of input tokens per month",
    "output_mtok": "Millions of output tokens per month",
    "prompt_ktok": "Context window in thousands of tokens",
}


def _support(feature: Feature) -> str:
    return SUPPORTS.get(feature) or f"support {WANTED[feature].offers}"


class Missing:
    """The questions for one product, and where each answer goes."""

    def __init__(self, product: Product, request: RunRequest) -> None:
        self.asks: list[FactAsk] = []
        self.only_features = True
        self._places: dict[str, list[tuple[str, str]]] = {}
        self._ids: dict[tuple[str, str], str] = {}
        features: dict[Feature, None] = {
            need.test.feature: None
            for need in request.project.needs
            if request.category in need.categories
            and need.level in ("must", "nice")
            and isinstance(need.test, FeatureTest)
        }
        no_bill = _without_a_bill(product, request)
        names = [plan.name for plan in product.plans]
        for plan in product.plans:
            for feature in features:
                if _open(plan.features.get(feature)):
                    question = f"Does the {plan.name} plan {_support(feature)}?"
                    self._add(plan, f"feature/{feature}", question, "yes_no")
            # "Pro" in three sizes: a page's answer for "Pro" could be about another size.
            if names.count(plan.name) == 1:
                self._ask_amounts(plan, request, plan.id in no_bill)

    def _ask_amounts(self, plan: Plan, request: RunRequest, no_bill: bool) -> None:
        where = f" In {plan.region}." if plan.region else ""
        ignored = "storage_gb" if request.category == "app_hosting" else None  # as in rules/
        metrics = [limit.metric for limit in plan.limits]
        asks: list[tuple[str, str, str]] = []
        for price in plan.prices:
            if price.metric is not None and price.metric == ignored:
                continue
            # An amount beside a percentage, or for one band, needs a person to tell them apart.
            only_price = not (price.percent or price.above or price.up_to)
            if no_bill and only_price and price.price and _not_stated(price.price):
                asks.append((f"price/{price.id}", _price_question(price) + where, "money"))
        for i, limit in enumerate(plan.limits):
            words = _METRICS[limit.metric]
            # With an included amount and a ceiling for one thing, a quote for one of them could
            # pass as proof of the other.
            if limit.metric == ignored or metrics.count(limit.metric) > 1:
                continue
            if (no_bill or limit.past_limit is None) and _not_stated(limit.value):
                asks.append((f"limit/{i}", f"{words}?", "number"))
            if no_bill and limit.past_limit and _not_stated(limit.past_limit):
                question = f"What happens past the limit of {words.lower()}?"
                asks.append((f"past/{i}", question, "past_limit"))
        questions = [question for _, question, _ in asks]
        for place, question, answer in asks:
            # When two prices share a label, the answer could be about either one.
            if questions.count(question) == 1:
                self._add(plan, place, question, answer)

    def _add(self, plan: Plan, place: str, question: str, answer: str) -> None:
        self.only_features &= place.startswith("feature/")
        id = self._ids.setdefault((plan.name, question), f"q{len(self.asks)}")
        if id not in self._places:
            ask = {"id": id, "plan_name": plan.name, "question": question, "answer": answer}
            self.asks.append(FactAsk.model_validate(ask))
        self._places.setdefault(id, []).append((plan.id, place))

    def found(self, answers: dict[str, AnyFact]) -> Found:
        found: Found = {}
        for id, places in self._places.items():
            for plan_id, place in places:
                found.setdefault(plan_id, {})[place] = answers[id].model_dump(mode="json")
        return found


async def recall(
    conn: Conn, product: Product, pages: list[Page], asks: list[FactAsk]
) -> dict[str, AnyFact]:
    """By ask id, what these same pages did not say in the last 7 days."""
    if (read := _fingerprint(pages)) is None:
        return {}
    try:
        async with conn.transaction():
            rows = await conn.execute(
                "select question, note from not_stated where product_id = %s and pages = %s "
                "and said_at > now() - interval '7 days'",
                [product.id, read],
            )
            silent = await rows.fetchall()
    except psycopg.Error as error:  # then it is asked again
        log.error("no look at what the pages of %s do not say: %s", product.id, broke(error))
        return {}
    # Unknown looks the same for every kind of answer.
    return {
        ask.id: YesNoFact(status="unknown", note=note)
        for ask in asks
        for question, note in silent
        if question == ask.model_dump(exclude={"id"})
    }


async def remember(
    conn: Conn,
    product: Product,
    pages: list[Page],
    asks: list[FactAsk],
    answers: dict[str, AnyFact],
) -> None:
    """Save which of these questions the pages do not answer. The run goes on if that fails."""
    if (read := _fingerprint(pages)) is None:
        return
    silent = [
        [product.id, Jsonb(ask.model_dump(exclude={"id"})), read, fact.note]
        for ask in asks
        if (fact := answers[ask.id]).status == "unknown" and fact.note in ai.ABOUT_THE_PAGES
    ]
    if not silent:
        return
    try:
        async with conn.transaction():
            await conn.execute("delete from not_stated where said_at <= now() - interval '7 days'")
            await conn.cursor().executemany(
                "insert into not_stated (product_id, question, pages, note) "
                "values (%s, %s, %s, %s) on conflict do nothing",  # another run was first
                silent,
            )
    except psycopg.Error as error:
        log.error("did not save what the pages of %s do not say: %s", product.id, broke(error))


def _fingerprint(pages: list[Page]) -> str | None:
    """None when a page did not load: what the others leave out may be on that one."""
    if not pages or any(page.status != "ok" for page in pages):
        return None
    read = [[page.url, "".join(section.text for section in page.sections)] for page in pages]
    return sha256(json.dumps(read).encode()).hexdigest()


def with_found(product: Product, found: Found) -> Product:
    """The product with what the run found. What the price list has settled always stays."""
    product = product.model_copy(deep=True)
    for plan in product.plans:
        limits: dict[str, Limit] = {str(i): limit for i, limit in enumerate(plan.limits)}
        prices: dict[str, Price] = {price.id: price for price in plan.prices}
        for place, fact in found.get(plan.id, {}).items():
            part, key = place.split("/", 1)
            if part == "feature":
                feature: Any = key
                new = YesNoFact.model_validate(fact)
                if _better(new, plan.features.get(feature)):
                    plan.features[feature] = new
            elif part == "price" and key in prices:
                new = MoneyFact.model_validate(fact)
                if prices[key].price and _better(new, prices[key].price):
                    prices[key].price = new
            elif part == "limit" and key in limits:
                new = NumberFact.model_validate(fact)
                if _better(new, limits[key].value):
                    limits[key].value = new
            elif part == "past" and key in limits:
                new = PastLimitFact.model_validate(fact)
                if _better(new, limits[key].past_limit):
                    limits[key].past_limit = new
    return product


def _open(fact: AnyFact | None) -> bool:
    """Two pages that disagree are an answer too: asking again would only hide it."""
    return fact is None or fact.status in ("unknown", "failed")


def _not_stated(fact: AnyFact) -> bool:
    """Any other note is a person's reason to leave an amount out, such as "sold in steps of
    10 GiB". The AI could prove a number there, but the bill would come out wrong."""
    return _open(fact) and (fact.status == "failed" or fact.note in (None, _NOT_STATED))


def _better(new: AnyFact, old: AnyFact | None) -> bool:
    # A page that would not load today says less than one that was read and did not say. And one
    # that still does not say it, says less than the list's own note about why.
    noted = old is not None and old.status == new.status == "unknown" and old.note
    return old is None or (_open(old) and new.status != "failed" and not noted)


def _without_a_bill(product: Product, request: RunRequest) -> set[str]:
    """Plans whose bill is unknown at any size, since changing the size later asks nothing."""
    now, sizes = datetime.now(UTC), sizes_for(request.category, request.project)
    return {
        result.plan_id
        for size in [request.size, *sizes]
        for result in rules.decide(
            [product], DecisionInputs(category=request.category, needs=[], size=size), sizes, now
        ).results
        if result.bill.missing
    }


def _price_question(price: Price) -> str:
    per = f" Per {price.per}." if price.kind != "usage" else ""
    return f"What is the price of: {price.label}?{per}"
