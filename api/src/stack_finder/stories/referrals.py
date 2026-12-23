"""Detect referral and affiliate links or disclosures in community stories."""

import re
from urllib.parse import parse_qs, urlparse

# Compared in lower case without "_" and "-", so `referralCode` and `referral_code` both match.
_REFERRAL_PARAMS = frozenset(
    {
        "ref",
        "refcode",
        "refid",
        "referral",
        "referralcode",
        "referralid",
        "via",
        "aff",
        "affid",
        "affcode",
        "affiliate",
        "affiliateid",
        "partner",
        "partnerid",
        "promo",
        "promocode",
        "coupon",
        "couponcode",
        "invite",
        "invitecode",
    }
)
_REFERRAL_PATH = re.compile(r"/(?:ref|refer|referral|affiliate|partner|invite)/[^/]+", re.I)
# In documentation /ref/ means "reference", as in docs.djangoproject.com/en/5.0/ref/settings/.
_DOCS = re.compile(r"^(?:docs?|developers?|api)\.|/(?:docs?|manual|api|reference)/", re.I)
_REFERRAL_SHORTENERS = (
    "amzn.to",
    "awin1.com",
    "geni.us",
    "go.skimresources.com",
    "linksynergy.com",
    "pntra.com",
    "prf.hn",
    "pxf.io",
    "shareasale.com",
    "shrsl.com",
    "sjv.io",
)
# `ref` is a branch, and /invite/ a repo name or a chat room.
_NEVER_REFERRAL = ("github.com", "gitlab.com", "discord.com")
_AMAZON = re.compile(r"(?:^|\.)amazon\.[a-z.]+$")
_REFERRAL_DISCLOSURE = re.compile(
    r"\b(?P<negated>(?:no|not|non|never|without|zero|isn['\u2019]t|aren['\u2019]t)[ \t-]+"
    r"(?:(?:an?|any|my|our)[ \t]+)?)?"
    r"(?:(?:affiliate|referral|partner)\s+(?:links?|codes?|urls?)|"
    r"sponsored by|paid promotion|(?:use|using|through|via) my link|"
    r"get\s+(?:up to\s+)?(?:an?\s+)?[$\u20ac\u00a3]\s?\d[\d,.]*\s+(?:\w+\s+){0,2}credits?)\b",
    re.I,
)


def has_referral_link(url: str, text: str = "") -> bool:
    """True when `url` or `text` carries a referral/affiliate link or disclosure."""
    return (
        _is_referral(url)
        or any(not m["negated"] for m in _REFERRAL_DISCLOSURE.finditer(text))
        or any(_is_referral(link) for link in re.findall(r"https?://[^\s<>\"')]+", text, re.I))
    )


def _is_referral(url: str) -> bool:
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        params = {
            re.sub("[_-]", "", key.lower())
            for key in parse_qs(parsed.query, keep_blank_values=True)
        }
    except ValueError:  # not a real link, such as "https://[example"
        return False
    if _on(host, _REFERRAL_SHORTENERS):
        return True
    if _on(host, _NEVER_REFERRAL):
        return False
    if params & _REFERRAL_PARAMS or ("tag" in params and _AMAZON.search(host)):
        return True
    return bool(_REFERRAL_PATH.search(parsed.path)) and not _DOCS.search(host + parsed.path)


def _on(host: str, sites: tuple[str, ...]) -> bool:
    return any(host == site or host.endswith(f".{site}") for site in sites)
