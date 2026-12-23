"""Detect referral and affiliate links or disclosures in community stories."""

import re
from urllib.parse import parse_qs, urlparse

_REFERRAL_PARAMS = frozenset(
    {
        "ref",
        "ref_code",
        "refcode",
        "referral",
        "referral_code",
        "via",
        "aff",
        "aff_id",
        "affiliate",
        "affiliate_id",
        "partner",
        "partner_id",
        "promo",
        "coupon",
        "invite",
    }
)
_REFERRAL_PATH = re.compile(r"/(?:ref|refer|referral|affiliate|partner|invite)/[^/]+", re.I)
_REFERRAL_SHORTENERS = frozenset(
    {"amzn.to", "geni.us", "shrsl.com", "pntra.com", "go.skimresources.com"}
)
_REFERRAL_DISCLOSURE = re.compile(
    r"\b(?:affiliate link|referral link|referral code|sponsored by|paid promotion|"
    r"partner link|use my link|sign up using my link|get \$?\d+\s+(?:in\s+)?credit)\b",
    re.I,
)


def has_referral_link(url: str, text: str = "") -> bool:
    """True when `url` or `text` carries a referral/affiliate link or disclosure."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if host in _REFERRAL_SHORTENERS:
        return True
    params = {k.lower() for k in parse_qs(parsed.query, keep_blank_values=True)}
    if params & _REFERRAL_PARAMS:
        return True
    if _REFERRAL_PATH.search(parsed.path):
        return True
    if text:
        if _REFERRAL_DISCLOSURE.search(text):
            return True
        for match in re.findall(r"https?://[^\s<>\"')]+", text):
            if match != url and has_referral_link(match):
                return True
    return False
