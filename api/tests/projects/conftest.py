import io
import json
import tarfile
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import pytest

from stack_finder.categories import ABOUT
from stack_finder.shapes import Need, Project

SAMPLE = Path(__file__).parents[1] / "fixtures" / "sample-project"
COMMIT = "4f1c2d9a7b3e5f60718293a4b5c6d7e8f9012345"


class Body(httpx.AsyncByteStream):
    """Arrives in pieces, as it does from a real server."""

    def __init__(self, content: bytes, piece: int = 1000) -> None:
        self.content = content
        self.piece = piece

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for start in range(0, len(self.content), self.piece):
            yield self.content[start : start + self.piece]


@dataclass
class Web:
    """Stands in for the internet. Records every request that would have left this machine."""

    answer: Callable[[httpx.Request], httpx.Response]
    requests: list[httpx.Request] = field(default_factory=list[httpx.Request])

    @property
    def urls(self) -> list[str]:
        return [str(request.url) for request in self.requests]


@pytest.fixture
def web(monkeypatch: pytest.MonkeyPatch) -> Web:
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    fake = Web(lambda request: httpx.Response(404))

    async def handle(_: object, request: httpx.Request) -> httpx.Response:
        fake.requests.append(request)
        response = fake.answer(request)
        return httpx.Response(
            response.status_code, headers=response.headers, stream=Body(response.content)
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)
    return fake


def packed(files: dict[str, str]) -> bytes:
    """The files as GitHub packs them, in one folder."""
    whole = io.BytesIO()
    with tarfile.open(fileobj=whole, mode="w:gz") as archive:
        for path, text in files.items():
            entry = tarfile.TarInfo(f"invoice-bell-4f1c2d9/{path}")
            entry.size = len(text.encode())
            archive.addfile(entry, io.BytesIO(text.encode()))
    return whole.getvalue()


def github(
    files: dict[str, str],
    links: dict[str, str] | None = None,
    name: str = "example/invoice-bell",
    archive: bytes | None = None,
    **about: object,
) -> Callable[[httpx.Request], httpx.Response]:
    """A fake GitHub that holds one repo. `links` are files that only point to another file."""
    repo = f"/repos/{name}"
    info = {
        "full_name": name,
        "private": False,
        "description": "Sends a reminder when an invoice is late",
        **about,
    }
    tree = [{"path": p, "type": "blob", "mode": "100644", "size": len(t)} for p, t in files.items()]
    for path, target in (links or {}).items():
        tree.append({"path": path, "type": "blob", "mode": "120000", "size": len(target)})
    files = files | (links or {})

    def answer(request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, request.url.path
        if host == "raw.githubusercontent.com":
            file = path.removeprefix(f"/{name}/{COMMIT}/")
            return httpx.Response(200, text=files[file]) if file in files else httpx.Response(404)
        if host == "codeload.github.com":
            assert path == f"/{name}/tar.gz/{COMMIT}"
            return httpx.Response(200 if archive else 404, content=archive or b"")
        assert host == "api.github.com"
        if path == repo:
            return httpx.Response(200, text=json.dumps(info))
        if path == f"{repo}/commits/HEAD":
            return httpx.Response(200, text=COMMIT)
        if path == f"{repo}/git/trees/{COMMIT}":
            return httpx.Response(200, json={"truncated": False, "tree": tree})
        return httpx.Response(404)

    return answer


def shared_needs(project: Project) -> list[Need]:
    """The needs of databases, app hosting and servers. The other categories have their own."""
    return [need for need in project.needs if need.categories[0] not in ABOUT]


@pytest.fixture
def sample_files() -> dict[str, str]:
    return {
        str(path.relative_to(SAMPLE)): path.read_text()
        for path in SAMPLE.rglob("*")
        if path.is_file()
    }
