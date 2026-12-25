"""Reads chosen files of a public GitHub repo, all at one commit. Nothing is cloned or run."""

import asyncio
import os
import posixpath
import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote
from uuid import uuid4

import httpx

from ..categories import ABOUT, FEATURES
from ..shapes import Project, ProjectSource
from .code import Repo, analyse, could_be_code, is_page, kind_of, reading_order
from .needs import build_needs
from .net import ProjectNotReadable, read_limited

API = "https://api.github.com"
# Public files at a commit. Needs no login, and does not use up the 60 free API calls an hour.
RAW = "https://raw.githubusercontent.com"
MAX_FILES = {
    "manifest": 20,
    "config": 20,
    "readme": 3,
    "database": 40,
    "source": 150,
    "kubernetes": 20,
}
# More files for each category with its own needs: source files, when the ones above are not all of
# them, and then web pages.
MORE_FILES = 10
MAX_FILE_BYTES = 200_000
AT_ONCE = 16
TIMEOUT_S = 60
FOUND_IN_CODE = "Found in the code:"  # In a summary, what comes after it names needs of any kind.

_LINK = re.compile(
    r"(?:https?://)?(?:www\.)?github\.com/([A-Za-z0-9-]+)/([\w.-]+?)(?:\.git)?(/[^?#]*)?(?:[?#].*)?",
    re.I,
)


async def read_github(source: ProjectSource) -> Project:
    match = _LINK.fullmatch(source.text.strip())
    if not match or match[2] in (".", ".."):
        raise ProjectNotReadable("That is not a link to a GitHub project.")
    unknowns: list[str] = []
    if (match[3] or "/").strip("/"):
        unknowns.append("The link points inside the project. Its main branch was read instead")
    try:
        async with (
            asyncio.timeout(TIMEOUT_S),
            httpx.AsyncClient(timeout=20, trust_env=False) as client,
        ):
            about = (await _api(client, f"/repos/{match[1]}/{match[2]}")).json()
            if about["private"]:
                raise ProjectNotReadable("That project is private. Only public ones can be read.")
            full_name = str(about["full_name"])
            head = f"/repos/{full_name}/commits/HEAD"
            commit = (await _api(client, head, "application/vnd.github.sha")).text.strip()
            if not re.fullmatch(r"[0-9a-f]{40,64}", commit):
                raise ValueError("not a commit")
            tree = (await _api(client, f"/repos/{full_name}/git/trees/{commit}?recursive=1")).json()
            if tree["truncated"]:
                unknowns.append("The project is too big for GitHub to list, so files were missed")
            files, more, left_out, partial, linked = await _read_files(
                client, full_name, commit, tree["tree"]
            )
    except TimeoutError as error:
        raise ProjectNotReadable("GitHub took too long to answer.") from error
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
        raise ProjectNotReadable("GitHub could not be read. Try again later.") from error

    if tree["truncated"]:
        partial |= MAX_FILES.keys()
    partial.discard("readme")  # It says how to run the app, not what the app needs.
    repo = Repo(full_name, commit, files, partial, linked, more)
    findings = await asyncio.to_thread(analyse, repo)
    needs, notes = build_needs(findings.clues, sqlite=findings.sqlite)
    unknowns += [*left_out, *findings.unknowns, *notes]
    if not files:
        unknowns.append("No files that show how the project is built were found")
    unknowns.append("How much data the project stores and sends")
    sure = {name for name, clue in findings.clues.items() if clue.level in ("must", "nice")}
    found = [label for name, (label, _) in FEATURES.items() if name in sure]
    about_line = " ".join(str(about.get("description") or "").split())[:300].rstrip(".")
    in_code = f"{FOUND_IN_CODE} {', '.join(found)}." if found else ""
    return Project(
        id=uuid4().hex,
        source=source,
        name=full_name.partition("/")[2],
        commit=commit,
        summary=" ".join(filter(None, [about_line and f"{about_line}.", in_code]))
        or "The project does not say what it does.",
        needs=needs,
        uses=findings.uses,
        memory=findings.memory,
        unknowns=unknowns,
        read_at=datetime.now(UTC),
    )


async def _api(
    client: httpx.AsyncClient, path: str, accept: str = "application/vnd.github+json"
) -> httpx.Response:
    headers = {"Accept": accept, "User-Agent": "stack-finder"}
    if token := os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    response = await client.get(f"{API}{path}", headers=headers)
    if response.has_redirect_location:  # The project was renamed.
        target = response.headers["location"]
        if not target.startswith(f"{API}/"):
            raise ProjectNotReadable("GitHub sent an answer that could not be followed.")
        response = await client.get(target, headers=headers)
    if response.status_code == 200:
        return response
    if response.status_code in (404, 451):
        raise ProjectNotReadable("That project is private or does not exist.")
    if response.status_code == 409:
        raise ProjectNotReadable("That project is empty.")
    if response.status_code == 401:
        raise ProjectNotReadable("GitHub did not accept the saved GITHUB_TOKEN.")
    if response.status_code in (403, 429):
        raise ProjectNotReadable("GitHub is limiting requests right now. Try again in an hour.")
    raise ProjectNotReadable("GitHub could not be read. Try again later.")


async def _read_files(
    client: httpx.AsyncClient, full_name: str, commit: str, tree: list[dict[str, Any]]
) -> tuple[dict[str, str], dict[str, str], list[str], set[str], str]:
    """The chosen files, more files for the categories with their own needs, a note for everything
    left out, the kinds not all read, and the linked Dockerfile."""
    groups: dict[str, list[str]] = {kind: [] for kind in MAX_FILES}
    too_big: list[str] = []
    partial: set[str] = set()
    pages: list[str] = []
    linked = ""  # The file that a Dockerfile at the top points to.
    for entry in tree:
        path = str(entry["path"])
        kind = kind_of(path) if entry["type"] == "blob" else None
        if entry["mode"] == "120000":  # A link, which GitHub serves as the other file's path.
            linked = path if path == "Dockerfile" else linked
        elif kind and entry["size"] > MAX_FILE_BYTES:
            too_big.append(path)
            partial.add(kind)
        elif kind:
            groups[kind].append(path)
            if kind == "kubernetes":  # Read for its memory only.
                partial.add("other")
        elif is_page(path) and entry["type"] == "blob" and entry["size"] <= MAX_FILE_BYTES:
            pages.append(path)
        elif entry["type"] != "tree" and could_be_code(path):
            partial.add("other")

    gate = asyncio.Semaphore(AT_ONCE)

    async def read(path: str) -> str | None:
        async with gate:
            try:
                url = f"{RAW}/{full_name}/{commit}/{quote(path)}"
                async with client.stream(
                    "GET", url, headers={"Accept-Encoding": "gzip"}
                ) as response:
                    if response.status_code != 200:
                        return None
                    body = await read_limited(response, MAX_FILE_BYTES)
            except httpx.HTTPError:
                return None
        return body.decode("utf-8", "replace") if len(body) <= MAX_FILE_BYTES else None

    if linked:
        linked = posixpath.normpath((await read(linked) or "").strip())
        real = {e["path"] for e in tree if e["type"] == "blob" and e["mode"] != "120000"}
        linked = linked if linked in real else ""
        if linked and linked not in groups["config"] + too_big:
            groups["config"].append(linked)
    chosen: list[str] = []
    notes: list[str] = []
    for kind, paths in groups.items():
        by_depth = kind in ("manifest", "config", "kubernetes")
        paths.sort(key=lambda p: (p != linked, p.count("/"), p) if by_depth else reading_order(p))
        chosen += paths[: MAX_FILES[kind]]
        if (skipped := len(paths) - MAX_FILES[kind]) > 0:
            what = "code" if kind == "source" else kind
            notes.append(f"{skipped} of {len(paths)} {what} files were not read, to stay quick")
            partial.add(kind)
    if too_big:
        notes.append(f"Too big to read: {_some(too_big)}")

    rest = groups["source"][MAX_FILES["source"] :]
    pages.sort(key=lambda p: (p.count("/"), p))
    more = [
        path
        for about in ABOUT.values()
        for path in [
            *(p for p in rest if about.read_first.search(p)),
            *sorted(pages, key=lambda p: not about.read_first.search(p)),
        ][:MORE_FILES]
    ]
    more = list(dict.fromkeys(more))

    paths = [*chosen, *more]
    texts = dict(zip(paths, await asyncio.gather(*map(read, paths)), strict=True))
    files = {path: text for path in chosen if (text := texts[path]) is not None}
    extra = {path: text for path in more if (text := texts[path]) is not None}
    if failed := [path for path in chosen if path not in files]:
        notes.append(f"Could not be read: {_some(failed)}")
        partial |= {kind for path in failed if (kind := kind_of(path))}
    return files, extra, notes, partial, linked


def _some(paths: list[str]) -> str:
    more = f" and {len(paths) - 3} more" if len(paths) > 3 else ""
    return ", ".join(paths[:3]) + more
