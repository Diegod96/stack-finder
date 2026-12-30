import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest

from stack_finder.db import Conn
from stack_finder.permission import NotAllowed, only_while
from stack_finder.reader import check_quote, pages, read_pages
from stack_finder.shapes import PageRequest, ReaderSettings

Reply = tuple[int, dict[str, Any]]


def scraped(markdown: str, status: int = 200, **more: Any) -> Reply:
    """What firecrawl-local 0.1.0 sends for a page it could load."""
    url = more.pop("final_url", "https://a.example.com/pricing")
    metadata = {"statusCode": status, "url": url, "engine": more.pop("engine", "local-fetch")}
    metadata |= {"title": more.pop("title", "Pricing")}
    data = {"markdown": markdown, "metadata": metadata, "source": "local"} | more
    return 200, {"success": True, "data": data}


class Reader:
    """Stands in for `firecrawl-local serve`, over real HTTP on this machine."""

    def __init__(self) -> None:
        self.replies: dict[str, Reply | None] = {}  # None never answers
        self.asked: list[dict[str, Any]] = []
        self.headers: list[str] = []
        self.busy = self.most_busy = 0
        self.pause = 0.0

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while True:
                head = (await reader.readuntil(b"\r\n\r\n")).decode().lower()
                length = int(head.split("content-length: ")[1].split("\r\n")[0])
                body = json.loads(await reader.readexactly(length))
                self.asked.append(body)
                self.headers.append(head)
                self.busy += 1
                self.most_busy = max(self.most_busy, self.busy)
                await asyncio.sleep(self.pause)
                reply = self.replies[body["url"]]
                if reply is None:
                    await asyncio.sleep(60)
                    return
                self.busy -= 1
                content = json.dumps(reply[1]).encode()
                writer.write(
                    f"HTTP/1.1 {reply[0]} OK\r\nContent-Length: {len(content)}\r\n".encode()
                )
                writer.write(b"Content-Type: application/json\r\n\r\n" + content)
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError, asyncio.CancelledError):
            pass
        finally:
            writer.close()


@pytest.fixture
async def reader(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Reader]:
    fake = Reader()
    server = await asyncio.start_server(fake.handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    monkeypatch.setenv("FIRECRAWL_LOCAL_URL", f"http://127.0.0.1:{port}")
    yield fake
    server.close()


def ask(*urls: str, **settings: Any) -> list[PageRequest]:
    return [PageRequest(url=u, settings=ReaderSettings(**settings)) for u in urls]


async def test_a_price_past_8000_characters_is_found(db: Conn, reader: Reader) -> None:
    text = "# Pricing\n\n" + "Words about the cloud. " * 1_000 + "\n\n## Pro\n\n$19 a month\n"
    reader.replies["https://a.example.com"] = scraped(text)
    [page] = await read_pages(db, ask("https://a.example.com"))
    assert text.index("$19") > 8_000
    assert "".join(s.text for s in page.sections) == text
    assert check_quote("$19 a month", page, "Pro").ok


async def test_one_slow_page_does_not_lose_the_rest(
    db: Conn, reader: Reader, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pages, "_CHROME_SECONDS", 0.2)
    monkeypatch.setattr(pages, "_SPARE_SECONDS", 0.2)
    urls = [f"https://a.example.com/{i}" for i in range(4)]
    reader.replies = {url: scraped(f"Page {url}") for url in urls}
    reader.replies[urls[1]] = None
    result = await read_pages(db, ask(*urls, timeout_ms=200))
    assert [p.url for p in result] == urls
    assert [p.failure for p in result] == [None, "timed_out", None, None]


async def test_at_most_five_at_once_and_one_page_per_request(db: Conn, reader: Reader) -> None:
    urls = [f"https://a.example.com/{i}" for i in range(12)]
    reader.replies = {url: scraped("Hello") for url in urls}
    reader.pause = 0.03
    assert all(p.status == "ok" for p in await read_pages(db, ask(*urls)))
    assert reader.most_busy == 5
    assert sorted(body["url"] for body in reader.asked) == sorted(urls)


BOT_WALL = "Please enable JS and disable any ad blocker"


@pytest.mark.parametrize(
    ("reply", "failure"),
    [
        (scraped(BOT_WALL, 403, blocked=True), "blocked"),
        (scraped(BOT_WALL), "blocked"),
        (scraped("## Performing security verification"), "blocked"),
        (scraped("One moment", title="Just a moment..."), "blocked"),
        (scraped("Too many requests", 429), "blocked"),
        (scraped("# Sign in to Example", title="Sign in to Example"), "blocked"),
        (scraped("Email\n\nPassword", final_url="https://a.example.com/login?to=x"), "blocked"),
        (scraped("Terms. " * 500, final_url="https://a.example.com/login"), "blocked"),
        (scraped("Email\nPassword", final_url="https://a.example.com/auth?next=/x"), "blocked"),
        (scraped("  ## Sign in\nEmail\nPassword", title="Example"), "blocked"),
        (scraped("# Sign in to continue\nEmail\nPassword", title="Example Account"), "blocked"),
        (scraped("Page not found", 404), "error"),
        (scraped(" \n![](https://a.example.com/logo.png)"), "empty"),
        ((408, {"success": False, "code": "SCRAPE_TIMEOUT", "error": "Timed out"}), "timed_out"),
        ((502, {"success": False, "code": "FETCH_FAILED", "error": "dns error"}), "error"),
        ((403, {"success": False, "code": "BLOCKED_TARGET", "error": "private"}), "error"),
    ],
)
async def test_says_why_a_page_failed_and_never_caches_it(
    db: Conn, reader: Reader, reply: Reply, failure: str
) -> None:
    url = "https://a.example.com/pricing"
    reader.replies[url] = reply
    [page] = await read_pages(db, ask(url))
    assert (page.status, page.failure) == ("failed", failure)
    assert page.detail and not page.sections
    row = await (await db.execute("select count(*) from page_cache")).fetchone()
    assert row == (0,)
    reader.replies[url] = scraped("$5 a month")
    assert (await read_pages(db, ask(url)))[0].status == "ok"


async def test_a_long_page_may_mention_captchas_and_signing_in(db: Conn, reader: Reader) -> None:
    text = "Sign in with one click. No captcha. " * 200
    reader.replies["https://a.example.com"] = scraped(text, title="Sign in with Example")
    assert (await read_pages(db, ask("https://a.example.com")))[0].status == "ok"


async def test_an_address_the_database_refuses_does_not_lose_the_rest(
    db: Conn, reader: Reader
) -> None:
    good = "https://a.example.com"
    reader.replies[good] = scraped("$5")
    bad = [f"{good}/?q={'x' * 4_000}", f"{good}/\x00", f"{good}/\ud800"]
    result = await read_pages(db, ask(*bad, good))
    assert [p.failure for p in result] == ["error", "error", "error", None]


async def test_a_reader_that_is_not_running_fails_the_page(
    db: Conn, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FIRECRAWL_LOCAL_URL", "http://127.0.0.1:9")
    [page] = await read_pages(db, ask("https://a.example.com"))
    assert page.failure == "error"


async def test_cache_is_by_address_and_settings(db: Conn, reader: Reader) -> None:
    url = "https://a.example.com"
    reader.replies[url] = scraped("$5 \x00a month")
    [first] = await read_pages(db, ask(url))
    [again] = await read_pages(db, ask(url))
    assert (first.from_cache, again.from_cache, len(reader.asked)) == (False, True, 1)
    assert again.sections == first.sections and again.fetched_at == first.fetched_at
    [other] = await read_pages(db, ask(url, main_content_only=False))
    [fresh] = await read_pages(db, ask(url), max_age_hours=0)
    assert not other.from_cache and not fresh.from_cache
    await db.execute("update page_cache set fetched_at = now() - interval '2 days'")
    assert not (await read_pages(db, ask(url)))[0].from_cache


async def test_browser_setting_is_obeyed_or_the_page_fails(db: Conn, reader: Reader) -> None:
    url = "https://a.example.com"
    reader.replies[url] = scraped("Hi", engine="local-browser")
    assert (await read_pages(db, ask(url, browser="always")))[0].status == "ok"
    assert reader.asked[-1]["waitFor"] > 0
    assert (await read_pages(db, ask(url, browser="never")))[0].failure == "error"


async def test_backup_is_used_only_with_a_key_and_only_it_sees_the_key(
    db: Conn, reader: Reader, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert pages.BACKUP_URL.startswith("https://api.firecrawl.dev/")
    backup = Reader()
    server = await asyncio.start_server(backup.handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    monkeypatch.setattr(pages, "BACKUP_URL", f"http://127.0.0.1:{port}/v2/scrape")
    walled, private, both = (f"https://a.example.com/{n}" for n in ("wall", "private", "both"))
    reader.replies = {
        walled: scraped(BOT_WALL, 403, blocked=True),
        private: (403, {"success": False, "code": "BLOCKED_TARGET", "error": "private"}),
        both: scraped(BOT_WALL, 403, blocked=True),
    }
    metadata = {"statusCode": 200, "title": "Pricing", "sourceURL": walled}
    backup.replies = {
        walled: (200, {"success": True, "data": {"markdown": "$5", "metadata": metadata}}),
        both: (402, {"success": False, "error": "Payment Required: Insufficient credits"}),
    }
    assert (await read_pages(db, ask(walled)))[0].failure == "blocked"
    assert not backup.asked

    monkeypatch.setenv("FIRECRAWL_API_KEY", "fc-made-up")
    monkeypatch.setenv("FIRECRAWL_LOCAL_TOKEN", "for-the-\nreader\n")
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")  # nothing for the reader goes there
    monkeypatch.setenv("NO_PROXY", f"127.0.0.1:{port}")
    result = await read_pages(db, ask(walled, private, both))
    assert [p.failure for p in result] == [None, "error", "blocked"]
    assert {body["url"] for body in backup.asked} == {walled, both}
    assert all(body["maxAge"] == 0 for body in backup.asked)
    assert all("authorization: bearer fc-made-up" in head for head in backup.headers)
    assert not any("fc-made-up" in head for head in reader.headers)
    assert all("authorization: bearer for-the-reader" in head for head in reader.headers[1:])
    assert not any("for-the-reader" in head for head in [reader.headers[0], *backup.headers])
    server.close()


@pytest.mark.parametrize("last", [False, True])
async def test_a_no_to_the_backup_keeps_the_pages_that_were_read(
    last: bool, db: Conn, reader: Reader, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Also when it is only said once connected, right before the first byte."""
    backup = Reader()
    server = await asyncio.start_server(backup.handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    monkeypatch.setattr(pages, "BACKUP_URL", f"http://127.0.0.1:{port}/v2/scrape")
    monkeypatch.setenv("FIRECRAWL_API_KEY", "fc-made-up")
    walled, fine = (f"https://a.example.com/{n}" for n in ("wall", "fine"))
    reader.replies = {walled: scraped(BOT_WALL, 403, blocked=True), fine: scraped("$5")}

    async def no() -> None:
        raise NotAllowed

    async def ok() -> None:
        pass

    @asynccontextmanager
    async def no_longer() -> AsyncIterator[None]:
        raise NotAllowed
        yield

    if last:
        only_while(ok, no_longer)
    else:
        only_while(no)
    with pytest.raises(NotAllowed):
        await read_pages(db, ask(walled, fine))
    assert not backup.asked
    assert (await read_pages(db, ask(fine)))[0].from_cache
    server.close()
