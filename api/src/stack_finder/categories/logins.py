"""Login services: who signs in, and how."""

import re

from .base import About, Clue, Packages, Sign, Wanted

ABOUT = About(
    noun="login service",
    read_first=re.compile(r"auth|login|sign-?in|session|sso|saml|passkey|mfa|2fa|middleware", re.I),
    wanted={
        "social_login": Wanted(
            label="Sign in with Google, GitHub or another account",
            offers="social login",
            default=Clue(
                "unknown",
                "guess",
                "No button to sign in with another account was seen.",
                question="Should people be able to sign in with Google, GitHub or another account?",
            ),
            said=r"social (?:log|sign)[- ]?ins?"
            r"|(?:log|sign)(?:ging|ing)?[- ]?in with (?:google|github|apple|facebook|microsoft)",
            packages=(
                Packages(
                    "passport-google-oauth20 passport-github2 omniauth-google-oauth2 "
                    "omniauth-github",
                    "People sign in with another account through the {} package.",
                ),
            ),
        ),
        "passkeys": Wanted(
            label="Passkeys",
            offers="passkeys",
            default=Clue(
                "unknown",
                "guess",
                "No use of passkeys was seen.",
                question="Must people be able to sign in with a passkey instead of a password?",
            ),
            said=r"passkeys?|webauthn",
            packages=(
                Packages(
                    "@simplewebauthn/server @simplewebauthn/browser webauthn py_webauthn "
                    "github.com/go-webauthn/webauthn",
                    "People sign in with passkeys through the {} package.",
                ),
            ),
            signs=(
                Sign(
                    re.compile(r"\bnavigator\.credentials\.(?:create|get)\(\s*\{\s*publicKey\b"),
                    "The page asks the browser for a passkey.",
                ),
            ),
        ),
        "mfa": Wanted(
            label="A second step when signing in",
            offers="multi-factor authentication",
            default=Clue(
                "unknown",
                "guess",
                "No second step was seen.",
                question="Must people be able to add a code from an app or a message?",
            ),
            said=r"mfa|2fa|(?:multi|two)[- ]factor(?: auth(?:entication)?)?",
            packages=(
                Packages(
                    "otplib speakeasy pyotp rotp github.com/pquerna/otp",
                    "The {} package checks codes from an app when people sign in.",
                ),
            ),
        ),
        "organizations": Wanted(
            label="Teams with their own members and roles",
            offers="organizations",
            default=Clue(
                "unknown",
                "guess",
                "No teams were seen.",
                question="Do people sign in as part of a team, with roles inside it?",
            ),
            said=r"multi[- ]?tenan(?:t|cy)|organi[sz]ations? with (?:members|roles)",
            hinted=r"organi[sz]ations?|teams?",
        ),
        "enterprise_sso": Wanted(
            label="Companies sign in with their own system (SAML or OIDC)",
            offers="SAML SSO",
            default=Clue(
                "unknown",
                "guess",
                "No company sign-in was seen.",
                question="Will a company ask to sign in with its own system, such as Okta?",
            ),
            said=r"saml|(?:enterprise|company) (?:sso|single sign[- ]on)",
            hinted=r"sso|single sign[- ]on",
            packages=(
                Packages(
                    "passport-saml @node-saml/passport-saml @node-saml/node-saml python3-saml "
                    "ruby-saml github.com/crewjam/saml",
                    "Companies sign in with their own system through the {} package.",
                ),
            ),
        ),
    },
)
