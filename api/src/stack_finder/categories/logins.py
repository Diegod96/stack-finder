"""Login services: who signs in, and how."""

import re

from .base import About, Clue, Generic, Packages, Sign, Wanted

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
            signs=(
                Sign(
                    # Auth.js, Better Auth, Supabase, Firebase and Clerk, in that order.
                    re.compile(
                        r"""["'](?:next-auth|@auth/\w+)/providers/"""
                        r"""(?!credentials|email|nodemailer|resend|passkey|webauthn)\w"""
                        r"""|^\s*socialProviders\s*:\s*\{|\.auth\.signInWithOAuth\("""
                        r"""|\bnew (?:firebase\.auth\.)?(?:Google|Github|Facebook|Twitter)"""
                        r"""AuthProvider\("""
                        r"""|\bstrategy\s*:\s*["']oauth_\w"""
                    ),
                    "The code signs people in with another account.",
                ),
                Sign(
                    # The names that Clerk gives to a person's other accounts.
                    re.compile(
                        r"""\bprovider["'\])]*\s*[!=]={1,2}\s*["']oauth_"""
                        r"""(?:google|github|x|twitter|facebook|apple|microsoft|discord|gitlab"""
                        r"""|linkedin(?:_oidc)?|slack|twitch|tiktok|notion)["']"""
                    ),
                    "The code reads the other account that a person signed in with.",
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
                    re.compile(
                        r"\bnavigator\.credentials\.(?:create|get)\(\s*\{\s*publicKey\b"
                        r"|\.(?:createPasskey|authenticateWithPasskey|signInWithPasskey)\("
                    ),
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
            signs=(
                Sign(
                    # Supabase, Clerk and Firebase, in that order.
                    re.compile(
                        r"\.auth\.mfa\.(?:enroll|challenge|verify)\w*\(|\.createTOTP\("
                        r"|\b(?:Totp|Phone)MultiFactorGenerator\b"
                    ),
                    "The code asks people for a second step when they sign in.",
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
            signs=(
                Sign(
                    # Clerk's parts for teams, then Better Auth's.
                    re.compile(
                        r"""\b(?:useOrganization(?:List)?|(?:Create)?Organization"""
                        r"""(?:Switcher|List|Profile)?)\b[^"']*["']@clerk/"""
                        r"""|\bauth(?:Client|\.api)?\.(?:organization\.\w|createOrganization\()"""
                    ),
                    "People sign in as part of a team.",
                ),
                Sign(
                    re.compile(r"\buseOrganization(?:List)?\("),
                    "The code asks which team a person is in.",
                    level="unknown",
                    question="Does the login service keep the teams, their members and roles?",
                ),
            ),
        ),
        "enterprise_sso": Wanted(
            label="Companies sign in with their own system (SAML)",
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
            signs=(
                Sign(
                    # Supabase, Firebase and Clerk, in that order.
                    re.compile(
                        r"""\.auth\.signInWithSSO\(|\bnew SAMLAuthProvider\("""
                        r"""|\bstrategy\s*:\s*["']enterprise_sso["']"""
                    ),
                    "Companies sign in with their own system.",
                ),
            ),
        ),
    },
    used_packages={
        **dict.fromkeys(
            "@clerk/nextjs @clerk/clerk-react @clerk/react @clerk/express @clerk/backend "
            "@clerk/clerk-sdk-node @clerk/clerk-js @clerk/clerk-expo @clerk/expo @clerk/astro "
            "@clerk/remix @clerk/react-router @clerk/tanstack-react-start @clerk/fastify "
            "@clerk/vue @clerk/nuxt clerk-backend-api clerk-sdk-ruby "
            "github.com/clerk/clerk-sdk-go".split(),
            "clerk",
        ),
        **dict.fromkeys(
            "@auth0/nextjs-auth0 @auth0/auth0-react @auth0/auth0-spa-js @auth0/auth0-angular "
            "@auth0/auth0-vue auth0 auth0-js auth0-python react-native-auth0 "
            "passport-auth0 omniauth-auth0 github.com/auth0/go-auth0".split(),
            "auth0",
        ),
        **dict.fromkeys(
            "@supabase/auth-helpers-nextjs @supabase/auth-helpers-react @supabase/auth-ui-react "
            "@supabase/auth-js @supabase/gotrue-js".split(),
            "supabase-auth",
        ),
        **dict.fromkeys(
            "@react-native-firebase/auth firebaseui".split(),
            "google-identity-platform",
        ),
        **dict.fromkeys(
            "@workos-inc/authkit-nextjs @workos-inc/authkit-react @workos-inc/authkit-js "
            "@workos-inc/authkit-remix @workos-inc/authkit-react-router".split(),
            "workos-authkit",
        ),
    },
    used_code={
        # These packages also do other jobs, so only the code says whether they sign people in.
        "supabase-auth": re.compile(
            r"\bsupabase\w*(?:\(\))?\.auth\.(?:signIn|signUp|sign_in|sign_up|getUser|getSession"
            r"|getClaims|get_user|onAuthStateChange|exchangeCodeForSession)",
            re.I,
        ),
        "google-identity-platform": re.compile(
            r"""["']firebase(?:-admin)?/auth["']|^\s*from firebase_admin import .*\bauth\b"""
        ),
        "workos-authkit": re.compile(r"\buserManagement\.(?:authenticateWith|getAuthorizationUrl)"),
    },
    generic={
        "clerk": Generic(
            "Clerk auth",
            ("clerk.com", "clerk.dev"),
            re.compile(
                r"\b(?:auth(?:entication|0)?|log-?ins?|sign-?in|sso|user management)\b", re.I
            ),
        ),
    },
)
