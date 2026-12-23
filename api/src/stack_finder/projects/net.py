"""Safe web requests for links a person typed. Nothing private can be reached."""

import asyncio
import ipaddress
import re
import socket
import zlib

import httpx

MAX_REDIRECTS = 5
TIMEOUT_S = 20

# Azure's internal service answers on this address, although it is in a public range.
AZURE_INTERNAL = ipaddress.ip_address("168.63.129.16")
# The only range where public IPv6 sites live, minus addresses that wrap an IPv4 one.
IPV6_PUBLIC = ipaddress.ip_network("2000::/3")
IPV6_WRAPS_IPV4 = ipaddress.ip_network("2002::/16")


class ProjectNotReadable(Exception):
    """The link is private, missing, blocked or not allowed. The message is safe to show."""


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            return _is_public(str(ip.ipv4_mapped))
        if ip not in IPV6_PUBLIC or ip in IPV6_WRAPS_IPV4:
            return False
    return ip.is_global and not ip.is_multicast and ip != AZURE_INTERNAL


async def _addresses(host: str) -> list[str]:
    """Every address a host points to, IPv4 first. Reads odd spellings such as 0x7f.1."""
    try:
        return [str(ipaddress.ip_address(host))]
    except ValueError:
        pass
    try:
        return [socket.inet_ntoa(socket.inet_aton(host.removesuffix(".")))]
    except OSError:
        pass
    try:
        found = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as error:
        raise ProjectNotReadable("That address could not be found.") from error
    found.sort(key=lambda entry: entry[0] != socket.AF_INET)
    return list(dict.fromkeys(str(entry[4][0]) for entry in found))


async def check(url: str) -> tuple[httpx.URL, list[str]]:
    """The parsed link and its public addresses. Connect to these, never to the name."""
    url = url.strip()
    # Programs disagree on where the host ends when a link holds these.
    if re.search(r"[\s\\\x00-\x1f\x7f]", url):
        raise ProjectNotReadable("That link is not valid.")
    try:
        parsed = httpx.URL(url)
        host = parsed.host  # Decodes international names, which can fail.
    except (httpx.InvalidURL, UnicodeError) as error:
        raise ProjectNotReadable("That link is not valid.") from error
    if parsed.scheme not in ("http", "https") or not host:
        raise ProjectNotReadable("Only http and https links can be read.")
    if parsed.userinfo:
        raise ProjectNotReadable("Links with a login in them are not allowed.")
    addresses = await _addresses(parsed.raw_host.decode("ascii"))
    if not addresses or not all(_is_public(address) for address in addresses):
        raise ProjectNotReadable("That link points to a private address, so it was not opened.")
    return parsed, addresses


async def read_limited(response: httpx.Response, max_bytes: int) -> bytes:
    """The body, or its first `max_bytes` + 1 bytes when it is longer.

    Unpacks it here, because a small compressed body can unpack to a huge one.
    """
    body = bytearray()
    async for chunk in response.aiter_raw():
        body += chunk
        if len(body) > max_bytes:
            break
    packing = response.headers.get("content-encoding", "identity").lower()
    if packing in ("gzip", "deflate"):
        try:
            unpacker = zlib.decompressobj(zlib.MAX_WBITS | 32)
            unpacked = unpacker.decompress(body, max_bytes + 1)
        except zlib.error as error:
            raise httpx.DecodingError(str(error)) from error
        if not unpacker.eof and len(unpacked) <= max_bytes:
            raise httpx.DecodingError("the end is missing")
        return unpacked
    if packing != "identity":
        raise httpx.DecodingError(f"cannot unpack {packing}")
    return bytes(body[: max_bytes + 1])


async def get_public_page(url: str, max_bytes: int) -> tuple[httpx.URL, str]:
    """Final link and HTML of one page. Every redirect is checked like the first link."""
    try:
        # trust_env=False: a proxy would look the name up again.
        async with (
            asyncio.timeout(TIMEOUT_S),
            httpx.AsyncClient(trust_env=False, timeout=TIMEOUT_S) as client,
        ):
            for _ in range(MAX_REDIRECTS + 1):
                parsed, addresses = await check(url)
                response = await _connect(client, parsed, addresses)
                try:
                    if response.has_redirect_location:
                        url = str(parsed.join(response.headers["location"]))
                        continue
                    if response.status_code != 200:
                        raise ProjectNotReadable(
                            f"The site answered with error {response.status_code}."
                        )
                    if "html" not in response.headers.get("content-type", "html"):
                        raise ProjectNotReadable("That link is not a web page.")
                    body = await read_limited(response, max_bytes)
                    return parsed, body[:max_bytes].decode(
                        response.charset_encoding or "utf-8", "replace"
                    )
                finally:
                    await response.aclose()
            raise ProjectNotReadable("The site redirects too many times.")
    except TimeoutError as error:
        raise ProjectNotReadable("The site took too long to answer.") from error
    except (httpx.HTTPError, httpx.InvalidURL, LookupError) as error:
        raise ProjectNotReadable("The site could not be read.") from error


async def _connect(
    client: httpx.AsyncClient, url: httpx.URL, addresses: list[str]
) -> httpx.Response:
    """Ask the checked address itself, so a changed DNS answer cannot redirect us."""
    failure: Exception | None = None
    for address in addresses:
        request = client.build_request(
            "GET",
            url.copy_with(host=address),
            headers={
                "Host": url.netloc.decode("ascii"),
                "Accept": "text/html",
                "Accept-Encoding": "gzip",
            },
            extensions={"sni_hostname": url.raw_host.decode("ascii").removesuffix(".")},
        )
        try:
            return await client.send(request, stream=True)
        except (httpx.ConnectError, httpx.ConnectTimeout) as error:
            failure = error
    raise ProjectNotReadable("The site could not be reached.") from failure
