"""Layouts copied from real pricing pages: Neon, Render, Hetzner, PlanetScale and Linode."""

from datetime import UTC, datetime

import pytest

from stack_finder.reader import check_quote, quote_locations, quote_tails, table_quote_tails, tokens
from stack_finder.reader.text import price_tokens, split_sections
from stack_finder.shapes import Page, ReaderSettings


def page(markdown: str) -> Page:
    return Page(
        url="https://a.example.com",
        settings=ReaderSettings(),
        status="ok",
        sections=split_sections(markdown),
        fetched_at=datetime.now(UTC),
    )


COLUMNS = """# Pricing

## Plans at a glance

| Feature | Free | Pro | Pro Plus |
| ------- | :--: | --- | -------- |
| Price | $0/month | **$25**/month | $50/month |
| Storage | 1 GB | [10 GB](https://a.example.com/disk) | 100 GB |
| Transfer | 5 GB | 50 GB | |

## Pro

$25 /mo + [compute](https://a.example.com/pricing#compute)

- 7 days of backups

### Limits

Up to 8 databases

## Pro Plus

$50 /mo. Everything in the Pro plan, plus 30 days of backups

## Questions

On the Pro plan, extra storage is $0.30 per GB. Pro Plus includes phone support.
"""


@pytest.mark.parametrize(
    ("quote", "plan", "problem"),
    [
        ("$25/month", "Pro", None),
        ("$25/month", "Pro Plus", "wrong_plan"),
        ("$50/month", "Pro", "wrong_plan"),
        ("$50/month", "Pro Plus", None),
        ("Storage | 10 GB", "Pro", None),
        ("Storage | 100 GB", "Pro", "not_on_page"),
        ("Storage 100 GB", "Pro Plus", None),
        ("| Storage | 1 GB | 10 GB | 100 GB |", "Pro", "wrong_plan"),
        ("Transfer | 5 GB | 50 GB", "Pro", "wrong_plan"),  # a merged cell may have moved the row
        ("7 days of backups", "Pro", None),
        ("7 days of backups", "pro plan", None),
        ("7 days of backups", "Pro Plus", "wrong_plan"),
        ("30 days of backups", "Pro", "wrong_plan"),
        ("the Pro plan, plus 30 days of backups", "Pro", "wrong_plan"),
        ("Up to 8 databases", "Pro", None),
        ("Up to 8 databases", "Free", "wrong_plan"),
        ("On the Pro plan, extra storage is $0.30 per GB", "Pro", None),
        ("Pro Plus includes phone support", "Pro Plus", None),
        ("Pro Plus includes phone support", "Pro", "wrong_plan"),
        ("$25 /mo + compute", "Pro", None),
        ("$2", "Pro", "not_on_page"),
        ("$25 per month", "Pro", "not_on_page"),
        ("$0.3", None, "not_on_page"),
        ("Up to 8 databases", None, None),
        ("| --- |", None, "not_on_page"),
        ("", None, "not_on_page"),
        ("7 days of backups", "plan", "wrong_plan"),
    ],
)
def test_plans_in_columns_and_headings(quote: str, plan: str | None, problem: str | None) -> None:
    result = check_quote(quote, page(COLUMNS), plan)
    assert (result.ok, result.problem) == (problem is None, problem)


ROWS = """### Services

| CPU | RAM | Instance ID | Price |
| --- | --- | --- | --- |
| Free ([limits](https://a.example.com/free)) | 512 MB | free | $0/month |
| 2 CPU | 4 GB | 2c-4g | $85/month |
| 8 GB | 2c-8g | $135/month | |

### Add-ons

| Add-on | Price |
| --- | --- |
| Certificates | Free |

### Sizes

| SKU | Kind | Price |
| --- | --- | --- |
| PS-10 | arm64 | $30 |
| PS-10 | x86-64 | $39 |
| PS-100 | arm64 | $300 |

### More sizes

| | | | |
| --- | --- | --- | --- |
| Free | $0/month | 512 MB RAM | free |
| 1 CPU | $7/month | 512 MB RAM | 1c-1g |
| 1 CPU | $25/month | 2 GB RAM | 1c-2g |

## Pro

| Plan | Price |
| --- | --- |
| Pro | $5 |
| Pro Plus | $9 |
"""


@pytest.mark.parametrize(
    ("quote", "plan", "ok"),
    [
        ("$85/month", "2c-4g", True),
        ("$135/month", "2c-8g", True),
        ("$135/month", "2c-4g", False),
        ("$0/month", "Free", True),
        ("$7/month", "Free", False),
        ("Certificates | Free", "Free", False),
        ("$30", "PS-10 arm64", True),
        ("$39", "PS-10 arm64", False),
        ("$300", "PS-10", False),
        ("$25/month", "1c-2g", True),
        ("$25/month", "1c-1g", False),
        ("$5", "Pro", True),
        ("$9", "Pro", False),
    ],
)
def test_plans_in_rows(quote: str, plan: str, ok: bool) -> None:
    assert check_quote(quote, page(ROWS), plan).ok is ok


def test_plan_name_must_end_at_a_cell_boundary() -> None:
    sizes = page(r"""## Sizes

| SKU | Kind | Region | Price |
| --- | --- | --- | --- |
| PS-10 | arm64 | US West | $30 |
| PS-10 | | US West | $31 |
| PS-10 | arm64 | US West Plus | $32 |
| PS-10 | arm64 \| US West | | $33 |
""")
    assert check_quote("US West | $30", sizes, "PS-10 arm64 US West").section == "Sizes"
    assert check_quote("$31", sizes, "PS-10 US West").ok
    assert check_quote("$31", sizes, "PS-10 arm64 US West").problem == "wrong_plan"
    assert check_quote("$32", sizes, "PS-10 arm64 US West").problem == "wrong_plan"
    assert check_quote("$33", sizes, "PS-10 arm64").problem == "wrong_plan"


def test_price_tokens_preserve_prefix_spacing_and_markdown() -> None:
    source = "a **$30** fee or A**$30** or XX$30"
    assert price_tokens(source, 0) == "a $ 30 fee or a$ 30 or xx$ 30"
    assert price_tokens(source, 1, 2) == "$"
    assert price_tokens(source, 6, 7) == "a$"
    assert price_tokens("or[$240](https://example.org)/year", 0) == "or $ 240 / year"
    assert price_tokens("vs`$240`/year", 0) == "vs $ 240 / year"


def test_table_quote_tails_stay_in_the_quoted_plans_cell() -> None:
    source = page("""| Feature | Team | Pro |
| --- | --- | --- |
| Price (USD) | 240/month | 240/year |

| Plan | Feature | Rate | Support |
| --- | --- | --- | --- |
| Pro | Price (USD) | 240/user/year | 240/month |
| Team | Price (USD) | 240/month | 240/year |
""")
    assert list(table_quote_tails("Price (USD) 240", source, "Pro")) == ["/ year", "/ user / year"]
    assert list(table_quote_tails("Price (USD) | 240/month", source, "Team")) == ["", ""]
    assert list(table_quote_tails("Price (USD) 240", source, "Pro Plus")) == []


def test_table_under_plan_keeps_cell_order() -> None:
    fees = page("## Pro\n\nCurrency | Fee\n--- | ---\nUSD | $1\nEUR | €2\n")
    assert check_quote("EUR | €2", fees, "Pro").section == "Pro"
    assert check_quote("USD | €2", fees, "Pro").problem == "not_on_page"
    assert check_quote("EUR | €2", fees, "Pro Plus").problem == "wrong_plan"


def test_server_cards_without_headings() -> None:
    text = "## Servers\n\nCPX02\n\n1 GB\n\n€ 5.49\n\nCPX12\n\n2 GB\n\n€ 9.99\n\n"
    text += "### Notes\n\nExcl. VAT\n"
    cards = page(text)
    assert "".join(s.text for s in cards.sections) == text
    assert check_quote("€ 9.99", cards, "CPX12").section == "CPX12"
    assert check_quote("€ 9.99", cards, "CPX02").problem == "wrong_plan"
    assert check_quote("Excl. VAT", cards, "CPX12").problem == "wrong_plan"


def test_json_source() -> None:
    api = page(
        '{"data": [{"id": "nano-1", "label": "Nano 1GB", "price": {"monthly": 5.0},'
        ' "note": "a } in \\"text\\""}, {"id": "std-2", "label": "Standard 2GB",'
        ' "price": {"monthly": 12.0}}], "pro": {"monthly": 40}}'
    )
    assert len(api.sections) == 1 and api.sections[0].heading is None
    assert check_quote('"monthly": 5.0', api, "Nano 1GB").ok
    assert check_quote('"monthly": 5.0', api, "nano-1").ok
    assert check_quote('"monthly": 12.0', api, "Nano 1GB").problem == "wrong_plan"
    assert check_quote('"monthly": 1', api, "Standard 2GB").problem == "not_on_page"
    assert check_quote('"monthly": 40', api, "Pro").ok
    assert check_quote('"monthly": 12.0', api, None).ok


def test_json_quote_tails_stop_at_the_value_and_respect_nested_plan_names() -> None:
    source = page(
        '{"Pro":{"price":"$240/month/user","support":"$240/year",'
        '"upgrade":{"name":"Plus","price":"$240/day"}},"Team":{"price":"$240/year"}}'
    )
    assert list(quote_tails('"price":"$240', source, "Pro")) == ["/ month / user"]
    assert list(quote_tails("$240/month/user", source, "Pro")) == [""]
    assert list(quote_tails("$240", source, "Team")) == ["/ year"]
    assert list(quote_tails("$240", source, "Free")) == []


def test_sections_know_their_headings_and_ignore_code() -> None:
    text = "Intro\n\n# A\n\n## B\n\n```sh\n# not a heading\n```\n\n### C\nx\n## [D](https://d)\ny"
    sections = split_sections(text)
    assert "".join(s.text for s in sections) == text
    assert [(s.heading, s.parents) for s in sections] == [
        (None, []),
        ("A", []),
        ("B", ["A"]),
        ("C", ["A", "B"]),
        ("D", ["A"]),
    ]


@pytest.mark.parametrize(
    ("text", "quote", "plan"),
    [
        ("## Pro\n$10/month. Pro Plus costs $50/month.", "$50/month", "Pro"),
        ("## Pro\n$10/month\n### Business\n$99/month", "$99/month", "Pro"),
        ("## Pro\n$10/month. Pro Plus costs\n$50/month.", "$50/month", "Pro"),
        ("## Pro\n### Business pricing\n$99/month", "$99/month", "Pro"),
        ("## Pro\n| Metric | Team | Big |\n|---|---|---|\n| Price | $9 | $99 |", "$99", "Pro"),
        (
            "| Fee | Plan | Price | Notes |\n|---|---|---|---|\n| Free | Big | $99 | |",
            "$99",
            "Free",
        ),
        (
            '{"name":"Pro","monthly":10,"upgrade":{"tier":"Plus","monthly":50}}',
            '"monthly":50',
            "Pro",
        ),
        ("## Pro\n| Plan | Price |\n|---|---|\n| Business | $99 |", "$99", "Pro"),
        ("## Pro\n| | Team | Business |\n|---|---|---|\n| Price | $9 | $99 |", "$99", "Pro"),
        ("| Setup fee | Plan | Price |\n|---|---|---|\n| Free | Business | $99 |", "$99", "Free"),
        ("| Feature | Free | Pro |\n|---|---|---|\n| Backups | Yes | No |", "Backups", "Pro"),
        (
            '{"name":"Pro","monthly":10,"upgrade":{"name":"Plus","monthly":50}}',
            '"monthly":50',
            "Pro",
        ),
    ],
)
def test_another_plan_nearby_is_not_this_plan(text: str, quote: str, plan: str) -> None:
    assert check_quote(quote, page(text), None).ok
    assert check_quote(quote, page(text), plan).problem == "wrong_plan"


def test_a_subheading_that_only_describes_the_plan_still_counts() -> None:
    text = "## Pro\n\n### What's included\n\n- 5 seats\n- 10 GB\n"
    assert check_quote("10 GB", page(text), "Pro").ok


def test_repeated_quotes_can_belong_to_a_later_sentence() -> None:
    text = "## Pro\n" + "Pro Plus costs money. " * 100
    assert check_quote("costs", page(text), "Pro").problem == "wrong_plan"
    assert check_quote("costs", page(text + "Pro costs less."), "Pro").section == "Pro"


@pytest.mark.parametrize(
    ("body", "ok"),
    [
        ("Intro. Pro Plus Legacy costs more.", False),
        ("Intro! Pro Plus\nLegacy costs more.", False),
        ("Intro? Pro Plus Legacy\n\nCosts more.", True),
        ("Intro. Costs more on Pro Plus", True),
    ],
)
def test_multiword_plan_in_prose(body: str, ok: bool) -> None:
    assert check_quote("costs more", page("## Pro Plus\n" + body), "Pro Plus").ok is ok


def test_quote_spanning_sentences_checks_both_for_other_plans() -> None:
    text = "## Pro\nIntro. Pro Plus costs more. Support is included."
    assert check_quote("more. Support", page(text), "Pro").problem == "wrong_plan"
    assert check_quote("Support", page(text), "Pro").ok


def test_quote_locations_keep_the_actual_price_cell_and_case() -> None:
    table = page(
        "| Plan | Price | Extra |\n|---|---|---|\n| Pro | A$30 | EUR 8 |\n| Big | $30 | EUR 8 |"
    )
    assert list(quote_locations("$30 EUR", table, "Pro", 1)) == [(" A$30 ", 2)]
    assert list(quote_locations("Price $25", page(COLUMNS), "Pro", 2)) == [(" **$25**/month ", 1)]


def test_quote_locations_keep_the_parent_object_after_a_named_upgrade() -> None:
    source = '{"name":"Pro","upgrade":{"name":"Big","monthly":30},"monthly":30}'
    assert list(quote_locations('"monthly":30', page(source), "Pro", 4)) == [
        (source, len(tokens(source)) - 2)
    ]
