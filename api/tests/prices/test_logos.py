"""Where the logos come from, and that a bad download never replaces a good one."""

import argparse
import json
from collections.abc import Callable
from importlib.resources import files
from pathlib import Path

import httpx
import pytest

from stack_finder.db import Conn
from stack_finder.prices import add_commands, list_products, logos, store, vendors
from stack_finder.projects import ProjectNotReadable
from stack_finder.shapes import Report

from .conftest import VENDORS

PNG = b"\x89PNG\r\n\x1a\n" + b"new" + b"IEND\xaeB`\x82"
OLD = PNG.replace(b"new", b"old")
LOGO = "https://acme.example.com/icon.png"

type Answer = Callable[[httpx.Request], httpx.Response]


def saved(folder: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in folder.iterdir()}


def acme(source: str = LOGO) -> list[vendors.Listing]:
    logo = f'logo = {{ file = "acme.png", from = "{source}" }}\nchecked ='
    return [*vendors.parse(VENDORS.replace("checked =", logo, 1)).values()]


@pytest.fixture
def online(monkeypatch: pytest.MonkeyPatch) -> Callable[[Answer], list[httpx.Request]]:
    """Answers downloads, and returns the requests that were made."""

    async def check(url: str) -> tuple[httpx.URL, list[str]]:
        if "private" in url:
            raise ProjectNotReadable("private address")
        return httpx.URL(url), ["93.184.216.34"]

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

    monkeypatch.setattr(logos, "check", check)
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
    assert [r.url.host for r in seen] == ["93.184.216.34"] * 2
    assert {r.headers["host"] for r in seen} == {"acme.example.com"}
    assert {r.extensions["sni_hostname"] for r in seen} == {"acme.example.com"}
    assert await logos.save_logos(acme(), folder) == ["acme.png: unchanged"]
    assert saved(folder) == {"acme.png": PNG}


def no_answer(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectTimeout("too slow")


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
        lambda _: body(b"\x00\x00\x01\x00" + bytes(40)),  # an ICO, not the PNG that was named
        lambda _: body(PNG[:-4]),
        lambda _: body(PNG[:8] + bytes(logos.MAX_BYTES) + PNG[8:]),
        moved("https://tracker.example.net/icon.png"),
        moved("http://acme.example.com/icon.png"),
        moved("https://private.example.com/icon.png"),
        moved(LOGO),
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
    assert "neon.png: failed, there is no earlier one: too slow" in capsys.readouterr().out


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


def test_every_product_has_a_saved_logo_from_its_vendor() -> None:
    list_ = vendors.listings()
    assert set(list_) == set(SITES)
    sources: dict[str, tuple[str, str]] = {}
    for id, x in list_.items():
        assert x.product.logo_url and x.logo_from, id
        assert f".{httpx.URL(x.logo_from).host}".endswith(f".{SITES[id]}"), id
        # One file has one source and one vendor.
        whose = (x.logo_from, x.product.vendor)
        assert sources.setdefault(x.product.logo_url, whose) == whose, id
        path = logos.FOLDER / x.product.logo_url.removeprefix("/logos/")
        assert logos.kind(path.read_bytes()) == path.suffix, id
    assert {p.name for p in logos.FOLDER.iterdir()} == {u.split("/")[-1] for u in sources}


async def test_logos_reach_the_catalog_and_reports(db: Conn) -> None:
    expected = {id: x.product.logo_url for id, x in vendors.listings().items()}
    for x in vendors.listings().values():  # also when the plans come from the database
        await store.adopt_file(db, x)
    products = await list_products(db)
    assert {p.id: p.logo_url for p in products} == expected

    sample = Report.model_validate_json((files("stack_finder.sample") / "report.json").read_text())
    assert all(p.logo_url is None for p in sample.products)  # invented vendors
    data = json.loads(sample.model_copy(update={"products": products}).model_dump_json())
    report = Report.model_validate(data)
    assert {p.id: p.logo_url for p in report.products} == expected
