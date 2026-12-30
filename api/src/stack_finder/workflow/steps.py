"""The steps of one run, as a LangGraph graph. Its progress is saved in Postgres after each step.

What passes between steps is plain JSON, so an older saved run can still be read.
"""

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from operator import or_
from typing import Annotated, Any, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Send
from psycopg.types.json import Json

from .. import ai, prices, reader, rules
from ..db import SHORT_S, Conn, connect
from ..logs import broke
from ..permission import NotAllowed, check_allowed
from ..shapes import (
    Decision,
    DecisionInputs,
    FactAsk,
    Page,
    PageRequest,
    Product,
    RunRequest,
    RunStep,
    SpendLimitReached,
    YesNoFact,
)
from ..sizes import for_category, sizes_for
from .events import add_event
from .missing import Found, Missing, recall, remember, with_found

FRESH_FOR = timedelta(hours=24)
# These also tell a restart not to go on. `ai` makes no new call for a run that has said one.
STOPPED = "Stopped: the spending limit was reached"
ENDED = "Stopped: the sign-in that started this run has ended"
# A month's limit of 0 is set on purpose, such as after a backup was restored.
SWITCHED_OFF = "Stopped: this month's AI budget is switched off on purpose"

log = logging.getLogger(__name__)


async def _is_switched_off(conn: Conn) -> bool:
    found = await conn.execute(
        "select 1 from month_limits where bucket = 'research' and limit_usd = 0"
    )
    return await found.fetchone() is not None


class CannotRun(Exception):
    """The request cannot be answered. The message is shown to the person."""


class State(TypedDict, total=False):
    products: list[dict[str, Any]]  # from the price list, without what this run found
    found: Annotated[Found, or_]
    stopped: Annotated[bool, or_]  # the spending limit was reached
    decision: dict[str, Any]
    decided_at: str
    explanation: dict[str, Any] | None


class OneTool(TypedDict):
    product: dict[str, Any]


def products_of(state: State) -> list[Product]:
    """The products with every fact this run has found."""
    found = state.get("found", {})
    return [with_found(Product.model_validate(p), found) for p in state.get("products", [])]


class Steps:
    def __init__(self, run_id: str, request: RunRequest, db_url: str) -> None:
        self.run_id = run_id
        self.request = request
        self.db_url = db_url
        self._stopped = False

    def graph(self, saver: BaseCheckpointSaver[Any]) -> CompiledStateGraph[Any, Any, Any, Any]:
        graph = StateGraph(State)
        graph.add_node("first_tool", self.first_tool)
        graph.add_node("other_tool", self.other_tool)
        graph.add_node("rechecking", self.recheck)
        graph.add_node("deciding", self.decide)
        graph.add_node("explaining", self.explain)
        graph.add_edge(START, "first_tool")
        graph.add_conditional_edges("first_tool", self._others, ["other_tool", "rechecking"])
        graph.add_edge("other_tool", "rechecking")
        graph.add_conditional_edges(
            "rechecking",
            lambda state: END if state.get("stopped") else "deciding",
            ["deciding", END],
        )
        graph.add_edge("deciding", "explaining")
        graph.add_edge("explaining", END)
        return graph.compile(checkpointer=saver)

    async def _stop(self, conn: Conn, step: RunStep, error: SpendLimitReached) -> State:
        """No more paid calls. What other tools have already paid for is still finished."""
        self._stopped = True
        if not isinstance(error, NotAllowed):
            await self._say(conn, step, SWITCHED_OFF if await _is_switched_off(conn) else STOPPED)
            return {"stopped": True}
        try:
            async with asyncio.timeout(SHORT_S):
                await self._say(conn, step, ENDED)
                await conn.commit()
        except Exception:
            raise error from None  # it is still a no, and must not wait here with a turn
        return {"stopped": True}

    async def _say(
        self, conn: Conn, step: RunStep, message: str, product_id: str | None = None
    ) -> None:
        await add_event(conn, self.run_id, step, message, product_id)

    # --- Fill the table ---------------------------------------------------------

    async def first_tool(self, state: State) -> State:
        """One tool alone, to see what it costs and to warm up the AI's cache for the rest."""
        async with connect(self.db_url) as conn:
            products = await self._chosen(conn)
        found = await self._check("first_tool", products[0])
        return {"products": [p.model_dump(mode="json") for p in products], **found}

    async def _chosen(self, conn: Conn) -> list[Product]:
        listed = await prices.list_products(conn, category=self.request.category)
        wanted = self.request.product_ids
        if wanted is None:
            chosen = listed
        else:
            if unknown := sorted(set(wanted) - {p.id for p in listed}):
                kind = self.request.category.replace("_", " ")
                raise CannotRun(f"Not on the {kind} list: {', '.join(unknown)}")
            chosen = [p for p in listed if p.id in wanted]
        if not chosen:
            raise CannotRun("There are no tools to compare. Choose at least one.")
        return chosen

    def _others(self, state: State) -> list[Send] | str:
        rest = [] if state.get("stopped") else state.get("products", [])[1:]
        return [Send("other_tool", OneTool(product=p)) for p in rest] or "rechecking"

    async def other_tool(self, state: OneTool) -> State:
        """Runs once for each tool, several at a time. Each is saved as soon as it is done."""
        if self._stopped:
            return {"stopped": True}
        return await self._check("other_tools", Product.model_validate(state["product"]))

    async def _check(self, step: RunStep, product: Product) -> State:
        """Ask the AI for the facts that are missing. Its own connection, as `ai` commits it.

        What is sent is saved first, so that after a restart it is the same request.
        """
        async with connect(self.db_url) as conn:
            found = await conn.execute(
                "select inputs from run_inputs where run_id = %s and product_id = %s",
                [self.run_id, product.id],
            )
            row = await found.fetchone()
            saved: dict[str, Any] | None = row[0] if row else None
            if saved:
                product = Product.model_validate(saved["product"])
            missing = Missing(product, self.request)
            if not missing.asks:
                done = f"{product.name}: every needed fact is already checked"
                await self._say(conn, step, done, product.id)
                return {}
            count = len(missing.asks)
            looking = f"{product.name}: reading its pages for {_facts(count)}"
            await self._say(conn, step, looking, product.id)
            if saved:
                pages = [Page.model_validate(page) for page in saved["pages"]]
            else:
                try:
                    await check_allowed()
                    pages = await reader.read_pages(
                        conn,
                        [
                            PageRequest(url=s.url, settings=s.settings)
                            for s in product.sources
                            # Price feeds are long and never describe features.
                            if not (
                                missing.only_features and s.kind == "data" and s.covers == "prices"
                            )
                        ],
                    )
                except NotAllowed as error:
                    return await self._stop(conn, step, error)
            await conn.commit()
            if self._stopped:  # by another tool, while the pages were read
                return {"stopped": True}
            to_send, too_long = ai.fit_to_read(pages)
            left_out = f"Too long to read: {', '.join(page.url for page in too_long)}"
            if too_long:
                await self._say(conn, step, f"{product.name}: {left_out}", product.id)
            if saved:
                known = {id: YesNoFact.model_validate(f) for id, f in saved["known"].items()}
                asks = [FactAsk.model_validate(ask) for ask in saved["asks"]]
            else:
                known = await recall(conn, product, pages, missing.asks)
                asks = [ask for ask in missing.asks if ask.id not in known]
                await self._pin(conn, product, pages, known, asks)
            try:
                answers = await ai.find_facts(conn, self.run_id, product, to_send, asks)
            except SpendLimitReached as error:
                return await self._stop(conn, step, error)
            except ai.MayBePaid as error:
                return self._may_be_paid(error)
            except ai.AIError as error:
                log.warning("run %s: no AI for %s: %s", self.run_id, product.id, broke(error))
                why = f"{product.name}: the AI could not be used, so {_facts(count)} stay unknown"
                await self._say(conn, step, why, product.id)
                return {}
            if too_long:  # not the same as pages that do not say it, so it is not remembered
                note = f"No proof on the pages we read. {left_out}"
                for id, fact in answers.items():
                    if fact.status == "unknown":
                        answers[id] = fact.model_copy(update={"note": note})
            await remember(conn, product, pages, asks, answers)
            answers |= known
            proven = sum(fact.status == "verified" for fact in answers.values())
            done = f"{product.name}: found proof for {proven} of {_facts(count)}"
            await self._say(conn, step, done, product.id)
            return {"found": missing.found(answers)}

    async def _pin(
        self,
        conn: Conn,
        product: Product,
        pages: list[Page],
        known: dict[str, Any],
        asks: list[FactAsk],
    ) -> None:
        inputs = {
            "product": product.model_dump(mode="json"),
            "pages": [page.model_dump(mode="json") for page in pages],
            "known": {id: fact.model_dump(mode="json") for id, fact in known.items()},
            "asks": [ask.model_dump(mode="json") for ask in asks],
        }
        await conn.commit()
        await conn.execute(
            "insert into run_inputs (run_id, product_id, inputs) "
            "select id, %s, %s from runs where id = %s and status = 'running' for share",
            [product.id, Json(inputs), self.run_id],
        )
        await conn.commit()

    def _may_be_paid(self, error: ai.MayBePaid) -> State:
        """No more paid calls. The run ends as failed, which `runs` sees to."""
        log.warning("run %s: %s", self.run_id, broke(error))
        self._stopped = True
        return {"stopped": True}

    # --- Pick, and put it into words --------------------------------------------

    def _decide(self, products: list[Product], now: datetime) -> Decision:
        request = self.request
        inputs = DecisionInputs(
            category=request.category,
            needs=request.project.needs,
            size=for_category(request.size, request.category),
            uses=[used.product_id for used in request.project.uses],
        )
        sizes = sizes_for(request.category, request.project)
        return rules.decide(products, inputs, sizes, now)

    async def recheck(self, state: State) -> State:
        """Read the prices of the likely winner and the runner-up again if they are a day old."""
        if state.get("stopped"):
            return {}
        now = datetime.now(UTC)
        products = products_of(state)
        lead = self._decide(_as_if_checked(products, now), now)
        stale = _stale(products, lead, now)
        async with connect(self.db_url) as conn:
            if not stale:
                await self._say(conn, "rechecking", "The top prices were checked in the last day")
                return {}
            names = " and ".join(p.name for p in products if p.id in stale)
            await self._say(conn, "rechecking", f"Reading prices again: {names}")
            try:
                await check_allowed()
                await prices.refresh(conn, [*stale])
            except NotAllowed as error:
                await conn.rollback()
                return await self._stop(conn, "rechecking", error)
            except Exception as error:  # the last good prices still stand
                log.error("run %s: could not read prices again: %s", self.run_id, broke(error))
                await conn.rollback()
            listed = await prices.list_products(conn, category=self.request.category)
            fresh = {p.id: p for p in listed if p.id in stale}
            old = [
                p.name
                for p in fresh.values()
                if any(
                    _is_old(plan.prices_checked_at, now)
                    for plan in p.plans
                    if plan.id in stale[p.id]
                )
            ]
            done = (
                f"Could not check every price again, kept the last good ones: {', '.join(old)}"
                if old
                else f"Prices checked again: {names}"
            )
            await self._say(conn, "rechecking", done)
        return {
            "products": [
                fresh[p["id"]].model_dump(mode="json") if p["id"] in fresh else p
                for p in state.get("products", [])
            ]
        }

    async def decide(self, state: State) -> State:
        now = datetime.now(UTC)
        decision = self._decide(products_of(state), now)
        async with connect(self.db_url) as conn:
            await self._say(conn, "deciding", decision.summary)
        return {"decision": decision.model_dump(mode="json"), "decided_at": now.isoformat()}

    async def explain(self, state: State) -> State:
        decision = Decision.model_validate(state.get("decision"))
        async with connect(self.db_url) as conn:
            if decision.outcome == "tie":
                await self._say(conn, "explaining", "The plans tie, so there is no pick to explain")
                return {"explanation": None}
            try:
                explanation = await ai.explain(
                    conn, self.run_id, self.request.project, products_of(state), decision
                )
            except NotAllowed as error:
                return await self._stop(conn, "explaining", error)
            except ai.MayBePaid as error:
                return self._may_be_paid(error)
            except (ai.AIError, SpendLimitReached) as error:
                log.warning("run %s: no explanation: %s", self.run_id, broke(error))
                why = "the spending limit was reached"
                if await _is_switched_off(conn):
                    why = "this month's AI budget is switched off on purpose"
                if isinstance(error, ai.AIError):
                    why = "the AI could not be used"
                await self._say(
                    conn, "explaining", f"No written explanation, {why}. The decision stands"
                )
                return {"explanation": None}
            await self._say(conn, "explaining", "Wrote the explanation")
        return {"explanation": explanation.model_dump(mode="json")}


def _facts(count: int) -> str:
    return f"{count} missing fact{'' if count == 1 else 's'}"


def _is_old(checked: datetime | None, now: datetime) -> bool:
    return checked is None or now - checked > FRESH_FOR


def _stale(products: list[Product], lead: Decision, now: datetime) -> dict[str, list[str]]:
    """Old plans in the lead, by product id: the pick or the tied plans, and the runner-up."""
    ids = {*lead.tied, lead.pick, lead.runner_up}
    stale: dict[str, list[str]] = {}
    for product in products:
        for plan in product.plans:
            if plan.id in ids and _is_old(plan.prices_checked_at, now):
                stale.setdefault(product.id, []).append(plan.id)
    return stale


def _as_if_checked(products: list[Product], now: datetime) -> list[Product]:
    """Otherwise a plan whose prices are too old, or were never checked, is not in the lead."""
    return [
        p.model_copy(
            update={"plans": [x.model_copy(update={"prices_checked_at": now}) for x in p.plans]}
        )
        for p in products
    ]
