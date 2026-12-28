import argparse
import asyncio
import logging
import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path

import pytest

from stack_finder.db import Conn
from stack_finder.prices import add_commands, cli, job, list_products, refresh, store

from .conftest import DOCS, PRICES, Web, nested

SERVER = f"""#!{sys.executable}
import os, socket, sys, time
from pathlib import Path
Path(__file__).with_name("seen").write_text(
    f"{{os.getpid()}} {{os.environ['FIRECRAWL_CLOUD']}} {{'FIRECRAWL_API_KEY' in os.environ}}"
    f" {{'DATABASE_URL' in os.environ}} {{'ANTHROPIC_API_KEY' in os.environ}}"
    f" {{'FIRECRAWL_LOCAL_ALLOW_PRIVATE' in os.environ}}"
)
with socket.create_server(("127.0.0.1", int(sys.argv[3]))) as s:
    time.sleep(60)
"""


@pytest.fixture
def reader(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A stand-in for firecrawl-local. `seen` says how it was started."""
    program = tmp_path / "firecrawl-local"
    program.write_text(SERVER)
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setenv("FIRECRAWL_API_KEY", "not-a-key")
    monkeypatch.delenv("FIRECRAWL_LOCAL_URL", raising=False)
    return tmp_path / "seen"


def how(seen: Path) -> list[str]:
    return seen.read_text().split()


def is_running(seen: Path) -> bool:
    try:
        os.kill(int(how(seen)[0]), 0)
    except ProcessLookupError:
        return False
    return True


async def test_the_reader_is_stopped_also_when_something_breaks(
    db: Conn, web: Web, reader: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake")
    monkeypatch.setenv("FIRECRAWL_LOCAL_ALLOW_PRIVATE", "true")
    monkeypatch.setenv("FIRECRAWL_LOCAL_TOKEN", "preexisting")
    with pytest.raises(ZeroDivisionError):
        async with cli.page_reader(db):
            assert is_running(reader)
            assert os.environ["FIRECRAWL_LOCAL_URL"].startswith("http://127.0.0.1:")
            assert os.environ["FIRECRAWL_LOCAL_TOKEN"] not in ("", "preexisting")
            raise ZeroDivisionError
    assert not is_running(reader)
    assert how(reader)[1:] == ["off", "False", "False", "False", "False"]
    assert os.environ["FIRECRAWL_LOCAL_TOKEN"] == "preexisting"
    assert "FIRECRAWL_LOCAL_URL" not in os.environ


async def test_a_reader_that_is_already_running_is_used_and_tested(
    db: Conn, web: Web, reader: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FIRECRAWL_LOCAL_URL", "http://reader:3002")
    async with cli.page_reader(db):
        assert web.read == [cli.JS_PAGE.url]
        assert os.environ["FIRECRAWL_LOCAL_URL"] == "http://reader:3002"
    assert os.environ["FIRECRAWL_LOCAL_URL"] == "http://reader:3002"
    web.pages[cli.JS_PAGE.url] = "Please turn on JavaScript"
    with pytest.raises(cli.CommandError, match="test page"):
        async with cli.page_reader(db):
            pytest.fail("the job must not start")
    with pytest.raises(FileNotFoundError):  # our own was never started
        how(reader)


async def test_a_reader_that_cannot_run_javascript_stops_the_job(
    db: Conn, web: Web, reader: Path
) -> None:
    web.pages[cli.JS_PAGE.url] = "Please turn on JavaScript"
    with pytest.raises(cli.CommandError, match="test page"):
        async with cli.page_reader(db):
            pytest.fail("the job must not start")
    assert not is_running(reader)


async def test_the_daily_job_deletes_old_stories_also_without_a_page_reader(
    db: Conn, db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", db_url)
    for id, days in (("old", -1), ("new", 1)):
        await db.execute(
            "insert into stories_cache (product_id, source, stories, fetched_at, expires_at) "
            "values (%s, 'youtube', '[]', now() - interval '29 days', now() + %s * interval '1d')",
            [id, days],
        )
    await db.commit()

    @asynccontextmanager
    async def broken(_: Conn) -> AsyncIterator[None]:
        raise cli.CommandError("no page reader")
        yield

    monkeypatch.setattr(cli, "page_reader", broken)
    parser = argparse.ArgumentParser()
    add_commands(parser)
    monkeypatch.setattr(asyncio.SelectorEventLoop, "add_signal_handler", lambda *_: None)
    args = parser.parse_args(["run"])
    assert await asyncio.to_thread(args.run, args) == 1
    rows = await db.execute("select product_id from stories_cache")
    assert await rows.fetchall() == [("new",)]


async def test_a_failure_is_in_the_exit_code_and_the_rest_goes_on(
    db: Conn,
    db_url: str,
    web: Web,
    reader: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setattr(asyncio.SelectorEventLoop, "add_signal_handler", lambda *_: None)
    parser = argparse.ArgumentParser()
    add_commands(parser)
    args = parser.parse_args(["run"])

    async def job() -> tuple[int, str]:
        return await asyncio.to_thread(args.run, args), capsys.readouterr().out

    assert (await job())[0] == 0
    web.failing[DOCS] = "blocked"  # some page is blocked every day
    code, said = await job()
    assert (code, "blocked, kept the last facts" in said) == (0, True)

    await db.execute("alter table stories_cache rename to away")
    await db.commit()
    web.edit("$20", "$21")
    code, said = await job()
    assert code == 1 and "Expired stories could not be deleted" in said
    assert "acme-db/small: published, base 20 USD -> 21 USD" in said

    await db.execute("alter table away rename to stories_cache")
    await db.execute("alter table source_checks add constraint refused check (false) not valid")
    await db.commit()
    web.edit("$21", "$22")
    code, said = await job()
    assert code == 1 and "acme-db: could not be checked" in said and "published" not in said


@pytest.mark.parametrize(
    ("place", "said"),
    [
        ("page", "acme-db: could not be checked: OSError from ValueError"),
        ("answer", "kept the last facts. OSError from ValueError"),
        ("stories", "Expired stories could not be deleted: OSError from ValueError"),
        ("reader", "firecrawl-local could not be started: OSError from ValueError"),
        ("job", "Something went wrong: OSError from ValueError at prices.cli:"),
    ],
)
async def test_the_job_never_says_what_an_error_said(
    place: str,
    said: str,
    db: Conn,
    db_url: str,
    web: Web,
    reader: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setattr(asyncio.SelectorEventLoop, "add_signal_handler", lambda *_: None)
    await refresh(db)
    web.edit("$20 / month", "Only 22 dollars")

    async def breaks(*_: object, **__: object) -> None:
        raise nested(OSError)  # canary, for output that shows the line

    if place == "answer":
        web.ai_error = nested(OSError)
    else:
        where = {
            "page": (job, "_check"),
            "stories": (cli, "cleanup_expired_stories"),
            "reader": (asyncio, "create_subprocess_exec"),
            "job": (cli, "run"),
        }[place]
        monkeypatch.setattr(*where, breaks)
    parser = argparse.ArgumentParser()
    add_commands(parser)
    args = parser.parse_args(["run"])
    code = await asyncio.to_thread(args.run, args)
    printed = "".join(capfd.readouterr())
    assert code == (0 if place == "answer" else 1) and said in printed
    assert ("could not check acme-db: OSError from ValueError at prices.job:" in caplog.text) == (
        place == "page"
    )
    for text in (printed, caplog.text):
        assert "canary" not in text and "Traceback" not in text and "test_cli" not in text


async def test_the_commands(
    db: Conn,
    db_url: str,
    web: Web,
    reader: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("DATABASE_URL", db_url)
    # The commands run in a thread here, and only the main one may handle signals.
    monkeypatch.setattr(asyncio.SelectorEventLoop, "add_signal_handler", lambda *_: None)
    parser = argparse.ArgumentParser()
    add_commands(parser)

    async def command(*words: str) -> tuple[int, str]:
        args = parser.parse_args(words)
        code = await asyncio.to_thread(args.run, args)
        return code, capsys.readouterr().out

    async def amount() -> Decimal:
        await db.rollback()
        price = (await list_products(db))[0].plans[0].prices[0].price
        assert price and price.value
        value = price.value
        return value.amount

    assert await command("run") == (0, "Done. 0 plans wait for a decision.\n")
    assert not is_running(reader)
    assert await command("held") == (0, "Nothing is held.\n")
    assert (await command("run", "nope"))[0] == 1

    web.edit("$20", "$40")
    assert "1 plans wait" in (await command("run", "acme-db"))[1]
    assert '"$40 / month"' in (await command("held"))[1]
    assert (await command("approve", "acme-db/small"))[0] == 0
    assert await amount() == 40

    web.edit("$40", "$90")
    await command("run")
    assert (await command("reject", "acme-db/small"))[0] == 0
    assert (await command("reject", "acme-db/small"))[0] == 1
    assert await amount() == 40

    # Another product on the page has a plan with the same name.
    web.pages[PRICES] += (
        "# Apps\n| Plan | Size | Price |\n|---|---|---|\n| Small | XL | $90 / month |\n"
    )
    where = ["correct", "acme-db/small", "base", "90", "usd", "--url", PRICES]
    for quote, problem in {
        "$91 / month": "does not say 90 USD",
        "€90 / month": "does not say 90 USD",
        "$90 / year": "not_on_page",
        "| Small | XL | $90 / month |": "does not prove it",
    }.items():
        code, said = await command(*where, "--quote", quote)
        assert (code, problem in said) == (1, True)
    assert await amount() == 40
    assert (await command(*where, "--quote", "$90 / month"))[0] == 0
    assert await amount() == 90
    await db.rollback()
    assert (await store.published(db))["acme-db/small"].set_by_person
    await refresh(db)
    assert await amount() == 90
