"""Every shape that crosses a folder boundary. The web page's types are generated from these.

Run `make types` after any change.
"""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    WithJsonSchema,
    model_validator,
)

# Exact in Python, a plain number in JSON.
Number = Annotated[
    Decimal,
    PlainSerializer(float, return_type=float, when_used="json"),
    WithJsonSchema({"type": "number"}),
]
Amount = Annotated[Number, Field(ge=0)]

HOURS_PER_MONTH = Decimal(730)


class Shape(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- Words used everywhere ---------------------------------------------------

Category = Literal["database", "app_hosting", "server", "logins", "payments", "email", "ai_models"]
CellStatus = Literal["verified", "unknown", "conflict", "failed"]
FailureReason = Literal["blocked", "timed_out", "empty", "error"]
# next_size: billed for the next size up, which is a plan of its own.
PastLimit = Literal["cutoff", "pause", "next_size", "pay_as_you_go", "unknown"]
# Past these the plan does not fit.
CEILINGS: tuple[PastLimit, ...] = ("cutoff", "pause", "next_size")
SizeName = Literal["demo", "side_project", "launch"]

# What a project uses and what a plan limits or charges for.
# active_hours: hours a month the project is busy, 0 to 730. vcpu: average processors in use.
# monthly_users: people who sign in at least once a month. teams: teams with an active member in
# a month, counted only when `organizations` is a must. sso_connections: companies whose
# people sign in with their own system. sso_users: the people who do. payments: a month.
# payment_usd: the average payment.
# emails: a month. emails_per_day: on the busiest day. input_mtok and output_mtok: millions of
# tokens a month. prompt_ktok: the longest prompt, in thousands of tokens.
Metric = Literal[
    "memory_gb",
    "vcpu",
    "storage_gb",
    "transfer_gb",
    "active_hours",
    "monthly_users",
    "teams",
    "sso_connections",
    "sso_users",
    "payments",
    "payment_usd",
    "emails",
    "emails_per_day",
    "input_mtok",
    "output_mtok",
    "prompt_ktok",
]

# The amounts each category uses. A size holds all of them. The order settles equal moves.
_MACHINE: tuple[Metric, ...] = ("memory_gb", "vcpu", "storage_gb", "transfer_gb", "active_hours")
METRICS: dict[Category, tuple[Metric, ...]] = {
    "database": _MACHINE,
    "app_hosting": _MACHINE,
    "server": _MACHINE,
    "logins": ("monthly_users", "teams", "sso_connections", "sso_users"),
    "payments": ("payments", "payment_usd"),
    "email": ("emails", "emails_per_day"),
    "ai_models": ("input_mtok", "output_mtok", "prompt_ktok"),
}
# How big one thing is, not how much is used. They decide what fits, never what it costs.
SIZE_METRICS: tuple[Metric, ...] = ("memory_gb", "vcpu", "prompt_ktok")
# Totals for a month already, so a price's `per` means nothing for them.
MONTHLY_TOTALS: tuple[Metric, ...] = (
    "transfer_gb",
    "active_hours",
    "payments",
    "emails",
    "input_mtok",
    "output_mtok",
)

# A plan must state these, as a limit or a usage price, or its bill is unknown.
# Free and unlimited use is a usage price of $0 with its quote.
# Other metrics count only when the plan lists them. Disk is ignored for app hosting.
KEY_METRICS: dict[Category, tuple[Metric, ...]] = {
    "database": ("storage_gb", "transfer_gb"),
    "app_hosting": ("transfer_gb",),
    "server": ("storage_gb", "transfer_gb"),
    "logins": ("monthly_users", "teams", "sso_connections"),
    "payments": ("payments",),
    "email": ("emails",),
    "ai_models": ("input_mtok", "output_mtok"),
}
# Most projects use none of these, and then a plan need not state them.
ONLY_WHEN_USED: tuple[Metric, ...] = ("teams", "sso_connections", "sso_users")

Feature = Literal[
    "postgres",
    "mysql",
    "session_locks",
    "listen_notify",
    "pgvector",
    "backups",
    "always_on",
    "docker",
    "websockets",
    "background_workers",
    "persistent_disk",
    "root_access",
    "public_ipv4",
    "us_region",
    "eu_region",
    # Logins
    "social_login",
    "passkeys",
    "mfa",
    "organizations",
    "enterprise_sso",
    # Payments
    "subscriptions",
    "usage_billing",
    "merchant_of_record",
    "marketplace_payouts",
    # Email
    "smtp",
    "email_webhooks",
    "inbound_email",
    "marketing_email",
    # AI models
    "image_input",
    "tool_use",
    "structured_output",
    "no_training",
]


# --- Facts and proof ---------------------------------------------------------


class Evidence(Shape):
    """A quote that code found on a vendor page, under the right plan."""

    quote: str = Field(min_length=1)
    url: str
    section: str | None = Field(description="Heading the quote sits under, or None for JSON data")
    checked_at: AwareDatetime


class Fact[T](Shape):
    """One table cell.

    verified: value and at least one quote. conflict: no value, at least two quotes.
    unknown: read the page, not stated. failed: could not read the page, `failure` says why.
    """

    status: CellStatus
    value: T | None = None
    evidence: list[Evidence] = []
    failure: FailureReason | None = None
    note: str | None = None

    @model_validator(mode="after")
    def _never_guess(self) -> Self:
        if (self.value is not None) != (self.status == "verified"):
            raise ValueError("only a verified fact has a value, and it must have one")
        if len(self.evidence) < {"verified": 1, "conflict": 2}.get(self.status, 0):
            raise ValueError(f"a {self.status} fact needs more evidence")
        if (self.failure is not None) != (self.status == "failed"):
            raise ValueError("a failed fact, and only a failed fact, says why it failed")
        return self


class Money(Shape):
    """The vendor's own price. `usd` is what the rules compare, never rounded.

    Without an exchange rate `usd` is None, and any bill that needs it is unknown.
    """

    amount: Amount
    currency: str = Field(pattern="^[A-Z]{3}$")
    usd: Amount | None
    usd_rate: Annotated[Number, Field(gt=0)] | None = Field(
        default=None, description="Dollars for one unit of `currency`. None when it is USD"
    )
    usd_rate_date: date | None = None

    @model_validator(mode="after")
    def _rate_is_recorded(self) -> Self:
        if self.currency == "USD":
            if self.usd != self.amount or self.usd_rate or self.usd_rate_date:
                raise ValueError("a USD price needs no exchange rate")
        elif not (self.usd is None) == (self.usd_rate is None) == (self.usd_rate_date is None):
            raise ValueError("a converted price needs its exchange rate and date")
        elif self.usd is not None and self.usd_rate is not None:
            exact = self.amount * self.usd_rate
            if abs(self.usd - exact) > exact * Decimal("1e-9"):
                raise ValueError("usd is amount times usd_rate, not rounded")
            self.usd = exact
        return self


class MoneyFact(Fact[Money]):
    pass


class NumberFact(Fact[Amount]):
    pass


class YesNoFact(Fact[bool]):
    pass


class PastLimitFact(Fact[PastLimit]):
    pass


AnyFact = MoneyFact | NumberFact | YesNoFact | PastLimitFact


# --- Tools and plans ---------------------------------------------------------


class Price(Shape):
    """One line of a bill.

    Monthly bill = max(minimums, fixed + usage - credits), never below 0 and never rounded.
    When a vendor gives an hourly price and a monthly cap, `price` is the monthly cap.

    usage: `price` x `units` x how much of `metric` is used past the plan's
    `pay_as_you_go` limit for that metric, or all of it if there is no such limit.
    With `sold_in`: `price` x `units` x how many whole steps that takes.
    With `percent`: each payment costs `price` x `units`, plus that share of `payment_usd`.
    With `above` or `up_to`: only the use between the two is charged at this price. A price
    that changes with use is one Price for each band. Use that no band covers has no known price.
    """

    id: str
    label: str
    kind: Literal["fixed", "usage", "credit", "minimum"]
    metric: Metric | None = Field(default=None, description="Set for usage only")
    per: Literal["hour", "month", "year"] = Field(
        default="month",
        description="Turned into months: hour x 730, year / 12. "
        "Ignored for MONTHLY_TOTALS, such as transfer_gb and emails",
    )
    units: Amount = Field(
        default=Decimal(1),
        description="Vendor units this plan uses, e.g. 0.25 when a price is per compute unit "
        "and this plan is a quarter of one, or 0.001 when it is per 1,000 emails. Keeps `price` "
        "equal to the quote. "
        "With `sold_in`, the vendor units in one whole step",
    )
    offsets: str | None = Field(
        default=None,
        description="Credits only: the one price id this lowers, to 0 at most. "
        "None lowers the whole bill",
    )
    per_process: bool = Field(
        default=False,
        description="App hosting: charged for each running process. Counted twice "
        "when `background_workers` is a must, for the web app and one worker",
    )
    price: MoneyFact | None = Field(
        description="None only when `percent` is the whole price",
    )
    percent: NumberFact | None = Field(
        default=None,
        description="Usage of `payments` only: the share of each payment, 2.9 for 2.9%",
    )
    above: NumberFact | None = Field(
        default=None,
        description="Usage only: this price starts past this much total use a month, counted "
        "from 0 and with what is included. If not verified, the bill is unknown",
    )
    up_to: NumberFact | None = Field(
        default=None, description="Usage only: this price ends at this much total use a month"
    )
    sold_in: NumberFact | None = Field(
        default=None,
        description="Usage only: sold in whole steps of this many, so what is charged for "
        "rounds up. 10 for storage added 10 GB at a time. If not verified, the bill is unknown",
    )
    smallest_step: Annotated[Amount, Field(gt=0)] | None = Field(
        default=None,
        description="A smaller first step, when the `sold_in` quote gives one: 1 for "
        "'1 GB or any multiple of 5 GB'. Costs its share of a whole step",
    )

    @model_validator(mode="after")
    def _metric_matches_kind(self) -> Self:
        if (self.metric is not None) != (self.kind == "usage"):
            raise ValueError("usage prices, and only usage prices, name a metric")
        if self.sold_in is not None and self.kind != "usage":
            raise ValueError("only a usage price is sold in steps")
        if self.price is None and self.percent is None:
            raise ValueError("a price has an amount, a percentage or both")
        if self.percent is not None and self.metric != "payments":
            raise ValueError("only a price for payments has a percentage")
        if (self.above or self.up_to) and self.kind != "usage":
            raise ValueError("only a usage price has a band")
        if self.sold_in and (self.percent or self.above or self.up_to):
            raise ValueError("a price sold in steps has no percentage and no band")
        start, end = (x.value if x else None for x in (self.above, self.up_to))
        if end is not None and end <= (start or 0):
            raise ValueError("a band ends after it starts")
        if self.smallest_step is not None and self.sold_in is None:
            raise ValueError("a smallest step needs `sold_in`")
        step = self.sold_in.value if self.sold_in else None
        if step is not None and not (self.smallest_step or 0) < step:
            raise ValueError("a step is above 0, and above the smallest step")
        if self.offsets is not None and self.kind != "credit":
            raise ValueError("only a credit offsets a price")
        return self


class Limit(Shape):
    """How much of `metric` a plan gives.

    A plan can have two limits on one metric: an included amount that is `pay_as_you_go`,
    and a ceiling, one of CEILINGS. SIZE_METRICS are how big one thing is, such as
    the machine, so `past_limit` is None for them. An amount above a ceiling does not fit.
    An amount above a limit whose `past_limit` is unknown means the bill is unknown.

    active_hours is always the project's busy hours. An allowance in vendor units is divided
    by the plan's units first: 100 compute-unit hours is 400 hours on a quarter-unit plan.
    The quote stays as the vendor wrote it.
    """

    metric: Metric
    value: NumberFact
    past_limit: PastLimitFact | None

    @model_validator(mode="after")
    def _machine_size_has_no_past_limit(self) -> Self:
        if (self.past_limit is None) != (self.metric in SIZE_METRICS):
            raise ValueError(f"past_limit is None for {SIZE_METRICS}, and only for them")
        return self


class Plan(Shape):
    """One thing you can buy. Plans sold in several sizes are one Plan per size."""

    id: str = Field(description="product id, slash, plan slug: neon/launch-1gb")
    name: str = Field(description="As the vendor writes it")
    region: str | None = Field(default=None, description="Set when the price depends on it")
    is_free: bool = False
    prices: list[Price] = Field(
        min_length=1,
        description="A free plan has a fixed price of $0 with its quote. "
        "A price that could not be read is still listed, as unknown or failed",
    )
    limits: list[Limit]
    features: dict[Feature, YesNoFact] = Field(
        default={}, description="A feature that is not listed is unknown"
    )
    first_paid_price: MoneyFact | None = Field(
        default=None, description="Free plans only: monthly price of the next plan up"
    )
    free_up_to: MoneyFact | None = Field(
        default=None,
        description="The whole bill is $0 up to this much a month. Past it, all of it is "
        "charged, not only the rest",
    )
    good_to_know: list[YesNoFact] = Field(
        default=[],
        description="What a person must read before they buy this plan, and no need or limit "
        "says. The sentence is the fact's `note`, and its quotes prove it. Never affects the pick",
    )
    eu_copy_of: str | None = Field(
        default=None,
        description="The plan id this one is the European price of. It takes that plan's place "
        "when Europe is a must, and is left out otherwise: the two often cost the same, "
        "and that would be a tie",
    )
    becomes: str | None = Field(
        default=None,
        description="With `free_up_to`: the plan id this one turns into once that is used up. "
        "It then no longer fits, as that plan takes over. The two cost the same, "
        "and that would be a tie",
    )
    long_prompts_of: str | None = Field(
        default=None,
        description="The plan id this one is the price for longer prompts of. It is left out "
        "while the longest prompt fits that plan, since the vendor then charges that price",
    )
    prices_checked_at: AwareDatetime | None = Field(
        description="Last time the price page was read and matched. None if never"
    )

    @model_validator(mode="after")
    def _prices_add_up(self) -> Self:
        charges = {p.id for p in self.prices if p.kind != "credit"}
        if not charges:
            raise ValueError("a plan needs a price that is not a credit")
        if len({p.id for p in self.prices}) != len(self.prices):
            raise ValueError("price ids are unique within a plan")
        if any(p.offsets is not None and p.offsets not in charges for p in self.prices):
            raise ValueError("a credit offsets a price on the same plan")
        shares = {p.id for p in self.prices if p.percent}
        if any(p.offsets in shares for p in self.prices):
            raise ValueError("a credit cannot offset a percentage")
        if any(fact.value and not fact.note for fact in self.good_to_know):
            raise ValueError("what is good to know is said in the note")
        return self


class ReaderSettings(Shape):
    browser: Literal["auto", "always", "never"] = "auto"
    main_content_only: bool = True
    timeout_ms: int = 30_000


class Source(Shape):
    """Where a tool's facts come from. Prices are checked daily, docs weekly."""

    url: str
    kind: Literal["data", "page"] = Field(description="data: JSON or plain text for machines")
    covers: Literal["prices", "docs"]
    settings: ReaderSettings = ReaderSettings()


class Product(Shape):
    """A tool. Two products from one company are two Products with the same vendor."""

    id: str = Field(pattern="^[a-z0-9-]+$")
    name: str
    vendor: str
    category: Category
    url: str
    logo_url: str | None = Field(default=None, pattern=r"^/logos/[a-z0-9-]+\.(png|svg|webp|ico)$")
    sources: list[Source]
    plans: list[Plan]

    @model_validator(mode="after")
    def _metrics_of_its_category(self) -> Self:
        for plan in self.plans:
            named = {x.metric for x in plan.limits} | {p.metric for p in plan.prices if p.metric}
            if wrong := named - set(METRICS[self.category]):
                raise ValueError(f"{plan.id}: {sorted(wrong)} is not used for {self.category}")
        return self


# --- The project and its needs ----------------------------------------------


class ProjectSource(Shape):
    kind: Literal["github", "site", "description"]
    text: str = Field(min_length=1, max_length=20_000, description="The link or the description")


class CodeRef(Shape):
    path: str
    line: int = Field(ge=1)
    snippet: str
    url: str = Field(description="Link to the line at the commit that was read")


class FeatureTest(Shape):
    type: Literal["feature"] = "feature"
    feature: Feature


class BudgetTest(Shape):
    type: Literal["budget"] = "budget"
    max_usd_per_month: Amount


class Need(Shape):
    """Yes-or-no needs and the budget. Amounts (memory, storage, data use) live in Size."""

    id: str
    label: str
    categories: list[Category] = Field(min_length=1)
    test: Annotated[FeatureTest | BudgetTest, Field(discriminator="type")]
    level: Literal["must", "nice", "not_needed", "unknown"] = Field(
        description="Only `must` can remove a tool. `unknown` never removes one"
    )
    source: Literal["code", "site", "guess", "person"]
    evidence: list[CodeRef] = []
    why: str = Field(description="One plain sentence")
    question: str | None = Field(
        default=None, description="Set only when the answer could change the pick"
    )

    @model_validator(mode="after")
    def _code_facts_have_a_line(self) -> Self:
        if self.source == "code" and not self.evidence:
            raise ValueError("a need found in code links to its line")
        return self


class UsedTool(Shape):
    product_id: str
    evidence: list[CodeRef]


class MemoryAsk(Shape):
    """Memory that one of the project's own processes asks for: a request, not a limit."""

    gb: Amount
    evidence: CodeRef


class Project(Shape):
    id: str
    source: ProjectSource
    name: str
    commit: str | None = Field(default=None, description="Every file was read at this commit")
    summary: str
    needs: list[Need]
    uses: list[UsedTool] = []
    memory: list[MemoryAsk] = Field(
        default=[], description="Raises the starting memory in GET /api/sizes"
    )
    unknowns: list[str] = Field(default=[], description="What could not be worked out, plainly")
    read_at: AwareDatetime


class Estimate(Shape):
    """A number with its likely range. low = high = value once a person sets it."""

    value: Amount
    low: Amount
    high: Amount

    @model_validator(mode="after")
    def _in_order(self) -> Self:
        if not self.low <= self.value <= self.high:
            raise ValueError("low <= value <= high")
        return self


class Size(Shape):
    """How big the project is. Every amount is an assumption the person can edit."""

    name: SizeName
    label: str
    usage: dict[Metric, Estimate] = Field(
        description="Every amount in METRICS for at least one category"
    )

    @model_validator(mode="after")
    def _complete(self) -> Self:
        if "monthly_users" in self.usage:
            # Saved before these amounts were added
            none = Estimate(value=Decimal(0), low=Decimal(0), high=Decimal(0))
            self.usage.setdefault("teams", none)
            self.usage.setdefault("sso_users", none)
        if not any(self.covers(category) for category in METRICS):
            raise ValueError("a size sets every amount of a category")
        hours = self.usage.get("active_hours")
        if hours and hours.high > HOURS_PER_MONTH:
            raise ValueError("a month has 730 hours")
        return self

    def covers(self, category: Category) -> bool:
        return set(METRICS[category]) <= self.usage.keys()


# --- The decision (made by rules, never by AI) -------------------------------


class DecisionInputs(Shape):
    category: Category
    needs: list[Need]
    size: Size
    uses: list[str] = Field(default=[], description="Product ids the project already uses")
    preferred_plan_id: str | None = Field(
        default=None, description="The person's answer to a tie. Only ever breaks a tie"
    )

    @model_validator(mode="after")
    def _size_is_for_the_category(self) -> Self:
        if not self.size.covers(self.category):
            raise ValueError(f"the size does not set every amount for {self.category}")
        return self


class Check(Shape):
    need_id: str
    status: Literal["pass", "fail", "unknown"]
    reason: str
    fact_status: CellStatus | None = None
    evidence: list[Evidence] = []


class BillLine(Shape):
    price_id: str | None = Field(description="None for a line that rounds up to a minimum")
    label: str
    usd: Number


class Bill(Shape):
    """usd is None when any price or limit the bill depends on is not verified."""

    usd: Amount | None
    lines: list[BillLine]
    missing: list[str] = Field(default=[], description="What is not known, plainly")


class Break(Shape):
    """The first limit the project hits on a plan: the one with the highest usage / limit."""

    metric: Metric
    limit: Amount
    usage: Amount
    past_limit: PastLimit


class GrowthStep(Shape):
    """What happens to one plan at one size. "Fits" means PlanResult.status is `fits`."""

    size: SizeName
    breaks_first: Break | None
    moves_to: str | None = Field(
        description="When this plan does not fit: the cheapest plan of the same product that does"
    )
    bill: Bill | None = Field(
        description="For `moves_to` when set. None when no plan of this product fits"
    )


ChartMetric = Literal[
    "memory_gb",
    "storage_gb",
    "transfer_gb",
    "monthly_users",
    "emails",
    "prompt_ktok",
    "needs_met",
]


class ChartPoint(Shape):
    gets: Amount = Field(
        description="needs_met: must and nice needs that pass. Others: the included amount, "
        "or the ceiling when nothing is included"
    )
    extra_usd: Amount = Field(
        description="Cost above the cheapest plotted plan that gives at least as much"
    )
    best_buy: bool = Field(description="On the line: nothing else is cheaper and gives as much")


class PlanResult(Shape):
    plan_id: str
    product_id: str
    status: Literal["fits", "fails", "missing_proof", "price_too_old"]
    reasons: list[str] = Field(description="Why it does not fit. Empty when it does")
    checks: list[Check] = Field(description="One for each need in this category")
    bill: Bill
    breaks_first: Break | None
    growth: list[GrowthStep] = Field(description="Demo, side project, launch, in that order")
    chart: dict[ChartMetric, ChartPoint] = Field(
        default={}, description="Plans that fit only. A metric is left out when it is unknown"
    )
    price_age_days: int | None
    price_warning: bool = Field(description="Prices are more than 7 days old")


class Flip(Shape):
    """The number that changes the pick with the smallest relative move, all else held still.

    `to_value` is rounded to 2 decimals, or to a whole number for things that are counted, such as
    emails. It is rounded away from `from_value`, so the pick really changes there.
    """

    metric: Metric
    from_value: Amount
    to_value: Amount
    new_pick: str | None = Field(
        description="Plan id, or None when the new result is a tie or nothing fits"
    )
    tied: list[str] = Field(default=[], description="Plan ids when the new result is a tie")
    sentence: str

    @model_validator(mode="after")
    def _pick_or_tie(self) -> Self:
        if self.tied and self.new_pick is not None:
            raise ValueError("a tie flip has no single new_pick")
        if len(self.tied) == 1:
            raise ValueError("a tie lists at least two plans")
        return self


class OpenNeed(Shape):
    """A need that is still a question, where "yes, a must" changes the pick, all else held still.
    "No" never changes it, since only a must can remove a plan."""

    need_id: str
    new_pick: str | None = Field(
        description="Plan id, or None when the new result is a tie or nothing fits"
    )
    sentence: str


class Decision(Shape):
    """Among plans that fit: lowest bill, then already used, then most room to grow.

    A plan's room to grow is its smallest limit / usage, over every limit it lists.
    Plans still level are a tie, and `preferred_plan_id` settles it.
    """

    inputs: DecisionInputs
    outcome: Literal["pick", "tie", "no_verified_fit"]
    pick: str | None = Field(description="Plan id")
    runner_up: str | None = Field(description="Best plan from a different product")
    tied: list[str] = Field(default=[], description="Plan ids to ask the person about")
    decided_by: Literal["only_fit", "cost", "already_used", "room_to_grow", "person"] | None
    results: list[PlanResult] = Field(
        description="Every plan, except one that `long_prompts_of` leaves out. "
        "Fits (best first), price_too_old, missing_proof, fails"
    )
    flip: Flip | None = Field(description="None when no number in the likely ranges changes it")
    open_needs: list[OpenNeed] = Field(
        default=[], description="One for each open question whose answer changes the pick"
    )
    summary: str = Field(description="One plain sentence written by code")

    @model_validator(mode="after")
    def _outcome_matches_pick(self) -> Self:
        if (self.pick is not None) != (self.outcome == "pick"):
            raise ValueError("a pick, and only a pick, names a plan")
        if (len(self.tied) > 1) != (self.outcome == "tie"):
            raise ValueError("a tie, and only a tie, lists the tied plans")
        return self


# --- Runs and reports --------------------------------------------------------


class Explanation(Shape):
    """Written by AI after the pick is made. It cannot change the pick."""

    why: str
    setup_tip: str
    setup_tip_url: str | None = None


class Story(Shape):
    """Someone's experience. Never affects the ranking."""

    product_id: str
    source: Literal["hacker_news", "youtube", "x", "reddit"]
    title: str
    url: str
    published_at: AwareDatetime
    has_referral: bool


class Report(Shape):
    """Everything the page needs. `products` are the saved facts the decision used.

    A recorded report is always recalculated as of `created_at`, so it never goes stale.
    """

    id: str
    recorded: bool = Field(description="True for saved samples and demos")
    created_at: AwareDatetime
    project: Project
    products: list[Product]
    sizes: list[Size]
    decision: Decision
    explanation: Explanation | None
    stories: list[Story] = []
    stories_failed: list[str] | None = Field(
        default=None,
        description="Products whose story search failed. None when it was not written down",
    )
    research_cost_usd: Amount


RunStep = Literal[
    "reading_project", "first_tool", "other_tools", "rechecking", "deciding", "explaining"
]


class RunEvent(Shape):
    seq: int
    at: AwareDatetime
    step: RunStep
    message: str
    product_id: str | None = None
    cost_usd: Amount = Decimal(0)


class RunRequest(Shape):
    """What a run works from, saved with it. The API makes it from a StartRequest."""

    project: Project = Field(description="With the person's edits to its needs")
    category: Category
    size: Size
    product_ids: list[str] | None = Field(default=None, description="None for the whole list")

    @model_validator(mode="after")
    def _size_is_for_the_category(self) -> Self:
        if not self.size.covers(self.category):
            raise ValueError(f"the size does not set every amount for {self.category}")
        return self


class Run(Shape):
    id: str
    status: Literal["running", "done", "failed", "stopped_at_limit"]
    events: list[RunEvent]
    cost_usd: Amount
    limit_usd: Amount
    report: Report | None
    error: str | None = None
    reconciliation_estimate_usd: Amount | None = Field(
        default=None,
        description="Only on a run that ended because a call may have been charged: the estimate "
        "of those calls. It is part of cost_usd already, so never add it",
    )


class Session(Shape):
    """How long the person's sign-in can still be used without a new token. Nothing about them."""

    expires_at: int = Field(description="Seconds since 1970")


class NeedEdit(Shape):
    """A person's answer to one saved need. Everything else about the need stays as it was found."""

    id: str
    level: Literal["must", "nice", "not_needed"]
    max_usd_per_month: Amount | None = Field(
        default=None, description="Only for a budget. Must be given to turn one on"
    )


class StartRequest(Shape):
    """Start a run for a saved project. The API adds what it found when it read the project."""

    project_id: str
    needs: list[NeedEdit] = Field(default=[], description="Only the needs the person changed")
    category: Category
    size: Size
    product_ids: list[str] | None = Field(default=None, description="None for the whole list")


class HintRequest(Shape):
    """Which hints. What they are about is worked out here, never sent."""

    sizes: list[Size] = Field(
        min_length=3, max_length=3, description="Each size of the report, with the person's edits"
    )
    page: int = Field(default=0, ge=0, le=100)


class DecideRequest(Shape):
    """Recalculate from saved facts. No AI calls."""

    report_id: str
    needs: list[NeedEdit] = Field(default=[], description="Only the needs the person changed")
    size: Size
    preferred_plan_id: str | None = Field(default=None, description="The person's answer to a tie")
    tab: str | None = Field(
        default=None,
        pattern=r"^[A-Za-z0-9-]{8,64}$",
        description="A random name for one open page. Its newest call stops the hints before it",
    )
    turn: int | None = Field(
        default=None,
        ge=0,
        le=2**53 - 1,
        description="Which call of that page this is. One that comes after a later one is refused",
    )
    hints: HintRequest | None = Field(
        default=None, description="Answer with Hints about this same edit instead"
    )

    @model_validator(mode="after")
    def _hints_are_for_a_tab(self) -> Self:
        if (self.tab is None) != (self.turn is None) or (self.hints and self.tab is None):
            raise ValueError("hints need a tab and its turn, and those two go together")
        return self


class Hint(Shape):
    """The answer after one more change. The first two are only about a flip on that side."""

    kind: Literal["below", "above", "yes", "no", "size", "no_budget"]
    about: str = Field(description="The amount, the need or the name of the size. Else empty")
    flip: Flip | None = None
    decision: Decision | None = None


class Hints(Shape):
    """What would change an answer, worked out from the same saved facts. No AI calls."""

    hints: list[Hint]
    next_page: int | None = Field(description="None when these were the last")


# --- Between the reader, the AI and the price list ---------------------------


class Section(Shape):
    """Part of a page. Sections cover the whole page in order; none is ever cut."""

    heading: str | None
    parents: list[str] = Field(default=[], description="Headings above it, outermost first")
    text: str


class PageRequest(Shape):
    url: str
    settings: ReaderSettings = ReaderSettings()


class Page(Shape):
    url: str
    settings: ReaderSettings
    status: Literal["ok", "failed"]
    failure: FailureReason | None = None
    detail: str | None = None
    sections: list[Section] = []
    fetched_at: AwareDatetime
    from_cache: bool = False

    @model_validator(mode="after")
    def _ok_or_failed(self) -> Self:
        if (self.failure is not None) != (self.status == "failed"):
            raise ValueError("a failed page, and only a failed page, says why")
        if any(s.text.strip() for s in self.sections) != (self.status == "ok"):
            raise ValueError("a page that loaded, and only that, has text")
        return self


class QuoteCheck(Shape):
    ok: bool
    section: str | None = None
    problem: Literal["not_on_page", "wrong_plan"] | None = None


class FactAsk(Shape):
    """One question for the AI to answer from vendor pages."""

    id: str
    plan_name: str | None = Field(description="None when it is true of every plan")
    question: str
    answer: Literal["money", "number", "yes_no", "past_limit"] = Field(
        description="Gives MoneyFact, NumberFact, YesNoFact or PastLimitFact"
    )


class SpendLimitReached(Exception):
    """Raised before a call that could go past the limit. The call is not made."""
