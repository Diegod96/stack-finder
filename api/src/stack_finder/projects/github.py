"""Reads chosen files of a public GitHub repo, all at one commit. Nothing is cloned or run."""

import asyncio
import gzip
import io
import os
import posixpath
import re
import tarfile
import zlib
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
# Every file of a commit in one packed file. Also needs no login.
ARCHIVE = "https://codeload.github.com"
# Read one by one. The rest comes from the archive, when the project is not too big for that.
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
MAX_TEXT_BYTES = 6_000_000  # Of all the files that are read. More would take too long to check.
MAX_ARCHIVE_BYTES = 50_000_000
MAX_UNPACKED_BYTES = 100_000_000
MAX_ARCHIVE_FILES = 30_000
ARCHIVE_TIMEOUT_S = 15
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
                client, full_name, commit, tree["tree"], use_archive=not tree["truncated"]
            )
    except TimeoutError as error:
        raise ProjectNotReadable("GitHub took too long to answer.") from error
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
        raise ProjectNotReadable("GitHub could not be read. Try again later.") from error

    if tree["truncated"]:
        partial |= MAX_FILES.keys()
    partial.discard("readme")  # It says how to run the app, not what the app needs.
    repo = Repo(full_name, commit, files, partial, linked, more)
    all_read = not partial - {"other", "kubernetes"}  # Those two show no need.
    findings = await asyncio.to_thread(analyse, repo)
    needs, notes = build_needs(findings.clues, sqlite=findings.sqlite, all_read=all_read)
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
    client: httpx.AsyncClient,
    full_name: str,
    commit: str,
    tree: list[dict[str, Any]],
    use_archive: bool,
) -> tuple[dict[str, str], dict[str, str], list[str], set[str], str]:
    """The chosen files, more files for the categories with their own needs, a note for everything
    left out, the kinds not all read, and the linked Dockerfile."""
    groups: dict[str, list[str]] = {kind: [] for kind in MAX_FILES}
    too_big: list[str] = []
    partial: set[str] = set()
    pages: list[str] = []
    sizes = {str(entry["path"]): int(entry.get("size") or 0) for entry in tree}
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
    notes: list[str] = []
    for kind, paths in groups.items():
        by_depth = kind in ("manifest", "config", "kubernetes")
        paths.sort(key=lambda p: (p != linked, p.count("/"), p) if by_depth else reading_order(p))
    if too_big:
        notes.append(f"Too big to read: {_some(too_big)}")

    # The first files of each kind, then as many others as the archive has and we can check.
    chosen = [path for kind, paths in groups.items() for path in paths[: MAX_FILES[kind]]]
    others = [path for kind, paths in groups.items() for path in paths[MAX_FILES[kind] :]]
    texts: dict[str, str] = {}
    if (
        others
        and use_archive
        and len(tree) <= MAX_ARCHIVE_FILES
        and sum(sizes.values()) <= MAX_UNPACKED_BYTES
    ):
        room = MAX_TEXT_BYTES - sum(sizes[path] for path in chosen)
        fits = [path for path in others if (room := room - sizes[path]) >= 0]
        wanted = {*chosen, *fits, *pages}
        texts = await _read_archive(client, full_name, commit, wanted)
        chosen += [path for path in fits if path in texts]
    not_read = set(others) - set(chosen)
    for kind, paths in groups.items():
        if skipped := len(not_read.intersection(paths)):
            what = "code" if kind == "source" else kind
            notes.append(f"{skipped} of {len(paths)} {what} files were not read, to stay quick")
            partial.add(kind)

    rest = [path for path in groups["source"] if path in not_read]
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

    one_by_one = [path for path in [*chosen, *more] if path not in texts]
    for path, text in zip(one_by_one, await asyncio.gather(*map(read, one_by_one)), strict=True):
        if text is not None:
            texts[path] = text
    files = {path: texts[path] for path in chosen if path in texts}
    extra = {path: texts[path] for path in more if path in texts}
    if failed := [path for path in chosen if path not in files]:
        notes.append(f"Could not be read: {_some(failed)}")
        partial |= {kind for path in failed if (kind := kind_of(path))}
    return files, extra, notes, partial, linked


async def _read_archive(
    client: httpx.AsyncClient, full_name: str, commit: str, wanted: set[str]
) -> dict[str, str]:
    """The text of the wanted files, or of those that came before something went wrong."""
    packed = bytearray()
    try:
        async with (
            asyncio.timeout(ARCHIVE_TIMEOUT_S),
            client.stream("GET", f"{ARCHIVE}/{full_name}/tar.gz/{commit}") as response,
        ):
            if response.status_code != 200:
                return {}
            async for chunk in response.aiter_raw():
                packed += chunk
                if len(packed) > MAX_ARCHIVE_BYTES:
                    break
    except (httpx.HTTPError, TimeoutError):
        pass
    return await asyncio.to_thread(unpack, bytes(packed), wanted)


class _Limited:
    """Unpacks as it is read, and stops a small file that unpacks to a huge one."""

    def __init__(self, packed: bytes) -> None:
        self.file = gzip.GzipFile(fileobj=io.BytesIO(packed))
        self.left = MAX_UNPACKED_BYTES * 2  # Each file also has a header and some padding.

    def read(self, size: int) -> bytes:
        data = self.file.read(min(size, self.left))
        self.left -= len(data)
        return data


def unpack(packed: bytes, wanted: set[str]) -> dict[str, str]:
    """Files from a .tar.gz, in memory. Nothing is written to disk, and links are not followed."""
    texts: dict[str, str] = {}
    try:
        with tarfile.open(fileobj=_Limited(packed), mode="r|") as archive:  # pyright: ignore
            for entry in archive:
                path = entry.name.partition("/")[2]  # They are all in one folder.
                if entry.isreg() and path in wanted and entry.size <= MAX_FILE_BYTES:
                    if file := archive.extractfile(entry):
                        texts[path] = file.read().decode("utf-8", "replace")
    except (tarfile.TarError, OSError, EOFError, zlib.error, ValueError, RecursionError):
        pass  # The files that matter most are then read one by one.
    return texts


def _some(paths: list[str]) -> str:
    more = f" and {len(paths) - 3} more" if len(paths) > 3 else ""
    return ", ".join(paths[:3]) + more
