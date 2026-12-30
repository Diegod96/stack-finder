"""Downloads the logos named in lists/ into web/public/logos, where the page serves them.

Run by hand with `prices logos`. A logo that cannot be fetched keeps its last good file.
"""

import asyncio
import os
import struct
import zlib
from collections.abc import Iterable
from pathlib import Path

import httpx

from ..logs import kind_of
from ..projects import ProjectNotReadable, check
from .vendors import Listing

FOLDER = Path(__file__).parents[4] / "web/public/logos"
MAX_BYTES = 200_000
MAX_PIXEL_BYTES = 5_000_000  # unpacked
MAX_REDIRECTS = 5
TIMEOUT_S = 20


class BadLogo(Exception):
    """Why a logo was not saved."""


async def save_logos(chosen: Iterable[Listing], folder: Path = FOLDER) -> list[str]:
    """Says what happened, a line for each logo. Products can share one."""
    said: list[str] = []
    logos = {x.product.logo_url: x.logo_from for x in chosen}
    for logo_url, source in logos.items():
        if not logo_url or not source:
            continue
        path = folder / logo_url.removeprefix("/logos/")
        try:
            data = await _download(source)
            if kind(data) != path.suffix:
                raise BadLogo(f"it is not a {path.suffix} image")
        except (BadLogo, ProjectNotReadable, httpx.HTTPError, TimeoutError) as error:
            kept = "kept the last one" if path.exists() else "there is no earlier one"
            if isinstance(error, (BadLogo, ProjectNotReadable)):
                why = str(error)  # our own words
            elif isinstance(error, (httpx.TimeoutException, TimeoutError)):
                why = "the site was too slow"
            else:
                why = kind_of(error)
            said.append(f"{path.name}: failed, {kept}: {why}")
            continue
        if path.exists() and path.read_bytes() == data:
            said.append(f"{path.name}: unchanged")
            continue
        _save(path, data)
        said.append(f"{path.name}: saved")
    return said


def _save(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_suffix(".new")
    new.write_bytes(data)
    os.replace(new, path)  # never a half-written logo


def kind(data: bytes) -> str | None:
    """From the bytes, not the name, and only when the image is whole.

    SVG is left out on purpose: it can hold scripts.
    """
    if _is_png(data):
        return ".png"
    return ".ico" if _is_ico(data) else None


def _is_png(data: bytes) -> bool:
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return False
    names: list[bytes] = []
    packed = b""
    at = 8
    while at < len(data):  # each part: length, name, content, checksum
        end = at + 8 + int.from_bytes(data[at : at + 4])
        if zlib.crc32(data[at + 4 : end]).to_bytes(4) != data[end : end + 4]:
            return False
        names.append(data[at + 4 : at + 8])
        if names[-1] == b"IDAT":
            packed += data[at + 8 : end]
        at = end + 4
    unpacker = zlib.decompressobj()
    try:
        pixels = unpacker.decompress(packed, MAX_PIXEL_BYTES)
    except zlib.error:
        return False
    whole = bool(pixels) and unpacker.eof
    return whole and names[0] == b"IHDR" and names[-1] == b"IEND"


def _is_ico(data: bytes) -> bool:
    """A list of images: each entry ends with the size and place of its image."""
    if not data.startswith(b"\x00\x00\x01\x00"):
        return False
    start = 6 + 16 * int.from_bytes(data[4:6], "little")
    if not 6 < start < len(data):
        return False
    images = [struct.unpack("<II", data[at + 8 : at + 16]) for at in range(6, start, 16)]
    return all(
        start <= place <= len(data) - size and _is_icon_image(data[place : place + size])
        for size, place in images
    )


def _is_icon_image(data: bytes) -> bool:
    """A PNG, or a bitmap: a header of 40 bytes, then the rows. Its height counts a mask too."""
    if _is_png(data):
        return True
    if len(data) < 40:
        return False
    header, width, height, _, bits = struct.unpack("<IiiHH", data[:16])
    row = (width * bits + 31) // 32 * 4
    return header == 40 and min(width, height, bits) > 0 and len(data) >= 40 + row * (height // 2)


async def _download(url: str) -> bytes:
    """Only from the host named in the list, also after a redirect, on a public address."""
    host = httpx.URL(url).host
    # trust_env=False: a proxy would look the name up again.
    async with (
        asyncio.timeout(TIMEOUT_S),
        httpx.AsyncClient(trust_env=False, timeout=TIMEOUT_S) as client,
    ):
        for _ in range(MAX_REDIRECTS + 1):
            parsed, addresses = await check(url)
            if parsed.scheme != "https" or parsed.host != host:
                raise BadLogo(f"{parsed.scheme}://{parsed.host} is not https://{host}")
            # Ask the checked address itself, so a changed DNS answer cannot redirect us.
            request = client.build_request(
                "GET",
                parsed.copy_with(host=addresses[0]),
                headers={"Host": parsed.netloc.decode("ascii"), "Accept-Encoding": "identity"},
                extensions={"sni_hostname": parsed.raw_host.decode("ascii")},
            )
            response = await client.send(request, stream=True)
            try:
                if response.has_redirect_location:
                    url = str(parsed.join(response.headers["location"]))
                    continue
                if response.status_code != 200:
                    raise BadLogo(f"the site answered with error {response.status_code}")
                data = b""
                async for chunk in response.aiter_raw():
                    data += chunk
                    if len(data) > MAX_BYTES:
                        raise BadLogo(f"it is larger than {MAX_BYTES} bytes")
                return data
            finally:
                await response.aclose()
        raise BadLogo("the site redirects too many times")
