"""Made-up people who prove who they are the way real ones do, and a stand-in for Clerk.

The app is not changed for any of it: it checks signed tokens, against a key made for this process
only. Just the network between it and Clerk is replaced, which only code in this process can do.
"""

import asyncio
import time
from collections import Counter
from collections.abc import Mapping
from typing import Any
from uuid import UUID

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from httpx import ASGITransport, AsyncClient

from stack_finder.app import app
from stack_finder.auth import Principal

ISSUER = "https://clerk.test.invalid"
ORIGIN = "http://localhost:43210"
INTERNAL_TOKEN = "internal-canary-5f1c"
CLERK_SECRET = "sk_test_canary-77ab"

# A and B are members, C no longer is, and nobody has heard of the stranger. All are signed in.
A, B, C, STRANGER = (
    Principal(ISSUER, f"user_{name}", f"sess_{name}") for name in ("a", "b", "c", "stranger")
)
A_ID, B_ID, C_ID = (UUID(int=n) for n in (0xA, 0xB, 0xC))

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def public_pem(key: rsa.RSAPrivateKey = KEY) -> str:
    return key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo).decode()


def settings(origin: str = ORIGIN) -> dict[str, str]:
    """What the app is given when it starts."""
    return {
        "API_INTERNAL_TOKEN": INTERNAL_TOKEN,
        "CLERK_SECRET_KEY": CLERK_SECRET,
        "CLERK_JWT_KEY": public_pem(),
        "CLERK_ISSUER": ISSUER,
        "CLERK_AUDIENCE": "stack-finder",
        "APP_ORIGIN": origin,
        "STACK_FINDER_BUILD_ID": "build-1",
    }


def token(
    who: Principal = A,
    *,
    key: Any = KEY,
    alg: str = "RS256",
    header: Mapping[str, Any] | None = None,
    **claims: Any,
) -> str:
    """The session token of the contract. A claim or `cat` that is None is left out."""
    now = int(time.time())
    all_claims = {
        "iss": who.issuer,
        "sub": who.subject,
        "sid": who.session,
        "azp": ORIGIN,
        "aud": "stack-finder",
        "iat": now,
        "nbf": now,
        "exp": now + 60,
        "v": 2,
    } | claims
    sent = {name: value for name, value in all_claims.items() if value is not None}
    top = {"kid": "test", "cat": "cl_B7d4PD111AAA"} | dict(header or {})
    return jwt.encode(sent, key, alg, headers={k: v for k, v in top.items() if k == "typ" or v})


def headers(who: Principal | None = A) -> dict[str, str]:
    """What our Worker sends. Without a person it is one of its own calls."""
    ours = {"authorization": f"Bearer {INTERNAL_TOKEN}"}
    return ours | ({"x-stack-user-token": token(who), "origin": ORIGIN} if who else {})


async def _private(response: httpx.Response) -> None:
    assert response.headers.get_list("cache-control") == ["no-store"]
    assert response.headers["content-type"] == "application/json"


def acting_as(who: Principal | None = A) -> AsyncClient:
    """Every answer, whatever it is, must be JSON that nothing in between keeps."""
    return AsyncClient(
        transport=ASGITransport(app),
        base_url="http://test",
        headers=headers(who),
        event_hooks={"response": [_private]},
    )


class Clerk:
    """Knows the sessions of the people above. Everyone else's do not exist."""

    def __init__(self) -> None:
        self.status = {who.session: "active" for who in (A, B, C, STRANGER)}
        self.status |= {"sess_a_2": "active", "sess_b_2": "active"}  # A and B, signed in twice
        self.asked: Counter[str] = Counter()
        self.broken: httpx.Response | Exception | None = None
        self.answering = asyncio.Event()  # cleared to make it slow
        self.answering.set()
        self.transport = httpx.MockTransport(self._answer)

    async def _answer(self, request: httpx.Request) -> httpx.Response:
        assert request.method == "GET" and request.url.host == "api.clerk.com"
        assert request.headers["authorization"] == f"Bearer {CLERK_SECRET}"
        session = request.url.path.removeprefix("/v1/sessions/")
        self.asked[session] += 1
        await self.answering.wait()
        if isinstance(self.broken, Exception):
            raise self.broken
        if self.broken:
            return self.broken
        if session not in self.status:
            return httpx.Response(404, json={"errors": []})
        user = session.replace("sess_", "user_").removesuffix("_2")
        found = {"object": "session", "id": session, "user_id": user}
        return httpx.Response(200, json=found | {"status": self.status[session]})
