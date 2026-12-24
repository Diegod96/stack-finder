"""How numbers and facts read in sentences. The only place anything is rounded."""

from decimal import ROUND_HALF_UP, Context, Decimal
from fractions import Fraction
from typing import Any

from ..shapes import Fact, Metric, Plan, Product

METRIC_NAMES: dict[Metric, str] = {
    "memory_gb": "Memory",
    "vcpu": "Processor",
    "storage_gb": "Storage",
    "transfer_gb": "Data transfer",
    "active_hours": "Busy hours",
}
_UNITS: dict[Metric, tuple[str, str]] = {
    "memory_gb": (" GB", " of memory"),
    "vcpu": (" processors", ""),
    "storage_gb": (" GB", " of storage"),
    "transfer_gb": (" GB", " of data transfer"),
    "active_hours": (" hours", " of busy time"),
}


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
    return _number(value) + _UNITS[metric][0]


def full(metric: Metric, value: Fraction) -> str:
    """0.5 GB of storage"""
    return short(metric, value) + _UNITS[metric][1]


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
