"""Where the logos come from, and that a bad download never replaces a good one."""

import argparse
import asyncio
import socket
import zlib
from collections.abc import Callable
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest

from stack_finder import ai, prices, reader, stories, workflow
from stack_finder.categories import ABOUT
from stack_finder.db import Conn
from stack_finder.prices import add_commands, list_products, logos, store, vendors
from stack_finder.shapes import Category, Project, ProjectSource, Report, RunRequest
from stack_finder.sizes import SIZES

from ..conftest import start
from ..people import A_ID
from .conftest import VENDORS, nested

PNG = (logos.FOLDER / "neon.png").read_bytes()
OLD = (logos.FOLDER / "vultr.png").read_bytes()
ICO = (logos.FOLDER / "northflank.ico").read_bytes()
LOGO = "https://acme.example.com/icon.png"
PUBLIC = "93.184.216.34"

type Answer = Callable[[httpx.Request], httpx.Response]


def saved(folder: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in folder.iterdir()}


def acme(source: str = LOGO) -> list[vendors.Listing]:
    logo = f'logo = {{ file = "acme.png", from = "{source}" }}\nchecked ='
    return [*vendors.parse(VENDORS.replace("checked =", logo, 1)).values()]


def resolve(monkeypatch: pytest.MonkeyPatch, *addresses: str) -> None:
    """What each next DNS lookup finds. The last one stays."""
    left = [*addresses]

    def getaddrinfo(*args: object, **kwargs: object) -> object:
        address = left.pop(0) if len(left) > 1 else left[0]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 0))]

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


@pytest.fixture
def online(monkeypatch: pytest.MonkeyPatch) -> Callable[[Answer], list[httpx.Request]]:
    """Answers downloads, and returns the requests that were made."""

    def start(answer: Answer) -> list[httpx.Request]:
        seen: list[httpx.Request] = []

        def handle(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return answer(request)

        real = httpx.AsyncClient

        def client(**options: object) -> httpx.AsyncClient:
            assert options["trust_env"] is False
            return real(transport=httpx.MockTransport(handle))

        monkeypatch.setattr(logos.httpx, "AsyncClient", client)
        return seen

    resolve(monkeypatch, PUBLIC)
    return start


def body(data: bytes) -> httpx.Response:
    return httpx.Response(200, stream=httpx.ByteStream(data))


async def test_a_logo_is_saved_from_the_address_that_was_checked(
    online: Callable[[Answer], list[httpx.Request]], tmp_path: Path
) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/icon.png":
            return httpx.Response(302, headers={"location": "/new.png"})
        return body(PNG)

    seen = online(answer)
    folder = tmp_path / "logos"
    assert await logos.save_logos(acme(), folder) == ["acme.png: saved"]
    assert [r.url.host for r in seen] == [PUBLIC] * 2
    assert {r.headers["host"] for r in seen} == {"acme.example.com"}
    assert {r.extensions["sni_hostname"] for r in seen} == {"acme.example.com"}
    assert await logos.save_logos(acme(), folder) == ["acme.png: unchanged"]
    assert saved(folder) == {"acme.png": PNG}


def no_answer(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectTimeout("canary")


def moved(to: str) -> Answer:
    return lambda request: httpx.Response(302, headers={"location": to})


@pytest.mark.parametrize(
    "answer",
    [
        no_answer,
        lambda _: httpx.Response(404),
        lambda _: body(b""),
        lambda _: body(b"<html>Blocked</html>"),
        lambda _: body(b"<svg onload='alert(1)'/>"),
        lambda _: body(ICO),  # not the PNG that was named
        lambda _: body(PNG[:-1]),
        lambda _: body(PNG + bytes(logos.MAX_BYTES)),
        moved("/again.png"),
    ],
)
async def test_a_failed_download_keeps_the_last_good_logo(
    online: Callable[[Answer], list[httpx.Request]], tmp_path: Path, answer: Answer
) -> None:
    online(answer)
    (tmp_path / "acme.png").write_bytes(OLD)
    (said,) = await logos.save_logos(acme(), tmp_path)
    assert said.startswith("acme.png: failed, kept the last one: ")
    assert saved(tmp_path) == {"acme.png": OLD}


@pytest.mark.parametrize(
    "to",
    ["https://tracker.example.net/x.png?signature=abc", "http://acme.example.com/x.png"],
)
async def test_a_redirect_elsewhere_is_not_followed(
    online: Callable[[Answer], list[httpx.Request]], tmp_path: Path, to: str
) -> None:
    seen = online(moved(to))
    (said,) = await logos.save_logos(acme(), tmp_path)
    assert said.endswith(" is not https://acme.example.com")
    assert "signature" not in said
    assert len(seen) == 1


async def test_a_redirect_is_not_followed_when_the_name_now_points_inside(
    online: Callable[[Answer], list[httpx.Request]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = online(moved("/new.png"))
    resolve(monkeypatch, PUBLIC, "10.0.0.1")
    (said,) = await logos.save_logos(acme(), tmp_path)
    assert "private address" in said
    assert len(seen) == 1


@pytest.mark.parametrize("name", ["neon.png", "railway.png", "fly-io.ico", "northflank.ico"])
def test_only_whole_images_count(name: str) -> None:
    data = (logos.FOLDER / name).read_bytes()
    assert logos.kind(data) == Path(name).suffix
    assert not any(logos.kind(data[:end]) for end in range(0, len(data), 7))
    assert logos.kind(data[:-1]) is None


def test_a_png_needs_its_whole_picture() -> None:
    for name in ("neon.png", "heroku.png"):
        data = (logos.FOLDER / name).read_bytes()
        last, end = data.rindex(b"IDAT") - 4, data.index(b"IEND") - 4
        assert logos.kind(data[:last] + data[end:]) is None
    empty = bytes(4) + b"IDAT" + zlib.crc32(b"IDAT").to_bytes(4)
    assert logos.kind(PNG[: PNG.index(b"IDAT") - 4] + empty + PNG[-12:]) is None


@pytest.mark.parametrize("name", ["fly-io.ico", "hetzner.ico", "northflank.ico"])
def test_an_ico_needs_its_pictures(name: str) -> None:
    data = (logos.FOLDER / name).read_bytes()
    start = 6 + 16 * data[4]
    assert logos.kind(data[:start] + bytes(len(data) - start)) is None


async def test_a_private_address_is_never_asked(tmp_path: Path) -> None:
    (said,) = await logos.save_logos(acme("https://127.0.0.1/icon.png"), tmp_path)
    assert said.startswith("acme.png: failed, there is no earlier one: ")
    assert "private address" in said
    assert saved(tmp_path) == {}


async def test_a_vendor_without_a_logo_has_none(
    online: Callable[[Answer], list[httpx.Request]], tmp_path: Path
) -> None:
    seen = online(lambda _: body(PNG))
    list_ = [*vendors.parse(VENDORS).values()]
    assert [x.product.logo_url for x in list_] == [None]
    assert await logos.save_logos(list_, tmp_path) == []
    assert not seen


def test_the_command_fails_when_a_logo_does(
    online: Callable[[Answer], list[httpx.Request]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    online(no_answer)
    monkeypatch.setattr(logos.save_logos, "__defaults__", (tmp_path,))
    parser = argparse.ArgumentParser()
    add_commands(parser)
    args = parser.parse_args(["logos"])
    assert args.run(args) == 1
    printed = capsys.readouterr().out
    assert "neon.png: failed, there is no earlier one: the site was too slow" in printed
    assert "canary" not in printed


async def test_a_failed_download_never_says_what_the_error_said(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(logos, "_download", AsyncMock(side_effect=nested(httpx.ConnectError)))
    (said,) = await logos.save_logos(acme(), tmp_path)
    assert said == "acme.png: failed, there is no earlier one: ConnectError from ValueError"


# For the three oldest categories. Any other logo must come from the site of the product itself.
SITES = {
    "neon": "neon.com",
    "supabase": "supabase.com",
    "planetscale-postgres": "planetscale.com",
    "render-postgres": "render.com",
    "digitalocean-postgres": "digitalocean.com",
    "aiven-postgres": "aiven.io",
    "cockroachdb": "cockroachlabs.com",
    "render": "render.com",
    "railway": "railway.com",
    "fly-io": "fly.io",
    "digitalocean-app-platform": "digitalocean.com",
    "heroku": "herokucdn.com",
    "northflank": "northflank.com",
    "hetzner-cloud": "hetzner.com",
    "digitalocean-droplets": "digitalocean.com",
    "linode": "linode.com",
    "vultr": "vultr.com",
    "lightsail": "awsstatic.com",
}

# A vendor's own host for images, when its icon is not on the product's site.
IMAGE_HOSTS = {"gemini": "www.gstatic.com"}


def test_every_product_has_a_saved_logo_from_its_vendor() -> None:
    list_ = vendors.listings()
    old = {id for id, x in list_.items() if x.product.category not in ABOUT}
    assert old == set(SITES)
    sources: dict[str, tuple[str, str]] = {}
    for id, x in list_.items():
        assert x.product.logo_url and x.logo_from, id
        site = (SITES | IMAGE_HOSTS).get(id) or ".".join(
            httpx.URL(x.product.url).host.split(".")[-2:]
        )
        assert f".{httpx.URL(x.logo_from).host}".endswith(f".{site}"), id
        # One file has one source and one vendor.
        whose = (x.logo_from, x.product.vendor)
        assert sources.setdefault(x.product.logo_url, whose) == whose, id
        path = logos.FOLDER / x.product.logo_url.removeprefix("/logos/")
        assert logos.kind(path.read_bytes()) == path.suffix, id
    assert {p.name for p in logos.FOLDER.iterdir()} == {u.split("/")[-1] for u in sources}


def test_invented_vendors_have_no_logo() -> None:
    sample = Report.model_validate_json((files("stack_finder.sample") / "report.json").read_text())
    assert all(p.logo_url is None for p in sample.products)


async def test_logos_reach_the_catalog(db: Conn) -> None:
    for x in vendors.listings().values():  # also when the plans come from the database
        await store.adopt_file(db, x)
    listed = {p.id: p.logo_url for p in await list_products(db)}
    assert listed == {id: x.product.logo_url for id, x in vendors.listings().items()}


@pytest.mark.parametrize("category", ["database", "app_hosting", "server"])
async def test_logos_reach_a_saved_report(
    db: Conn, db_url: str, monkeypatch: pytest.MonkeyPatch, category: Category
) -> None:
    async def nothing(*args: object, **kwargs: object) -> list[object]:
        return []

    async def no_ai(*args: object, **kwargs: object) -> None:
        raise ai.AIError("offline")

    async def no_stories(*_: object, **__: object) -> stories.FoundStories:
        return stories.FoundStories([], [])

    monkeypatch.setattr(prices, "refresh", nothing)
    monkeypatch.setattr(reader, "read_pages", nothing)
    monkeypatch.setattr(stories, "fetch_stories", no_stories)
    monkeypatch.setattr(ai, "find_facts", no_ai)
    monkeypatch.setattr(ai, "explain", no_ai)
    project = Project(
        id="p1",
        source=ProjectSource(kind="description", text="An app"),
        name="App",
        summary="An app",
        needs=[],
        read_at=datetime.now(UTC),
    )
    request = RunRequest(project=project, category=category, size=SIZES[1])
    try:
        run = await start(db, request, db_url=db_url)
        async with asyncio.timeout(20):
            while run.status == "running":
                await asyncio.sleep(0.02)
                run = await workflow.get_run(db, run.id, A_ID) or run
                await db.commit()
    finally:
        await workflow.stop_background_runs()
    assert run.report, run.error
    assert {p.id: p.logo_url for p in run.report.products} == {
        id: x.product.logo_url
        for id, x in vendors.listings().items()
        if x.product.category == category
    }
