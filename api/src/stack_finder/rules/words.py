"""How numbers and facts read in sentences. The only place anything is rounded."""

from decimal import ROUND_HALF_UP, Context, Decimal
from fractions import Fraction
from typing import Any

from ..shapes import Category, Fact, Metric, Plan, Product

METRIC_NAMES: dict[Metric, str] = {
    "memory_gb": "Memory",
    "vcpu": "Processor",
    "storage_gb": "Storage",
    "transfer_gb": "Data transfer",
    "active_hours": "Busy hours",
    "monthly_users": "Monthly users",
    "teams": "Teams",
    "sso_connections": "Company sign-in",
    "sso_users": "People signing in through a company",
    "payments": "Payments",
    "payment_usd": "Average payment",
    "emails": "Emails",
    "emails_per_day": "Daily emails",
    "input_mtok": "Input tokens",
    "output_mtok": "Output tokens",
    "prompt_ktok": "Longest prompt",
}
_UNITS: dict[Metric, tuple[str, str]] = {
    "memory_gb": (" GB", " of memory"),
    "vcpu": (" processors", ""),
    "storage_gb": (" GB", " of storage"),
    "transfer_gb": (" GB", " of data transfer"),
    "active_hours": (" hours", " of busy time"),
    "monthly_users": (" users", " a month"),
    "teams": (" teams", ""),
    "sso_connections": (" companies", " with their own sign-in"),
    "sso_users": (" people", " signing in through a company"),
    "payments": (" payments", " a month"),
    "payment_usd": ("", " for an average payment"),
    "emails": (" emails", " a month"),
    "emails_per_day": (" emails", " in one day"),
    "input_mtok": (" million input tokens", " a month"),
    "output_mtok": (" million output tokens", " a month"),
    "prompt_ktok": (" thousand tokens", " in one prompt"),
}
_ONE: dict[Metric, str] = {
    "monthly_users": " user",
    "teams": " team",
    "sso_connections": " company",
    "sso_users": " person",
    "payments": " payment",
    "emails": " email",
    "emails_per_day": " email",
}
# Things nobody has half of. The rest is given with two decimals.
COUNTED = tuple(_ONE)

# Said with every answer, so nobody reads more into it than was compared.
NOT_COMPARED: dict[Category, str] = {
    "ai_models": "This compares price, limits and stated features, not how good the answers are."
}

# Said when a plan that may win was left out for something we do not know.
PROVEN = "proven to fit"

_GIB = Fraction("1.073741824")

# Enough digits to be exact for any real price. A third of a cent still has to stop somewhere.
_DIGITS = Context(prec=50)


def to_decimal(value: Fraction) -> Decimal:
    return _DIGITS.divide(Decimal(value.numerator), Decimal(value.denominator))


def dollars(value: Fraction) -> str:
    """As on the page: half a cent rounds up, and a bill that is not zero never reads as zero."""
    if 0 < value < Fraction(1, 200):
        return "under $0.01"
    return f"${to_decimal(value).quantize(Decimal('0.01'), ROUND_HALF_UP):,}"


def _number(value: Fraction) -> str:
    number = f"{to_decimal(value):,f}"
    return number.rstrip("0").rstrip(".") if "." in number else number


def short(metric: Metric, value: Fraction) -> str:
    """0.5 GB, or 53.69 GB (50 GiB) when the vendor counts in GiB"""
    gib = value / _GIB
    if metric in ("storage_gb", "transfer_gb") and value and gib.denominator in (1, 2, 4):
        return f"{to_decimal(value):,.2f} GB ({_number(gib)} GiB)"
    if metric == "payment_usd":
        return dollars(value)
    if metric == "prompt_ktok" and value >= 1000:
        return f"{_number(value / 1000)} million tokens"
    unit = _ONE[metric] if value == 1 and metric in _ONE else _UNITS[metric][0]
    return _number(value) + unit


def full(metric: Metric, value: Fraction) -> str:
    """0.5 GB of storage"""
    return short(metric, value) + _UNITS[metric][1]


def counted_too(
    plans: list[Plan],
    usage: dict[Metric, Fraction],
    seen: dict[Metric, Fraction],
    processes: int,
    processes_seen: int = 1,
) -> str:
    """What a must adds to these bills past the amounts that the person has seen: "1 company with
    their own sign-in". Only what one of the plans limits or charges for."""
    lines = [line for plan in plans for line in (*plan.limits, *plan.prices)]
    listed = {line.metric for line in lines}
    added = [full(m, use) for m, use in usage.items() if m in listed and use > seen[m]]
    if processes > processes_seen and any(p.per_process for x in plans for p in x.prices):
        added.append(f"{processes} processes of the same size")
    return " and ".join(added)


def plan_name(product: Product, plan: Plan) -> str:
    """Vendors often put their own name in the plan's name. Do not say it twice."""
    if plan.name.split()[:1] == product.name.split()[:1]:
        return plan.name
    return f"{product.name} {plan.name}"


def not_proven(subject: str, fact: Fact[Any]) -> str:
    if fact.status == "failed":
        return f"{subject} is unknown because the page could not be read"
    if fact.status == "conflict":
        return f"{subject} is unclear because the vendor's pages disagree"
    return f"{subject} is not stated"
