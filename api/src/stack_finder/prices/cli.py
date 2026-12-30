"""Commands for the price list. The daily job is `prices run`.

cloud/ runs it every day on the hosted database. For this checkout's own database, run it by hand.
"""

import argparse
import asyncio
import os
import shutil
import signal
import socket
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ..db import Conn, connect, database_url
from ..logs import broke, kind_of
from ..reader import check_quote, read_pages
from ..shapes import AnyFact, Evidence, MoneyFact, PageRequest
from ..stories import cleanup_expired_stories
from ..suppression import check_open
from . import store
from .job import NOT_CHECKED, name_of, refresh_rates, run
from .logos import save_logos
from .read import says, source_says, where_it_was
from .vendors import PRICE_PARTS, Listing, Slot, facts, listings, money, shown, with_facts

# Its text is only there after JavaScript has run. The site exists for tests like this one.
JS_PAGE = PageRequest(url="https://quotes.toscrape.com/js/")
JS_TEXT = "Albert Einstein"
START_SECONDS = 20


class CommandError(Exception):
    """What went wrong, for the person at the command line."""


def add_commands(parser: argparse.ArgumentParser) -> None:
    """Adds run, held, approve, reject, correct, logos. `args.run(args)` returns the exit code."""
    commands = parser.add_subparsers(dest="prices_command", required=True)

    def add(name: str, help: str, work: Callable[[argparse.Namespace], Awaitable[None]]):
        command = commands.add_parser(name, help=help)
        command.set_defaults(run=lambda args: _main(work(args)))
        return command

    daily = add("run", "read every price again and shut the page reader down", _run)
    daily.add_argument("product", nargs="*", help="only these tools, such as neon")
    add("held", "list the plans that wait for a decision", _held)
    add("approve", "publish a held plan", _approve).add_argument("plan", help="such as neon/free")
    add("reject", "keep the published plan", _reject).add_argument("plan")
    fix = add("correct", "set a price by hand, with a quote that proves it", _correct)
    fix.add_argument("plan")
    fix.add_argument("price", help="the price's id, such as base")
    fix.add_argument("amount", type=_decimal)
    fix.add_argument("currency", type=str.upper, help="such as USD")
    fix.add_argument("--quote", required=True, help="copied from the page")
    fix.add_argument("--url", required=True, help="one of the tool's pages in lists/")
    add("logos", "download the logos in lists/ again", _logos)


def _decimal(text: str) -> Decimal:
    try:
        number = Decimal(text)
    except InvalidOperation:
        number = Decimal("NaN")
    if not number.is_finite() or number < 0:
        raise argparse.ArgumentTypeError(f"not an amount: {text}")
    return number


def _main(work: Awaitable[None]) -> int:
    async def until_done() -> None:
        task = asyncio.ensure_future(work)
        # So that the page reader is also stopped when the job is told to stop.
        asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, task.cancel)
        await task

    try:
        asyncio.run(until_done())
    except CommandError as error:
        print(error)
        return 1
    except asyncio.CancelledError:
        print("Stopped.")
        return 1
    except Exception as error:  # Python would print all that it says
        print(f"Something went wrong: {broke(error)}")
        return 1
    return 0


async def _run(args: argparse.Namespace) -> None:
    if unknown := set(args.product) - set(listings()):
        raise CommandError(f"Not on the price list: {', '.join(sorted(unknown))}")
    async with connect(database_url()) as conn:
        await check_open(conn)  # not in a backup that is being put back
    problems: list[str] = []
    try:
        # First, so it happens on days when the page reader does not start.
        async with connect(database_url()) as conn:
            await cleanup_expired_stories(conn)
    except Exception as error:  # the prices do not need it
        problems.append("Expired stories could not be deleted")
        print(f"{problems[0]}: {kind_of(error)}")
    async with connect(database_url()) as conn, page_reader(conn):
        said = await run(conn, args.product or None)
        for line in said:
            print(line)
        if any(f": {NOT_CHECKED}: " in line for line in said):
            problems.append("Some tools could not be checked")
        print(f"Done. {len(await store.held(conn))} plans wait for a decision.")
    if problems:
        raise CommandError(". ".join(problems))


async def _held(args: argparse.Namespace) -> None:
    async with connect(database_url()) as conn:
        waiting = await store.held(conn)
        for plan_id, version in waiting.items():
            print(f"{plan_id}, since {version.since:%Y-%m-%d}: {version.because}")
            for slot, fact in facts(version.plan):
                if isinstance(fact, MoneyFact) or slot.part in PRICE_PARTS:
                    print(f"    {name_of(version.plan, slot)}: {shown(fact)}")
                    for e in fact.evidence:
                        print(f'        "{e.quote}" {e.url}')
        if not waiting:
            print("Nothing is held.")


async def _approve(args: argparse.Namespace) -> None:
    async with connect(database_url()) as conn:
        plan = await store.approve(conn, args.plan)
        if not plan:
            raise CommandError(f"{args.plan} is not held")
    prices = ", ".join(
        f"{slot.key if slot.part == 'price' else name_of(plan, slot)} {shown(fact)}"
        for slot, fact in facts(plan)
        if slot.part in ("price", "percent")
    )
    print(f"{args.plan}: published with {prices}")


async def _reject(args: argparse.Namespace) -> None:
    async with connect(database_url()) as conn:
        if not await store.reject(conn, args.plan):
            raise CommandError(f"{args.plan} is not held")
    print(f"{args.plan}: rejected, the published plan stays")


async def _correct(args: argparse.Namespace) -> None:
    listing = listings().get(args.plan.split("/")[0])
    source = (
        next((s for s in listing.product.sources if s.url == args.url), None) if listing else None
    )
    if not listing or not source:
        raise CommandError("The plan and the page must both be in lists/")
    async with connect(database_url()) as conn, page_reader(conn):
        version = (await store.published(conn, listing.product.id)).get(args.plan)
        listed = next((p for p in listing.product.plans if p.id == args.plan), None)
        current = store.current_plan(listing, listed, version) if listed else None
        slot = Slot("price", args.price)
        old = dict(facts(current)).get(slot) if current else None
        if not current or not isinstance(old, MoneyFact):
            raise CommandError(f"There is no price {args.price} on {args.plan}")
        if not says(args.quote, args.amount, args.currency):
            raise CommandError(f"The quote does not say {args.amount} {args.currency}")
        request = PageRequest(url=source.url, settings=source.settings)
        page = (await read_pages(conn, [request], max_age_hours=0))[0]
        if page.status == "failed":
            raise CommandError(f"The page could not be read: {page.failure}")
        # Where this price was before, as two products on one page can have the same plan names.
        for e in (old if old.evidence else _in_file(listing, args.plan, slot)).evidence:
            if e.url == page.url:
                page = where_it_was(page, e)
        under = listing.under.get((args.plan, slot))
        found = check_quote(args.quote, page, under)
        if not found.ok:
            raise CommandError(f"The quote does not prove it: {found.problem}")
        if not source_says(args.quote, args.amount, args.currency, page, under):
            raise CommandError(f"The page does not say {args.amount} {args.currency}")
        rates = {} if args.currency == "USD" else await refresh_rates(conn)
        proof = Evidence(
            quote=args.quote, url=page.url, section=found.section, checked_at=page.fetched_at
        )
        fact = MoneyFact(
            status="verified",
            value=money(args.amount, args.currency, rates),
            evidence=[proof],
            note=old.note,
        )
        # Adopting a changed file can publish plans. Wait until the evidence has passed.
        await store.adopt_file(conn, listing)
        version = (await store.published(conn, listing.product.id)).get(args.plan)
        if not version or version.plan != current:
            raise CommandError("The plan changed in the meantime. Try again")
        plan = with_facts(version.plan, {slot: fact})
        if not await store.publish(conn, plan, replacing=version, by_person=True):
            raise CommandError("The plan changed in the meantime. Try again")
    print(f"{args.plan}: {args.price} is now {args.amount} {args.currency}")


async def _logos(args: argparse.Namespace) -> None:
    said = await save_logos(listings().values())
    print("\n".join(said))
    if any(": failed," in line for line in said):
        raise CommandError("Some logos could not be downloaded")


def _in_file(listing: Listing, plan_id: str, slot: Slot) -> AnyFact:
    return dict(facts(next(p for p in listing.product.plans if p.id == plan_id)))[slot]


# --- The page reader ----------------------------------------------------------


@asynccontextmanager
async def page_reader(conn: Conn) -> AsyncIterator[None]:
    """A reader that passed its test page: the one in FIRECRAWL_LOCAL_URL, or else our own."""
    if os.environ.get("FIRECRAWL_LOCAL_URL"):
        await _test_page(conn)
        yield
        return
    async with _own_reader():
        await _test_page(conn)
        yield


async def _test_page(conn: Conn) -> None:
    key = os.environ.pop("FIRECRAWL_API_KEY", None)  # so the backup cannot pass this test
    try:
        page = (await read_pages(conn, [JS_PAGE], max_age_hours=0))[0]
    finally:
        if key is not None:
            os.environ["FIRECRAWL_API_KEY"] = key
    if not any(JS_TEXT in section.text for section in page.sections):
        raise CommandError(f"The page reader failed its test page: {page.failure or 'no text'}")


@asynccontextmanager
async def _own_reader() -> AsyncIterator[None]:
    """Runs firecrawl-local on a free port, and stops it whatever happens."""
    binary = shutil.which("firecrawl-local") or str(Path.home() / ".cargo/bin/firecrawl-local")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    # The reader and its browser do not need the database or any provider credentials.
    names = ("PATH", "HOME", "TMPDIR", "FIRECRAWL_CHROME_PATH", "FIRECRAWL_LOCAL_BROWSER")
    env = {name: os.environ[name] for name in names if name in os.environ}
    token = os.urandom(32).hex()
    try:
        server = await asyncio.create_subprocess_exec(
            binary,
            "serve",
            "--port",
            str(port),
            env=env | {"FIRECRAWL_CLOUD": "off", "FIRECRAWL_LOCAL_TOKEN": token},
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError as error:
        raise CommandError(f"firecrawl-local could not be started: {kind_of(error)}") from None
    previous_token = os.environ.get("FIRECRAWL_LOCAL_TOKEN")
    os.environ["FIRECRAWL_LOCAL_TOKEN"] = token
    os.environ["FIRECRAWL_LOCAL_URL"] = f"http://127.0.0.1:{port}"
    try:
        await _until_open(port, server)
        yield
    finally:
        del os.environ["FIRECRAWL_LOCAL_URL"]
        if previous_token is None:
            del os.environ["FIRECRAWL_LOCAL_TOKEN"]
        else:
            os.environ["FIRECRAWL_LOCAL_TOKEN"] = previous_token
        if server.returncode is None:
            server.terminate()
            try:
                await asyncio.wait_for(server.wait(), 5)
            except TimeoutError:
                server.kill()
                await server.wait()


async def _until_open(port: int, server: asyncio.subprocess.Process) -> None:
    for _ in range(START_SECONDS * 10):
        if server.returncode is not None:
            break
        try:
            _, writer = await asyncio.open_connection("127.0.0.1", port)
        except OSError:
            await asyncio.sleep(0.1)
            continue
        writer.close()
        return
    raise CommandError("firecrawl-local did not start")
