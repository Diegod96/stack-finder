"""Fetches pages through firecrawl-local, with Firecrawl's paid service as the backup."""

import asyncio
import os
import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

import httpx
from psycopg.types.json import Jsonb
from pydantic import ValidationError

from ..db import Conn
from ..permission import A_WRITE_MAY_TAKE_S, NotAllowed, ask_before_sending, check_allowed
from ..shapes import FailureReason, Page, PageRequest
from .text import plain, split_sections

AT_ONCE = 5
BACKUP_URL = "https://api.firecrawl.dev/v2/scrape"  # the only address that gets the key

# Seconds the reader may add to a page's own timeout: it can try a plain fetch and then
# Chrome, which always gets at least 10.
_CHROME_SECONDS = 10
_SPARE_SECONDS = 5

_WALL = re.compile(
    r"(verify|verifying|confirm) (that )?you are (a )?human|checking your browser"
    r"|verifying your browser|quick browser check|security checkpoint|security verification"
    r"|enable (js|javascript)|just a moment|attention required|access (is |has been )?denied"
    r"|you have been blocked|are you a robot|not a robot|captcha|unusual traffic"
    r"|pardon our interruption|press (&|and) hold",
    re.IGNORECASE,
)
_LOGIN_TITLE = re.compile(r"\W*(sign|log)[ -]?in\b", re.IGNORECASE)
_LOGIN_HEADING = re.compile(r"^ {0,3}#+\W*(sign|log)[ -]?in\b", re.IGNORECASE | re.MULTILINE)
_LOGIN_PATH = re.compile(r"/(log-?in|sign[-_]?in|sso|auth)(/|$)", re.IGNORECASE)
_WALL_LENGTH = 2_000  # a real page that mentions a captcha is longer than this
_LONGEST_URL = 2_000  # more than this does not fit in the cache's index


class _Failed(Exception):
    def __init__(self, reason: FailureReason, detail: str, *, try_backup: bool = True) -> None:
        super().__init__(detail)
        self.reason: FailureReason = reason
        self.try_backup = try_backup


async def read_pages(
    conn: Conn, requests: list[PageRequest], *, max_age_hours: float = 24
) -> list[Page]:
    """One Page for each request, in order. Never raises for a page that fails, only NotAllowed
    when the paid backup may not be used any more. Pages that were read are saved first.

    Pages are fetched one at a time, at most 5 at once. `max_age_hours=0` skips the cache.
    """
    pages = [_bad_address(r) or await _cached(conn, r, max_age_hours) for r in requests]
    slots = asyncio.Semaphore(AT_ONCE)
    # Never through a proxy from the environment, which would see the reader's token.
    async with httpx.AsyncClient(timeout=None, trust_env=False) as http:

        async def fetch(request: PageRequest) -> Page:
            async with slots:
                return await _fetch(http, request)

        missing = [i for i, page in enumerate(pages) if page is None]
        fetching = (fetch(requests[i]) for i in missing)
        fetched = await asyncio.gather(*fetching, return_exceptions=True)
    refused: BaseException | None = None
    for i, page in zip(missing, fetched, strict=True):
        if isinstance(page, BaseException):
            refused = page
            continue
        pages[i] = page
        if page.status == "ok":
            await _save(conn, page)
    if refused:
        raise refused
    return [page for page in pages if page is not None]


async def _cached(conn: Conn, request: PageRequest, max_age_hours: float) -> Page | None:
    if max_age_hours <= 0:
        return None
    found = await conn.execute(
        "select page from page_cache where url = %s and settings = %s "
        "and fetched_at > now() - make_interval(secs => %s)",
        [request.url, Jsonb(request.settings.model_dump(mode="json")), max_age_hours * 3600],
    )
    row = await found.fetchone()
    try:
        return Page.model_validate(row[0] | {"from_cache": True}) if row else None
    except ValidationError:
        return None  # saved by an older version


async def _save(conn: Conn, page: Page) -> None:
    await conn.execute(
        "insert into page_cache (url, settings, page, fetched_at) values (%s, %s, %s, %s) "
        "on conflict (url, settings) do update "
        "set page = excluded.page, fetched_at = excluded.fetched_at",
        [
            page.url,
            Jsonb(page.settings.model_dump(mode="json")),
            Jsonb(page.model_dump(mode="json")),
            page.fetched_at,
        ],
    )


async def _fetch(http: httpx.AsyncClient, request: PageRequest) -> Page:
    try:
        try:
            return await _scrape(http, request, backup_key=None)
        except _Failed as failed:
            key = os.environ.get("FIRECRAWL_API_KEY")
            if not key or not failed.try_backup:
                raise
            try:
                async with httpx.AsyncClient(
                    timeout=httpx.Timeout(None, write=A_WRITE_MAY_TAKE_S),
                    event_hooks={"request": [ask_before_sending]},
                ) as online:
                    await check_allowed()  # this one is paid for, and the reader took its time
                    return await _scrape(online, request, backup_key=key)
            except _Failed as second:
                # The reader's own reason says more about the page than the backup's.
                raise _Failed(failed.reason, f"{failed}. Backup: {second}") from None
    except _Failed as failed:
        reason, detail = failed.reason, str(failed)
    except NotAllowed:
        raise
    except Exception as error:  # one odd page must not lose the others
        reason, detail = "error", f"{type(error).__name__}: {error}"
    return _failed_page(request, reason, detail)


def _bad_address(request: PageRequest) -> Page | None:
    """Postgres would refuse these, and one refusal would lose every page."""
    if request.url.isprintable() and len(request.url.encode()) <= _LONGEST_URL:
        return None
    return _failed_page(request, "error", "The address is too long or has odd characters")


def _failed_page(request: PageRequest, reason: FailureReason, detail: str) -> Page:
    return Page(
        url=request.url,
        settings=request.settings,
        status="failed",
        failure=reason,
        detail=detail,
        fetched_at=datetime.now(UTC),
    )


async def _scrape(http: httpx.AsyncClient, request: PageRequest, *, backup_key: str | None) -> Page:
    settings = request.settings
    body: dict[str, Any] = {
        "url": request.url,
        "formats": ["markdown"],
        "onlyMainContent": settings.main_content_only,
        "timeout": settings.timeout_ms,
    }
    if settings.browser == "always":
        body["waitFor"] = 1  # the reader has no browser option; any wait makes it use Chrome
    if backup_key:
        body["maxAge"] = 0  # otherwise it may answer with a copy that is two days old
        url, headers = BACKUP_URL, {"Authorization": f"Bearer {backup_key}"}
    else:
        # Read now, not at import: the daily job picks a free port just before calling.
        base = os.environ.get("FIRECRAWL_LOCAL_URL")
        # Only for that address. Without one, whatever listens on the usual port gets no token.
        # Without spaces or line ends, which would make the HTTP library quote it in an error.
        token = "".join(os.environ.get("FIRECRAWL_LOCAL_TOKEN", "").split()) if base else ""
        url = f"{(base or 'http://127.0.0.1:3002').rstrip('/')}/v2/scrape"
        headers = {"Authorization": f"Bearer {token}"} if token else {}

    seconds = settings.timeout_ms / 1000
    try:
        async with asyncio.timeout(seconds + max(seconds, _CHROME_SECONDS) + _SPARE_SECONDS):
            response = await http.post(url, json=body, headers=headers)
    except TimeoutError:
        raise _Failed("timed_out", "The page took too long") from None
    except httpx.HTTPError as error:
        raise _Failed("error", f"Could not reach the page reader: {error!r}") from None
    try:
        reply = response.json()
        data = reply.get("data") or {}
        metadata = data.get("metadata") or {}
        markdown = data.get("markdown") or ""
    except (ValueError, AttributeError):
        raise _Failed("error", f"The page reader sent HTTP {response.status_code}") from None

    if response.status_code != 200 or not reply.get("success"):
        code, message = reply.get("code"), str(reply.get("error"))
        if response.status_code == 408 or code == "SCRAPE_TIMEOUT":
            raise _Failed("timed_out", message)
        # BLOCKED_TARGET is a private address, not a vendor turning us away.
        raise _Failed("error", message, try_backup=code != "BLOCKED_TARGET")

    # Postgres cannot store these characters.
    markdown = markdown.replace("\x00", "").encode("utf-8", "replace").decode()
    _check_content(request, data, metadata, markdown)
    if not backup_key and settings.browser != "auto":
        used = "always" if metadata.get("engine") == "local-browser" else "never"
        if used != settings.browser:
            raise _Failed("error", f"Could not read it with browser={settings.browser}")
    return Page(
        url=request.url,
        settings=settings,
        status="ok",
        detail=data.get("warning"),
        sections=split_sections(markdown),
        fetched_at=datetime.now(UTC),
    )


def _check_content(
    request: PageRequest, data: dict[str, Any], metadata: dict[str, Any], markdown: str
) -> None:
    """Raise when what came back is not the page that was asked for."""
    status = metadata.get("statusCode") or 200
    if data.get("blocked") or status in (401, 403, 407, 429):
        raise _Failed("blocked", f"The site refused the request (HTTP {status})")
    if status >= 400:
        raise _Failed("error", f"The site answered HTTP {status}", try_backup=status >= 500)
    text = " ".join(plain(markdown).split())
    title = str(metadata.get("title") or "")
    if len(text) < _WALL_LENGTH and _WALL.search(f"{title} {text}"):
        raise _Failed("blocked", "The site showed a bot check")
    came_from, moved_to = (
        _LOGIN_PATH.search(urlsplit(url).path)
        for url in (request.url, str(metadata.get("url") or ""))
    )
    asks_password = _LOGIN_HEADING.search(markdown) and "password" in text.casefold()
    if (moved_to and not came_from) or (
        len(text) < _WALL_LENGTH and (_LOGIN_TITLE.match(title) or asks_password)
    ):
        raise _Failed("blocked", "The site showed a login page")
    if not text:
        raise _Failed("empty", "The page had no text")
