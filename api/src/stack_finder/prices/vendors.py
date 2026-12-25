"""Reads the hand-kept lists in lists/ into the shared shapes."""

import tomllib
from collections.abc import Iterator
from datetime import date, datetime
from decimal import Decimal
from functools import cache
from importlib.resources import files
from typing import Any, NamedTuple

from ..shapes import (
    METRICS,
    SIZE_METRICS,
    AnyFact,
    Category,
    Limit,
    Money,
    MoneyFact,
    NumberFact,
    PastLimitFact,
    Plan,
    Price,
    Product,
    Source,
    YesNoFact,
)

type Rates = dict[str, tuple[Decimal, date]]
"""Dollars for one unit of a currency, and the day of that rate."""

NOT_STATED = "The page does not say"

# In lists/, without .toml, in the order the tools are shown.
_LISTS = ("databases", "app_hosting", "servers", "logins", "payments", "email", "ai_models")

_GB = {
    "GB": Decimal(1),
    "GiB": Decimal("1.073741824"),
    "TB": Decimal(1000),
    "TiB": Decimal("1099.511627776"),
}
"""How many GB each `unit` in the list is."""


class Slot(NamedTuple):
    """Where a fact sits in a plan, such as ("price", "base") or ("feature", "docker")."""

    part: str
    key: str


class Listing(NamedTuple):
    product: Product
    checked: datetime
    under: dict[tuple[str, Slot], str | None]
    """The name the page gives the plan, for each fact. None checks the whole page."""
    logo_from: str | None
    """The vendor's own link to the image behind `logo_url`."""


def money(amount: Decimal, currency: str, rates: Rates) -> Money:
    if currency == "USD":
        return Money(amount=amount, currency=currency, usd=amount)
    usd, day = rates.get(currency, (None, None))
    return Money(
        amount=amount,
        currency=currency,
        usd=None if usd is None else amount * usd,
        usd_rate=usd,
        usd_rate_date=day,
    )


def shown(fact: AnyFact) -> str:
    """For a person at the command line: "24.5 USD", "20", "unknown"."""
    value = fact.value
    if isinstance(value, Money):
        return f"{value.amount.normalize():f} {value.currency}"
    return (
        f"{value.normalize():f}"
        if isinstance(value, Decimal)
        else str(fact.status if value is None else value)
    )


PRICE_PARTS = ("percent", "above", "up_to", "sold_in")
"""The facts of a price beside its amount."""


def facts(plan: Plan) -> Iterator[tuple[Slot, AnyFact]]:
    for price in plan.prices:
        if price.price:
            yield Slot("price", price.id), price.price
        for part in PRICE_PARTS:
            if fact := getattr(price, part):
                yield Slot(part, price.id), fact
    for i, limit in enumerate(plan.limits):
        yield Slot("limit", str(i)), limit.value
        if limit.past_limit:
            yield Slot("past", str(i)), limit.past_limit
    for name, feature in plan.features.items():
        yield Slot("feature", name), feature
    if plan.first_paid_price:
        yield Slot("first_paid", ""), plan.first_paid_price
    if plan.free_up_to:
        yield Slot("free_up_to", ""), plan.free_up_to
    for i, known in enumerate(plan.good_to_know):
        yield Slot("good_to_know", str(i)), known


def with_facts(plan: Plan, new: dict[Slot, AnyFact]) -> Plan:
    """The same plan with some of its facts replaced."""
    data = plan.model_dump()
    for (part, key), fact in new.items():
        value = fact.model_dump()
        if part in ("price", "percent", "above", "up_to"):
            next(p for p in data["prices"] if p["id"] == key)[part] = value
        elif part == "sold_in":
            _new_step(next(p for p in data["prices"] if p["id"] == key), value)
        elif part == "limit":
            data["limits"][int(key)]["value"] = value
        elif part == "past":
            data["limits"][int(key)]["past_limit"] = value
        elif part == "feature":
            data["features"][key] = value
        elif part == "good_to_know":
            data["good_to_know"][int(key)] = value
        else:
            data["first_paid_price" if part == "first_paid" else part] = value
    return Plan.model_validate(data)


def _new_step(price: dict[str, Any], new: dict[str, Any]) -> None:
    """`units` is one step in the vendor's units, so it grows with the step. Without a known
    step it is for one of `metric`, as when the list is loaded."""
    old, price["sold_in"] = price["sold_in"], new
    if old["value"] != new["value"]:
        price["smallest_step"] = None  # The old quote gave it
        price["units"] = price["units"] * (new["value"] or 1) / (old["value"] or 1)


@cache
def listings() -> dict[str, Listing]:
    folder = files(__package__) / "lists"
    rates = (folder / "rates.toml").read_text()
    found: dict[str, Listing] = {}
    for name in _LISTS:
        # The shared part goes last, so that a mistake is reported on its line in the list.
        more = parse(f"{(folder / f'{name}.toml').read_text()}\n{rates}")
        if twice := found.keys() & more.keys():
            raise ValueError(f"listed twice: {sorted(twice)}")
        found |= more
    return found


def offered() -> list[Category]:
    """The categories with at least one tool."""
    have = {x.product.category for x in listings().values()}
    return [category for category in METRICS if category in have]


def parse(text: str) -> dict[str, Listing]:
    data = tomllib.loads(text, parse_float=Decimal)
    rates: Rates = {name: (rate["usd"], rate["date"]) for name, rate in data["rates"].items()}
    return {raw["id"]: _listing(raw, rates) for raw in data.get("product", [])}


def _listing(raw: dict[str, Any], rates: Rates) -> Listing:
    sources = {
        name: Source.model_validate({"kind": "page"} | source)
        for name, source in raw["sources"].items()
    }
    checked: datetime = raw["checked"]
    under: dict[tuple[str, Slot], str | None] = {}

    def fact(entry: dict[str, Any], plan_id: str, slot: Slot, name: str) -> dict[str, Any]:
        quotes = [entry, *entry.get("also", [])] if "quote" in entry else []
        under[plan_id, slot] = entry.get("under", name) or None
        value = entry.get("value")
        if slot.part in ("price", "first_paid", "free_up_to") and value is not None:
            value = money(Decimal(value), entry.get("currency", "USD"), rates)
        elif slot.part in ("limit", "sold_in", "above", "up_to") and value is not None:
            value *= _GB[entry.get("unit", "GB")]
        status = entry.get("status") or ("unknown" if value is None else "verified")
        return {
            "status": status,
            "value": value,
            "evidence": [
                {
                    "quote": q["quote"],
                    "url": sources[q["from"]].url,
                    "section": q.get("section"),
                    "checked_at": checked,
                }
                for q in quotes
            ],
            "note": entry.get("note") or (NOT_STATED if status == "unknown" else None),
        }

    def price(p: dict[str, Any], plan_id: str, name: str) -> Price:
        parts = {
            part: NumberFact.model_validate(fact(p[part], plan_id, Slot(part, p["id"]), name))
            for part in PRICE_PARTS
            if part in p
        }
        sold_in = parts.get("sold_in")
        only_a_share = "percent" in p and not p.keys() & {"value", "quote", "status", "note"}
        step = sold_in.value if sold_in and sold_in.value else Decimal(1)
        return Price(
            **{k: p[k] for k in ("id", "label")},
            kind=p.get("kind", "fixed"),
            metric=p.get("metric"),
            per=p.get("per", "month"),
            units=p.get("units", 1) * step / _GB[p.get("unit", "GB")],
            offsets=p.get("offsets"),
            per_process=p.get("per_process", False),
            price=None
            if only_a_share
            else MoneyFact.model_validate(fact(p, plan_id, Slot("price", p["id"]), name)),
            percent=parts.get("percent"),
            above=parts.get("above"),
            up_to=parts.get("up_to"),
            sold_in=sold_in,
            smallest_step=p.get("smallest_step"),
        )

    def plan(entry: dict[str, Any]) -> Plan:
        others = {
            key: f"{raw['id']}/{entry[key]}"
            for key in ("eu_copy_of", "becomes", "long_prompts_of")
            if key in entry
        }
        plan_id = f"{raw['id']}/{entry['id']}"
        name = entry.get("under", entry["name"])
        prices = [price(p, plan_id, name) for p in entry["prices"]]
        limits = [
            Limit(
                metric=x["metric"],
                value=NumberFact.model_validate(fact(x, plan_id, Slot("limit", str(i)), name)),
                past_limit=None
                if x["metric"] in SIZE_METRICS
                else PastLimitFact.model_validate(
                    fact(x.get("past", {}), plan_id, Slot("past", str(i)), name)
                ),
            )
            for i, x in enumerate(entry["limits"])
        ]
        shared, own = raw.get("features", {}), entry.get("features", {})
        known = [{"under": ""} | x for x in raw.get("good_to_know", [])]
        first, free = entry.get("first_paid_price"), entry.get("free_up_to")
        return Plan(
            id=plan_id,
            name=entry["name"],
            region=entry.get("region"),
            is_free=entry.get("is_free", False),
            prices=prices,
            limits=limits,
            features={
                key: YesNoFact.model_validate(
                    fact(f, plan_id, Slot("feature", key), name if key in own else "")
                )
                for key, f in (shared | own).items()
            },
            first_paid_price=MoneyFact.model_validate(
                fact(first, plan_id, Slot("first_paid", ""), "")
            )
            if first
            else None,
            free_up_to=MoneyFact.model_validate(fact(free, plan_id, Slot("free_up_to", ""), ""))
            if free
            else None,
            good_to_know=[
                YesNoFact.model_validate(
                    fact({"value": True} | x, plan_id, Slot("good_to_know", str(i)), name)
                )
                for i, x in enumerate([*known, *entry.get("good_to_know", [])])
            ],
            **others,
            prices_checked_at=checked,
        )

    logo = raw.get("logo")
    product = Product(
        **{k: raw[k] for k in ("id", "name", "vendor", "category", "url")},
        logo_url=f"/logos/{logo['file']}" if logo else None,
        sources=list(sources.values()),
        plans=[plan(p) for p in raw["plans"]],
    )
    return Listing(product, checked, under, logo["from"] if logo else None)
