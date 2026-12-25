"""What happens past a limit must be in the quotes. The size of the limit alone does not say it."""

import re
from collections import defaultdict

import pytest

from stack_finder.ai.proof import (
    _BEHAVIOR,  # pyright: ignore[reportPrivateUsage]
    _past_limit,  # pyright: ignore[reportPrivateUsage]
)
from stack_finder.prices.vendors import listings
from stack_finder.reader import plain

# The rule for AI answers is strict and turns down true quotes, such as any with "not". These are
# a person's choice, so more words count, but each still says what happens.
_MORE = {
    "cutoff": r"\b(?:fails?|fail on|hard limits|restrict\w*|interfere)\b"
    r"|\b(?:emergency mode|requires the)\b|\bno (?:monthly )?overages\b"
    r"|\breturn\w* (?:an? )?\W*4\d\d\b"
    r"|\b(?:have to|only be increased by|increase your)\W+(?:rescale|upgrad\w+|\w+ plan)\b",
    "pause": r"\bforced to sleep\b",
    "pay_as_you_go": r"\bbills you\b|\bbilled per\b|\bpay (?:only )?for\b"
    r"|[$€£]\s?\d[\d.,]*\s*(?:/|per)\s*(?:1\s)?(?!mo|year|yr)\w",
    "next_size": r"\bbilled at the next tier\b|\bupgraded to the next tier\b",
}
# With nothing in the plan, "not sold" is what happens past it.
_NOT_SOLD = r"\bnot (?:available|included)\b|\|\s*No\s*$"
# After an amount that is paid for by use, a second limit is the most you can buy.
_THE_MOST = r"\bmax(?:imum)?\b|\bup to\b"


# Being fixed in their own lists right now. Delete this with that change.
_BEING_FIXED = {
    "planetscale-postgres transfer_gb pay_as_you_go",
    "render-postgres storage_gb cutoff",
}


def says(value: str, quote: str, *, nothing: bool = False, ceiling: bool = False) -> bool:
    words = [_BEHAVIOR.get(value) if value != "pay_as_you_go" else None, _MORE[value]]
    if value == "cutoff":
        words += [_NOT_SOLD if nothing else None, _THE_MOST if ceiling else None]
    text = " ".join(plain(quote).split())
    return _past_limit(text) == {value} or any(re.search(w, text, re.I) for w in words if w)


@pytest.mark.parametrize(
    ("value", "quote", "ok"),
    [
        ("cutoff", "Organizations | 10", False),
        ("cutoff", "Enterprise Connections | 1", False),
        ("cutoff", "ADD-ON = available as paid add-on", False),
        ("cutoff", "50,000 | $3,500 | Not available", False),
        ("cutoff", "30,000+ | Contact us", False),
        ("cutoff", "Up to 25,000 monthly active users", False),
        ("cutoff", "Free databases have a fixed storage capacity of 1 GB.", False),
        ("pay_as_you_go", "Network egress beyond the included amount", False),
        ("pay_as_you_go", "Pro | $25/mo", False),
        ("next_size", "500 | $35", False),
        ("cutoff", "Once you exceed 100 teams, you will be required to upgrade.", True),
        ("cutoff", "the API returns a `429` error with `daily_quota_exceeded`", True),
        ("cutoff", "Entity limits are hard limits on entities that are enforced", True),
        ("pause", "Render automatically suspends the database", True),
        ("pay_as_you_go", "8 GB disk size per project then $0.125 per GB", True),
        ("pay_as_you_go", "Data transfer is billed per GiB on traffic leaving it.", True),
        ("next_size", "you are billed at the next tier up.", True),
    ],
)
def test_the_size_alone_is_no_proof(value: str, quote: str, ok: bool) -> None:
    assert says(value, quote) is ok


def test_every_quote_says_what_happens_past_the_limit() -> None:
    silent: defaultdict[str, set[str]] = defaultdict(set)
    for listing in listings().values():
        for plan in listing.product.plans:
            seen: set[str] = set()
            for limit in plan.limits:
                past, ceiling = limit.past_limit, limit.metric in seen
                seen.add(limit.metric)
                if past is None or past.value is None:
                    continue
                nothing = limit.value.value == 0
                if not any(
                    says(past.value, e.quote, nothing=nothing, ceiling=ceiling)
                    for e in past.evidence
                ):
                    silent[f"{listing.product.id} {limit.metric} {past.value}"].add(plan.id)
    assert not {row: plans for row, plans in silent.items() if row not in _BEING_FIXED}
