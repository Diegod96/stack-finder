import argparse
from contextlib import nullcontext
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest

from stack_finder.prices import cli, read, store

from .conftest import PRICES, Web


@pytest.mark.parametrize(
    ("quote", "currency"),
    [
        ("a $30", "USD"),
        ("A $30", "USD"),
        ("A$30", "AUD"),
        ("CA$30", "CAD"),
        ("$30 CAD", "CAD"),
        ("CAD $30", "CAD"),
        ("US$30", "USD"),
        ("$30 USD", "USD"),
        ("€30", "EUR"),
        ("30 EUR", "EUR"),
        ("$30 EUR", "EUR"),
        ("CA$30 USD", None),
        ("€30 USD", None),
        ("USD 30 CAD", None),
        ("$30 or €8", "USD"),
        ("CAD 8 or $30", "USD"),
        ("$30 EUR 8", "USD"),
        ("$30 CAD 8 GB", "CAD"),
        ("$30 CAD 8GiB", "CAD"),
        ("$30 CAD 2 vCPUs", "CAD"),
        ("$30 CAD 10 users", "CAD"),
        ("$30 CAD 8/month", "USD"),
        ("$8 CAD 30 GB", None),
        ("$30 CAD or $8 USD", "CAD"),
        ("$30.50", None),
        ('"monthly_cost": 30, "currency": "CAD"', "CAD"),
        ("3,000¢", "USD"),
    ],
)
def test_currency_belongs_to_one_amount(quote: str, currency: str | None) -> None:
    for code in ("USD", "CAD", "EUR", "AUD"):
        assert read.says(quote, Decimal(30), code) == (code == currency)


@pytest.mark.parametrize(
    ("source", "quote", "currency", "ok"),
    [
        ('{"name":"Small","monthly":"$30","currency":"CAD"}', "$30", "USD", False),
        ('{"name":"Small","currency":"CAD","monthly":"$30"}', "$30", "USD", False),
        ('{"name":"Small","monthly":30,"currencyCode":"CAD"}', '"monthly":30', "USD", False),
        ('{"name":"Small","currencyCode":"CAD","monthly":30}', '"monthly":30', "USD", False),
        ('{"name":"Small","monthly":"$30","currencyCode":"USD"}', "$30", "USD", True),
        ('{"name":"Small","currencyCode":"USD","monthly":30}', '"monthly":30', "USD", True),
        (
            '{"name":"Small","currencyCode":"CAD","monthly":"$30"}',
            '"currencyCode":"CAD","monthly":"$30"',
            "CAD",
            True,
        ),
        (
            '{"name":"Small","monthly":"$30","support":{"currencyCode":"KWD","monthly":8}}',
            "$30",
            "USD",
            True,
        ),
        (
            '{"name":"Small","support":{"currencyCode":"KWD","monthly":8},"monthly":"$30"}',
            "$30",
            "USD",
            True,
        ),
        ("Small costs CA**$30**", "$30", "USD", False),
        ("Small costs **CA**$30", "$30", "USD", False),
        ("Small costs CA**$30**", "CA$30", "CAD", True),
        ("Small costs US**$30**", "$30", "USD", True),
        ("Small has A **$30** fee", "$30", "USD", True),
        ("Small costs $30 CAD 8 GB", "$30", "USD", False),
        ("Small costs $30 CAD 8 GB", "$30 CAD", "CAD", True),
        ("Small costs $30 USD 8 GB", "$30", "USD", True),
        ("Small costs 8 GB CAD $30", "$30", "USD", False),
        ("Small costs $30. Support costs KWD 8.", "$30", "USD", True),
        ("Small support costs KWD 8. Base costs $30.", "$30", "USD", True),
        ("Small costs $30 JPY 8/month for support", "$30", "USD", True),
        ("Small support costs JPY 8/month and base costs $30", "$30", "USD", True),
        (
            '{"name":"Small","price":{"monthly":30,"currency":"CAD"}}',
            '"price":{"monthly":30',
            "USD",
            False,
        ),
        (
            '{"name":"Small","monthly":30,"upgrade":{"name":"Big"},"currency":"CAD"}',
            '"monthly":30',
            "USD",
            False,
        ),
        (
            '{"name":"Small","currency":"CAD","upgrade":{"name":"Big"},"monthly":30}',
            '"monthly":30',
            "USD",
            False,
        ),
        (
            '{"name":"Small","monthly":30,"support":{"currency":"CAD","monthly":8}}',
            '"monthly":30,"support":{"currency":"CAD","monthly":8}',
            "CAD",
            False,
        ),
        (
            '{"name":"Small","monthly":30,"support":{"currency":"CAD","monthly":8}}',
            '"monthly":30,"support":{"currency":"CAD","monthly":8}',
            "USD",
            True,
        ),
        ('{"name":"Small","monthly":30,"note":"}","currency":"CAD"}', '"monthly":30', "USD", False),
        (
            '{"name":"Small","price":{"monthly":30,"currency":"CAD"}}',
            '"price":{"monthly":30,"currency":"CAD"',
            "CAD",
            True,
        ),
        ("Small costs $30 USD", "$30 USD", "USD", True),
        ("Small has a $30 monthly fee", "A$30", "AUD", False),
        ("Small costs $8 or A$30", "$8 or A$30", "AUD", True),
        ("Small costs $8 or a $30 monthly fee", "$8 or a $30", "USD", True),
        ("| Plan | Extra | Price |\n|---|---|---|\n| Small | CAD | $30 |", "$30", "USD", True),
        ("| Plan | Extra | Price |\n|---|---|---|\n| Small | CAD | $30 |", "CAD $30", "CAD", False),
        ("Small has a $30 monthly fee", "$30", "USD", True),
        ("Small has a $30 monthly fee", "a $30", "AUD", False),
        ("Small has A $30 monthly fee", "$30", "USD", True),
        ("Small has A $30 monthly fee", "A $30", "AUD", False),
        ("Small costs A$30", "$30", "USD", False),
        ("Small costs A$30", "A$30", "AUD", True),
        (
            "| Plan | Price | Support |\n|---|---|---|\n| Small | $30 | EUR 8 |",
            "$30 EUR",
            "EUR",
            False,
        ),
        ("| Plan | Price | Support |\n|---|---|---|\n| Small | $30 | EUR 8 |", "$30", "USD", True),
        (
            "| Plan | Price | Support |\n|---|---|---|\n| Small | $30 | EUR 8 |",
            "$30 EUR 8",
            "USD",
            True,
        ),
        (
            "| Plan | Price | Support |\n|---|---|---|\n| Small | A$30 | EUR 8 |",
            "$30",
            "USD",
            False,
        ),
        ("| Plan | Price | Support |\n|---|---|---|\n| Small | $30 EUR | 8 |", "$30", "USD", False),
        ("Small costs CA$30", "$30", "USD", False),
        ("Small costs CA$30 USD", "30 USD", "USD", False),
        ("Small costs CA$30 CAD", "30 CAD", "CAD", True),
        ("Small costs $30 CAD", "$30 CAD", "CAD", True),
        ("Small costs €30", "€30", "EUR", True),
        ("Small costs $30 EUR", "$30 EUR", "EUR", True),
        ("Small costs $30 CAD", "$30 CAD", "USD", False),
        ("Small costs CA$30", "CA$30", "CAD", True),
        ("Small costs $30 CAD", "Small costs $30", "USD", False),
        ("Small costs $30 EUR", "$30", "USD", False),
        ("Small costs $30 USD", "$30", "USD", True),
        ("Small costs **$30** cad.", "$30", "USD", False),
        ("Small costs USD $30 CAD", "USD $30", "USD", False),
        ("Small costs $30 CAD. Support costs $30 USD.", "$30", "USD", False),
        ("Small costs $30 USD. Support costs $30 CAD.", "Small costs $30", "USD", True),
        ("Small costs $30. Support costs CA$9.", "$30", "USD", True),
        ("Small costs 3,000¢", "3,000¢", "USD", True),
        ("Small costs 3,000¢ CAD", "3,000¢", "USD", False),
        ('{"name":"Small","monthly":30,"currency":"CAD"}', '"monthly":30', "USD", False),
        ('{"name":"Small","currency":"EUR","monthly":30}', '"monthly":30', "USD", False),
        (
            '{"name":"Small","monthly":30,"support":{"currency":"CAD","monthly":8}}',
            '"monthly":30',
            "USD",
            True,
        ),
        (
            '{"name":"Small","monthly":30,"support":{"monthly":8},"currency":"CAD"}',
            '"monthly":30',
            "USD",
            False,
        ),
        (
            '{"name":"Small","monthly":30,"currency":"CAD"}',
            '"monthly":30,"currency":"CAD"',
            "CAD",
            True,
        ),
        ('{"name":"Small","monthly":30}', '"monthly":30', "USD", True),
        (
            '[{"name":"Small","monthly":30},{"name":"Big","monthly":30,"currency":"CAD"}]',
            '"monthly":30',
            "USD",
            True,
        ),
        (
            "| Price | Big | Small |\n|---|---|---|\n| Base | $30 | $30 CAD |",
            "Base | $30",
            "USD",
            False,
        ),
        (
            "| Price | Big | Small |\n|---|---|---|\n| Base | $30 CAD | $30 |",
            "Base | $30",
            "USD",
            True,
        ),
    ],
)
async def test_correct_checks_the_original_price_before_writing(
    web: Web, monkeypatch: pytest.MonkeyPatch, source: str, quote: str, currency: str, ok: bool
) -> None:
    web.pages[PRICES] = source if source.startswith(("{", "[", "|")) else "# Small\n" + source
    plan = cli.listings()["acme-db"].product.plans[0]
    version = store.Version(7, plan, False, web.now, plan)
    original = plan.model_copy(deep=True)
    adopt, publish, rates = AsyncMock(), AsyncMock(return_value=True), AsyncMock(return_value={})
    monkeypatch.setattr(cli, "database_url", lambda: "stub")
    monkeypatch.setattr(cli, "connect", lambda _: nullcontext(object()))
    monkeypatch.setattr(cli, "page_reader", lambda _: nullcontext())
    monkeypatch.setattr(cli, "refresh_rates", rates)
    monkeypatch.setattr(store, "published", AsyncMock(return_value={plan.id: version}))
    monkeypatch.setattr(store, "adopt_file", adopt)
    monkeypatch.setattr(store, "publish", publish)
    parser = argparse.ArgumentParser()
    cli.add_commands(parser)
    args = parser.parse_args(
        ["correct", plan.id, "base", "30", currency, "--url", PRICES, "--quote", quote]
    )
    if ok:
        await cli._correct(args)
        publish.assert_awaited_once()
        assert publish.call_args.kwargs == {"replacing": version, "by_person": True}
        price = publish.call_args.args[1].prices[0].price
        assert price.value.amount == 30 and price.value.currency == currency
        assert price.evidence[0].quote == quote
    else:
        with pytest.raises(cli.CommandError, match="does not"):
            await cli._correct(args)
        publish.assert_not_awaited()
        adopt.assert_not_awaited()
        rates.assert_not_awaited()
    assert version.plan == original
