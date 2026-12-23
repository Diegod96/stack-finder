"""Works out which facts a project needs that the price list does not have, and fills them in."""

from datetime import UTC, datetime
from typing import Any

from .. import rules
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
    PastLimitFact,
    Plan,
    Price,
    Product,
    RunRequest,
    YesNoFact,
)
from ..sizes import SIZES

# By plan id, then "feature/docker", "price/base", "limit/0" or "past/0". Plain JSON.
type Found = dict[str, dict[str, Any]]

_NOT_STATED = "The page does not say"  # the price list's own words for it

# A quote only counts as proof when it holds these words, so they are the vendors' usual ones.
_FEATURES: dict[Feature, str] = {
    "postgres": "support Postgres",
    "mysql": "support MySQL",
    "session_locks": "support session-level advisory locks",
    "listen_notify": "support LISTEN/NOTIFY",
    "pgvector": "support pgvector",
    "backups": "support backups",
    "always_on": "run continuously",
    "docker": "support Docker",
    "websockets": "support WebSockets",
    "background_workers": "support background workers",
    "persistent_disk": "support a persistent disk",
    "root_access": "support root access",
    "public_ipv4": "support a public IPv4 address",
    "us_region": "support a US region",
    "eu_region": "support an EU region",
}
_METRICS: dict[Metric, str] = {
    "memory_gb": "memory in GB",
    "vcpu": "vCPU",
    "storage_gb": "storage in GB",
    "transfer_gb": "outbound transfer in GB per month",
    "active_hours": "running hours per month",
}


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
                    question = f"Does the {plan.name} plan {_FEATURES[feature]}?"
                    self._add(plan, f"feature/{feature}", question, "yes_no")
            # "Pro" in three sizes: a page's answer for "Pro" could be about another size.
            if names.count(plan.name) == 1:
                self._ask_amounts(plan, request, plan.id in no_bill)

    def _ask_amounts(self, plan: Plan, request: RunRequest, no_bill: bool) -> None:
        where = f" In {plan.region}." if plan.region else ""
        ignored = "storage_gb" if request.category == "app_hosting" else None  # as in rules/
        asks: list[tuple[str, str, str]] = []
        for price in plan.prices:
            if price.metric is not None and price.metric == ignored:
                continue
            if no_bill and _not_stated(price.price):
                asks.append((f"price/{price.id}", _price_question(price) + where, "money"))
        for i, limit in enumerate(plan.limits):
            words = _METRICS[limit.metric]
            if limit.metric == ignored:
                continue
            if (no_bill or limit.past_limit is None) and _not_stated(limit.value):
                # A plan can have an included amount and a ceiling for the same thing.
                ceiling = limit.past_limit and limit.past_limit.value in ("cutoff", "pause")
                question = f"{'Maximum' if ceiling else 'Included'} {words}?"
                asks.append((f"limit/{i}", question, "number"))
            if no_bill and limit.past_limit and _not_stated(limit.past_limit):
                question = f"What happens past the limit of {words}?"
                asks.append((f"past/{i}", question, "past_limit"))
        questions = [question for _, question, _ in asks]
        for place, question, answer in asks:
            # When two facts would share a question, its answer could be about either one.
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
                if _better(new, prices[key].price):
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
    # A page that would not load today says less than one that was read and did not say.
    return old is None or (_open(old) and new.status != "failed")


def _without_a_bill(product: Product, request: RunRequest) -> set[str]:
    """Plans whose bill is unknown at any size, since changing the size later asks nothing."""
    now = datetime.now(UTC)
    return {
        result.plan_id
        for size in [request.size, *SIZES]
        for result in rules.decide(
            [product], DecisionInputs(category=request.category, needs=[], size=size), SIZES, now
        ).results
        if result.bill.missing
    }


def _price_question(price: Price) -> str:
    per = f" Per {price.per}." if price.kind != "usage" else ""
    return f"What is the price of: {price.label}?{per}"
