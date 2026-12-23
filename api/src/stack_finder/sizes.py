"""The three starting sizes. These are assumptions, shown on the page and editable."""

from decimal import Decimal

from .shapes import Estimate, Size


def _about(low: str, value: str, high: str) -> Estimate:
    return Estimate(low=Decimal(low), value=Decimal(value), high=Decimal(high))


SIZES: list[Size] = [
    Size(
        name="demo",
        label="Demo",
        usage={
            "memory_gb": _about("0.25", "0.25", "0.5"),
            "vcpu": _about("0.01", "0.05", "0.1"),
            "storage_gb": _about("0.1", "0.3", "1"),
            "transfer_gb": _about("0.2", "1", "3"),
            "active_hours": _about("30", "90", "200"),
        },
    ),
    Size(
        name="side_project",
        label="Side project",
        usage={
            "memory_gb": _about("0.5", "0.5", "1"),
            "vcpu": _about("0.05", "0.1", "0.25"),
            "storage_gb": _about("0.5", "2", "8"),
            "transfer_gb": _about("2", "8", "30"),
            "active_hours": _about("100", "270", "730"),
        },
    ),
    Size(
        name="launch",
        label="Launch",
        usage={
            "memory_gb": _about("1", "2", "4"),
            "vcpu": _about("0.25", "0.5", "1"),
            "storage_gb": _about("5", "20", "60"),
            "transfer_gb": _about("40", "150", "600"),
            "active_hours": _about("500", "730", "730"),
        },
    ),
]
