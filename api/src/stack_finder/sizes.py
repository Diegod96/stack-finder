"""The three starting sizes. These are assumptions, shown on the page and editable."""

from decimal import Decimal

from .shapes import METRICS, Category, Estimate, Metric, Project, Size, SizeName


def _about(low: str, value: str, high: str) -> Estimate:
    return Estimate(low=Decimal(low), value=Decimal(value), high=Decimal(high))


_LABELS: dict[SizeName, str] = {
    "demo": "Demo",
    "side_project": "Side project",
    "launch": "Launch",
}
# For each amount: demo, side project, launch.
_AMOUNTS: dict[Metric, tuple[Estimate, Estimate, Estimate]] = {
    "memory_gb": (_about("0.25", "0.25", "0.5"), _about("0.5", "0.5", "1"), _about("1", "2", "4")),
    "vcpu": (
        _about("0.01", "0.05", "0.1"),
        _about("0.05", "0.1", "0.25"),
        _about("0.25", "0.5", "1"),
    ),
    "storage_gb": (_about("0.1", "0.3", "1"), _about("0.5", "2", "8"), _about("5", "20", "60")),
    "transfer_gb": (_about("0.2", "1", "3"), _about("2", "8", "30"), _about("40", "150", "600")),
    "active_hours": (
        _about("30", "90", "200"),
        _about("100", "270", "730"),
        _about("500", "730", "730"),
    ),
    "monthly_users": (
        _about("10", "50", "500"),
        _about("200", "1000", "10000"),
        _about("5000", "20000", "100000"),
    ),
    # About ten people in a team. Counted only when teams are a must.
    "teams": (_about("1", "5", "50"), _about("20", "100", "1000"), _about("500", "2000", "10000")),
    # Nobody has company customers until they say so.
    "sso_connections": (_about("0", "0", "0"), _about("0", "0", "0"), _about("0", "0", "0")),
    "sso_users": (_about("0", "0", "0"), _about("0", "0", "0"), _about("0", "0", "0")),
    "payments": (
        _about("1", "5", "20"),
        _about("10", "50", "300"),
        _about("200", "1000", "5000"),
    ),
    "payment_usd": (_about("10", "20", "50"), _about("5", "20", "50"), _about("10", "30", "100")),
    "emails": (
        _about("50", "200", "1000"),
        _about("500", "3000", "15000"),
        _about("10000", "40000", "200000"),
    ),
    "emails_per_day": (
        _about("10", "20", "100"),
        _about("50", "200", "1000"),
        _about("1000", "3000", "20000"),
    ),
    "input_mtok": (_about("0.2", "1", "5"), _about("2", "10", "50"), _about("50", "200", "1000")),
    "output_mtok": (
        _about("0.05", "0.2", "1"),
        _about("0.5", "2", "10"),
        _about("10", "40", "200"),
    ),
    "prompt_ktok": (_about("2", "8", "32"), _about("4", "16", "100"), _about("8", "32", "200")),
}

# With every amount, for the page. A decision holds only those of its own category.
SIZES: list[Size] = [
    Size(name=name, label=label, usage={metric: at[i] for metric, at in _AMOUNTS.items()})
    for i, (name, label) in enumerate(_LABELS.items())
]


def for_category(size: Size, category: Category) -> Size:
    """The same size with only the amounts this category uses."""
    return size.model_copy(update={"usage": {m: size.usage[m] for m in METRICS[category]}})


def starting_sizes(category: Category, project: Project) -> list[Size]:
    """With every amount. The memory is never less than the project's own files ask for."""
    asks = [ask.gb for ask in project.memory]
    least = Decimal(0)  # The app's memory says nothing about its database.
    if category == "server":
        least = sum(asks, least)  # Everything shares one machine.
    elif category == "app_hosting":
        least = max(asks, default=least)  # Each process gets its own.

    def raised(size: Size) -> Size:
        guess = size.usage["memory_gb"]
        memory = Estimate(
            low=max(guess.low, least),
            value=max(guess.value, least),
            # Up to twice as much, as in our own guesses.
            high=guess.high if guess.value >= least else 2 * least,
        )
        return size.model_copy(update={"usage": {**size.usage, "memory_gb": memory}})

    return [raised(size) for size in SIZES]


def sizes_for(category: Category, project: Project | None = None) -> list[Size]:
    sizes = starting_sizes(category, project) if project else SIZES
    return [for_category(size, category) for size in sizes]
