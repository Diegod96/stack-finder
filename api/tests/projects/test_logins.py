"""What the code says about how people sign in."""

import pytest

from stack_finder.shapes import Feature

from .conftest import Web
from .test_audit import package
from .test_github import need, read

TEAM_CODE = """import { OrganizationList } from '@clerk/nextjs';"""


@pytest.mark.parametrize(
    ("files", "feature", "level"),
    [
        ({"package.json": package("@simplewebauthn/server")}, "passkeys", "must"),
        ({"package.json": package("@node-saml/node-saml")}, "enterprise_sso", "must"),
        ({"requirements.txt": "pyotp==2.9"}, "mfa", "must"),
        ({"package.json": package("express")}, "passkeys", "unknown"),
        ({"src/teams.tsx": TEAM_CODE}, "organizations", "must"),
        ({"src/nav.ts": "const a = await authClient.organization.list()"}, "organizations", "must"),
        # Only the import says whose teams these are.
        ({"src/nav.ts": "const { organization } = useOrganization();"}, "organizations", "unknown"),
        ({"src/a.tsx": "import { OrganizationList } from './github';"}, "organizations", None),
        ({"src/a.tsx": "import { UserButton } from '@clerk/nextjs';"}, "organizations", None),
        ({"src/a.tsx": f"// {TEAM_CODE}"}, "organizations", None),
        ({"auth.ts": 'import GitHub from "next-auth/providers/github"'}, "social_login", "must"),
        ({"auth.ts": 'import A from "next-auth/providers/credentials"'}, "social_login", None),
        ({"a.ts": "await supabase.auth.signInWithOAuth({ provider })"}, "social_login", "must"),
        ({"a.ts": "const p = new GoogleAuthProvider()"}, "social_login", "must"),
        ({"a.ts": 'if (account.provider !== "oauth_github") continue;'}, "social_login", "must"),
        ({"a.ts": 'table.string("oauth_x").nullable()'}, "social_login", None),
        ({"a.vue": "<script>\nsupabase.auth.signInWithOAuth({})\n"}, "social_login", "must"),
        ({"a.vue": "<script>\n// supabase.auth.signInWithOAuth({})\n"}, "social_login", None),
        (
            {"a.tsx": "<Button onClick={() => void 0}>Continue with Github</Button>"},
            "social_login",
            None,
        ),
        ({"a.ts": "await user.createPasskey()"}, "passkeys", "must"),
        ({"a.ts": "await supabase.auth.mfa.enroll({ factorType: 'totp' })"}, "mfa", "must"),
        ({"a.ts": "await supabase.auth.signInWithPassword({ email })"}, "mfa", None),
        ({"a.ts": "await supabase.auth.signInWithSSO({ domain })"}, "enterprise_sso", "must"),
    ],
)
async def test_found_in_code(
    web: Web, files: dict[str, str], feature: Feature, level: str | None
) -> None:
    found = need(await read(web, files), feature)
    assert found and found.level == (level or "unknown")
    assert bool(found.evidence) == (found.source == "code")
    if level is None:
        assert found.source == "guess"


@pytest.mark.parametrize(
    ("files", "uses"),
    [
        ({"package.json": package("@clerk/nextjs")}, ["clerk"]),
        ({"package.json": package("@auth0/nextjs-auth0")}, ["auth0"]),
        ({"package.json": package("@workos-inc/authkit-nextjs")}, ["workos-authkit"]),
        ({"a.ts": "await supabase.auth.signInWithPassword({ email })"}, ["supabase-auth"]),
        ({"a.ts": 'import { getAuth } from "firebase/auth"'}, ["google-identity-platform"]),
        # The same packages, for a database.
        ({"a.ts": "await supabase.from('notes').select()"}, []),
        ({"a.ts": 'import { getFirestore } from "firebase/firestore"'}, []),
        ({"package.json": package("clerk", "express")}, []),
    ],
)
async def test_tool_already_used(web: Web, files: dict[str, str], uses: list[str]) -> None:
    assert [tool.product_id for tool in (await read(web, files)).uses] == uses
