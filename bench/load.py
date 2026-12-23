"""The work that is timed, done the way the price job does it: `read_pages`, then Postgres.

`run.py` runs this next to the API, on the Mac or in the API's container. It prints a line of JSON
for each page. It only needs `stack_finder`, so it can be piped into the container.
"""

import asyncio
import hashlib
import json
import re
import sys
import time
from typing import Any

import httpx
import psycopg

from stack_finder.db import database_url
from stack_finder.prices.vendors import listings
from stack_finder.reader import plain, read_pages
from stack_finder.shapes import PageRequest, ReaderSettings

# A public site made for testing scrapers. Page N has the same ten quotes on both addresses, but
# on the second one they are only there after JavaScript has run.
SITE = "https://quotes.toscrape.com"
PAGES = {
    "static": [f"{SITE}/page/{n}/" for n in range(1, 11)],
    "js": [f"{SITE}/js/page/{n}/" for n in range(1, 11)],
}
INPUTS = [*PAGES["static"], *PAGES["js"], f"{SITE}/static/jquery.js", f"{SITE}/static/main.css"]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def words(text: str) -> str:
    return " ".join(plain(text).split())


async def inputs() -> dict[str, Any]:
    """The hash of everything the pages are made of, and the quotes each page must show."""
    async with httpx.AsyncClient(timeout=30) as http:
        raw = {url: (await http.get(url)).raise_for_status().content for url in INPUTS}
    quotes: dict[str, list[str]] = {}
    for static, js in zip(PAGES["static"], PAGES["js"], strict=True):
        page = raw[js].decode()
        found = re.search(r"var data = (\[.*?\n\]);", page, re.DOTALL)
        assert found, f"no quotes in {js}"
        quotes[static] = quotes[js] = [words(q["text"]) for q in json.loads(found[1])]
        # They are only in the script, so whoever returns them has run the JavaScript.
        shown = words(re.sub(r"<script.*?</script>", "", page, flags=re.DOTALL))
        assert not any(q in shown for q in quotes[js]), f"{js} does not need JavaScript"
    return {"sha256": {url: sha(body) for url, body in raw.items()}, "quotes": quotes}


async def read(phase: str, urls: list[str], at_once: int, quotes: dict[str, Any], **how: Any):
    todo = list(enumerate(urls))[::-1]

    async def worker() -> None:
        async with await psycopg.AsyncConnection.connect(database_url()) as conn:
            while todo:
                _, url = todo.pop()
                request = PageRequest(url=url, settings=ReaderSettings(**how))
                started = time.time()
                page = (await read_pages(conn, [request], max_age_hours=0))[0]
                took = time.time() - started
                await conn.commit()
                text = "".join(s.text for s in page.sections)
                seen = words(text)
                missing = [q for q in quotes.get(url, []) if q not in seen]
                say(
                    phase=phase,
                    url=url,
                    at=started,
                    seconds=took,
                    failure=page.failure,
                    detail=page.detail if page.failure else None,
                    missing=len(missing),
                    chars=len(text),
                    sha256=sha(text.encode()),
                )

    began = time.time()
    await asyncio.gather(*(worker() for _ in range(at_once)))
    say(phase=phase, began=began, ended=time.time(), pages=len(urls), at_once=at_once)


def say(**line: Any) -> None:
    print(json.dumps(line), flush=True)


async def network() -> None:
    """A plain fetch without the reader: what the network alone costs from here."""
    for url in PAGES["static"]:
        started = time.time()
        async with httpx.AsyncClient(timeout=30) as http:
            (await http.get(url)).raise_for_status()
        say(phase="network", url=url, at=started, seconds=time.time() - started)


async def main(phases: list[str], quotes: dict[str, Any]) -> None:
    static, js = PAGES["static"], PAGES["js"]
    for phase in phases:
        match phase:
            case "network":
                await network()
            case "first":
                await read("first static", static[:1], 1, quotes)
                await read("first js", js[:1], 1, quotes)
            case "warm":
                await read("static x1", static, 1, quotes)
                await read("js x1", js, 1, quotes)
                await read("static x5", static * 2, 5, quotes)
                await read("js x5", js * 2, 5, quotes)
            case "idle":
                await asyncio.sleep(60)
                await read("after 60s idle", js[:1], 1, quotes)
            case "heavy":  # what four tools at once ask for, in real vendor pages
                pages = {
                    s.url: None
                    for x in listings().values()
                    for s in x.product.sources
                    if s.covers == "prices" and s.kind != "data"
                }
                await read("heavy x20", [*pages][:20], 20, {}, browser="always")
            case _:
                raise SystemExit(f"no phase {phase}")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1].split(","), json.loads(sys.argv[2])))
