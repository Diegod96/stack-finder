"""AI models: every fact against its vendor's page, and bills worked out by hand."""

from decimal import Decimal

import pytest

from stack_finder.prices.vendors import facts, listings
from stack_finder.projects.needs import build_needs
from stack_finder.rules import decide
from stack_finder.shapes import (
    Decision,
    DecisionInputs,
    Estimate,
    Feature,
    FeatureTest,
    PlanResult,
    SizeName,
)
from stack_finder.sizes import SIZES, for_category, sizes_for

from .proof import check_fact, check_note, saved_pages

PAGES = saved_pages("ai_models_pages.md")
PRODUCTS = [x.product for x in listings().values() if x.product.category == "ai_models"]


@pytest.mark.parametrize(
    ("product", "plan", "input_usd", "output_usd", "prompt_ktok"),
    [
        ("openai", "gpt-6-luna", "0.1", "0.5", "272"),
        ("openai", "gpt-6-luna-long", "0.2", "0.75", "922"),
        ("openai", "gpt-6-1-terra", "1", "5", "272"),
        ("openai", "gpt-6-1-terra-long", "2", "7.5", "922"),
        ("openai", "gpt-6-2-sol", "2", "10", "272"),
        ("openai", "gpt-6-2-sol-long", "4", "15", "922"),
        ("claude", "haiku-5-5", "0.1", "0.5", "100"),
        ("claude", "haiku-5-5-long", "0.5", "2.5", "1000"),
        ("claude", "sonnet-5-6", "2", "10", "1000"),
        ("claude", "opus-5-6", "4", "20", "1000"),
        ("gemini", "gemini-3-5-flash-lite", "0.3", "2.5", "1048.576"),
        ("gemini", "gemini-4-hydrogen", "1.5", "7.5", "1048.576"),
        ("gemini", "gemini-helium", "1.5", "7.5", "1048.576"),
        ("mistral", "ministral-3-3b", "0.1", "0.1", "256"),
        ("mistral", "mistral-5-nano", "0.105", "0.3", "1000"),
        ("mistral", "mistral-5-flash", "0.21", "0.6", "1000"),
        ("mistral", "glm-5-3-flash", "0.15", "0.5", "1000"),
        ("mistral", "mistral-large-4", "0.7", "2.1", "1000"),
        # The busy-hour prices.
        ("deepseek", "deepseek-flash", "0.3", "1.2", "1000"),
        ("deepseek", "deepseek-v4-pro", "1.32", "3.96", "1000"),
    ],
)
def test_prices_and_limits_are_on_the_page(
    product: str, plan: str, input_usd: str, output_usd: str, prompt_ktok: str
) -> None:
    check_fact(PAGES, product, plan, "price input", (input_usd, 1), input_usd)
    check_fact(PAGES, product, plan, "price output", (output_usd, 1), output_usd)
    check_fact(PAGES, product, plan, "limit prompt_ktok", Decimal(prompt_ktok), "")


@pytest.mark.parametrize(
    ("product", "plans", "feature", "value", "words"),
    [
        ("openai", "", "image_input", True, "image"),
        ("openai", "", "tool_use", True, "function_calling"),
        ("openai", "", "structured_output", True, "structured_outputs"),
        ("openai", "", "no_training", True, "not used to train"),
        ("claude", "", "image_input", True, ""),
        ("claude", "", "tool_use", True, ""),
        ("claude", "", "structured_output", True, "every model"),
        ("claude", "", "no_training", True, "will not use your inputs or outputs"),
        ("gemini", "", "image_input", True, "Image"),
        ("gemini", "", "tool_use", True, "Function calling"),
        ("gemini", "", "structured_output", True, "Structured outputs"),
        ("gemini", "", "no_training", True, "When you use Paid Services"),
        ("mistral", "", "image_input", True, "Image input"),
        ("mistral", "", "tool_use", True, "Function Calling"),
        ("mistral", "", "structured_output", True, "Structured Outputs"),
        ("mistral", "mistral-5-nano mistral-5-flash", "no_training", False, "Preview Models"),
        ("mistral", "ministral-3-3b glm-5-3-flash", "no_training", True, "opt out"),
        ("mistral", "mistral-large-4", "no_training", True, "opt out"),
        ("deepseek", "deepseek-flash", "image_input", True, "accepts images"),
        ("deepseek", "deepseek-v4-pro", "image_input", False, "Not supported"),
        ("deepseek", "", "tool_use", True, "Tool Calls"),
        ("deepseek", "", "structured_output", True, "conforming to the given JSON Schema"),
    ],
)
def test_features_are_on_the_page(
    product: str, plans: str, feature: str, value: bool, words: str
) -> None:
    check_fact(PAGES, product, plans, f"feature {feature}", value, words)


def test_what_deepseek_does_not_say_stays_unknown() -> None:
    unknown = {
        (p.id, slot.key)
        for product in PRODUCTS
        for p in product.plans
        for slot, fact in facts(p)
        if fact.status == "unknown"
    }
    assert unknown == {
        ("deepseek/deepseek-flash", "no_training"),
        ("deepseek/deepseek-v4-pro", "no_training"),
    }


# product, plans, part of the plan, what its note must say, words its proof must hold
NOTES = [
    (
        "openai",
        "gpt-6-2-sol gpt-6-2-sol-long",
        "feature tool_use",
        "Only in the Responses API",
        "GPT-6.2 Sol support Chat Completions, but tool calling requires Responses",
    ),
    ("deepseek", "", "feature structured_output", "Only in the Responses API", "deepseek-v4-pro"),
    ("gemini", "", "feature no_training", "except in the European Economic Area", "free of charge"),
    (
        "claude",
        "opus-5-6",
        "good_to_know 0",
        "only for Claude on Google Cloud",
        "available on Claude Models on Google Cloud (Anthropic managed)",
    ),
    ("claude", "opus-5-6", "good_to_know 0", "costs double", "$8 USD / MTok | $40 USD / MTok"),
    ("gemini", "", "price input", "may use only the paid tier", "Paid Tier"),
    ("gemini", "gemini-4-hydrogen gemini-helium", "price input", "extra from 12 January 2027", ""),
    ("mistral", "mistral-5-nano mistral-5-flash", "good_to_know 0", "for testing", "for testing"),
    (
        "mistral",
        "mistral-5-nano mistral-5-flash",
        "good_to_know 0",
        "professional use only",
        "restricted to professional use only",
    ),
    (
        "mistral",
        "mistral-5-nano mistral-5-flash",
        "good_to_know 0",
        "train its models",
        "to train its artificial intelligence models",
    ),
    (
        "mistral",
        "mistral-5-nano mistral-5-flash",
        "good_to_know 0",
        "one month's notice",
        "Public Preview | 1 month",
    ),
    (
        "mistral",
        "ministral-3-3b glm-5-3-flash mistral-large-4",
        "good_to_know 0",
        "until you turn that off",
        "your input and output data",
    ),
    *(
        ("mistral", "ministral-3-3b glm-5-3-flash mistral-large-4", where, note, words)
        for where in ("good_to_know 0", "feature no_training")
        for note, words in (
            ("“Anonymous improvement data”", "Under the Anonymous improvement data section"),
            ("Privacy", "open the Privacy menu"),
            ("does not cover the API", "toggles are separate"),
        )
    ),
    ("mistral", "glm-5-3-flash", "good_to_know 1", "one month's notice", "Third-party models"),
]


@pytest.mark.parametrize(("product", "plans", "where", "note", "words"), NOTES)
def test_what_a_note_must_not_leave_out(
    product: str, plans: str, where: str, note: str, words: str
) -> None:
    check_note(PAGES, product, plans, where, note, words)


def at(name: SizeName, prompt_ktok: int | None = None, *must: Feature) -> Decision:
    size = for_category(next(s for s in SIZES if s.name == name), "ai_models")
    if prompt_ktok:
        n = Decimal(prompt_ktok)
        usage = {**size.usage, "prompt_ktok": Estimate(low=n, value=n, high=n)}
        size = size.model_copy(update={"usage": usage})
    checked = PRODUCTS[0].plans[0].prices_checked_at
    assert checked
    needs = [
        need.model_copy(update={"level": "must"})
        for need in build_needs({})[0]
        if isinstance(need.test, FeatureTest) and need.test.feature in must
    ]
    inputs = DecisionInputs(category="ai_models", needs=needs, size=size)
    return decide(PRODUCTS, inputs, sizes_for("ai_models"), checked)


@pytest.mark.parametrize(
    ("plan", "demo", "side_project", "launch"),
    [
        # Million tokens in and out: 1 and 0.2, then 10 and 2, then 200 and 40.
        ("openai/gpt-6-luna", "0.20", "2.00", "40.00"),  # 0.10 + 0.10, 1 + 1, 20 + 20
        ("openai/gpt-6-luna-long", "0.35", "3.50", "70.00"),  # 0.20 + 0.15, 2 + 1.50, 40 + 30
        ("claude/haiku-5-5", "0.20", "2.00", "40.00"),  # 0.10 + 0.10, 1 + 1, 20 + 20
        ("claude/haiku-5-5-long", "1.00", "10.00", "200.00"),  # 0.50 + 0.50, 5 + 5, 100 + 100
        ("claude/sonnet-5-6", "4.00", "40.00", "800.00"),  # 2 + 2, 20 + 20, 400 + 400
        ("gemini/gemini-3-5-flash-lite", "0.80", "8.00", "160.00"),  # 0.30 + 0.50, 3 + 5, 60 + 100
        ("mistral/ministral-3-3b", "0.12", "1.20", "24.00"),  # 0.10 + 0.02, 1 + 0.20, 20 + 4
        ("mistral/glm-5-3-flash", "0.25", "2.50", "50.00"),  # 0.15 + 0.10, 1.50 + 1, 30 + 20
        ("mistral/mistral-5-nano", "0.165", "1.65", "33.00"),  # 0.105 + 0.06, 1.05 + 0.60, 21 + 12
        ("mistral/mistral-large-4", "1.12", "11.20", "224.00"),  # 0.70 + 0.42, 7 + 4.20, 140 + 84
        ("deepseek/deepseek-flash", "0.54", "5.40", "108.00"),  # 0.30 + 0.24, 3 + 2.40, 60 + 48
    ],
)
def test_bills_match_the_sum_by_hand(plan: str, demo: str, side_project: str, launch: str) -> None:
    by_hand: dict[SizeName, str] = {"demo": demo, "side_project": side_project, "launch": launch}
    # The dearer price is only for long prompts.
    longest = 300 if plan.endswith("-long") else None
    for name, usd in by_hand.items():
        bill = next(r.bill for r in at(name, longest).results if r.plan_id == plan)
        assert bill.usd == Decimal(usd)


@pytest.mark.parametrize(
    ("short", "limit"),
    [("claude/haiku-5-5", 100), ("openai/gpt-6-luna", 272), ("openai/gpt-6-1-terra", 272)],
)
def test_a_longer_prompt_moves_to_the_dearer_plan(short: str, limit: int) -> None:
    def listed(prompt_ktok: int) -> dict[str, PlanResult]:
        return {r.plan_id: r for r in at("launch", prompt_ktok).results}

    # Until then the vendor charges the short price, so the long one is nobody's bill.
    before, after = listed(limit), listed(limit + 1)
    assert before[short].status == "fits" and f"{short}-long" not in before
    assert after[short].status == "fails" and after[f"{short}-long"].status == "fits"
    # A demo has short prompts, so it is billed for the vendor's cheapest plan at the short price.
    cheapest = {"claude": "claude/haiku-5-5", "openai": "openai/gpt-6-luna"}[short.split("/")[0]]
    grown = after[f"{short}-long"].growth[0]
    assert (grown.moves_to, grown.bill) == (cheapest, before[cheapest].growth[0].bill)


@pytest.mark.parametrize(
    ("prompt_ktok", "must", "pick"),
    [
        (32, ("tool_use", "structured_output", "image_input"), "mistral/ministral-3-3b"),
        (32, ("no_training",), "mistral/ministral-3-3b"),
        (256, ("no_training",), "mistral/ministral-3-3b"),
        (257, ("no_training",), "openai/gpt-6-luna"),  # 40, and GLM 5.3 Flash is 50
        (273, ("no_training",), "mistral/glm-5-3-flash"),  # GPT-6 Luna is 70 for long prompts
        (273, ("tool_use",), "mistral/mistral-5-nano"),
    ],
)
def test_the_cheapest_model_that_fits_is_the_pick(
    prompt_ktok: int, must: tuple[Feature, ...], pick: str
) -> None:
    decision = at("launch", prompt_ktok, *must)
    assert decision.pick == pick
    # A preview model may be the pick, and then the answer says what that means.
    assert ("preview model" in decision.summary) == (pick == "mistral/mistral-5-nano")
    # So does one that may train on what you send until you turn off a switch.
    switch = pick in ("mistral/ministral-3-3b", "mistral/glm-5-3-flash")
    assert ("until you turn that off" in decision.summary) == switch
