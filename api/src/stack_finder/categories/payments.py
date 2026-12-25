"""Payment services: taking money, and who the seller is."""

import re

from .base import About, Clue, Sign, Wanted

ABOUT = About(
    noun="payment service",
    read_first=re.compile(
        r"pay|billing|checkout|subscri|invoice|webhook|pricing|order|purchase", re.I
    ),
    wanted={
        "subscriptions": Wanted(
            label="Subscriptions",
            offers="subscriptions",
            default=Clue(
                "unknown",
                "guess",
                "No plan that renews by itself was seen.",
                question="Do people pay again each month or year?",
            ),
            said=r"(?:paid |monthly |yearly )?subscriptions?|recurring (?:payments?|billing)",
            signs=(
                Sign(
                    re.compile(r"""\bmode["']?\s*[:=]\s*["']subscription["']"""),
                    "The checkout starts a subscription.",
                ),
            ),
        ),
        "usage_billing": Wanted(
            label="Charges for what was used",
            offers="usage-based billing",
            default=Clue(
                "unknown",
                "guess",
                "No charge for use was seen.",
                question="Does what a person pays depend on how much they use?",
            ),
            said=r"usage[- ]based (?:billing|pricing)|metered billing|pay[- ]as[- ]you[- ]go",
        ),
        "merchant_of_record": Wanted(
            label="Handles sales tax as the seller (merchant of record)",
            offers="merchant of record",
            default=Clue(
                "unknown",
                "guess",
                "The code cannot show who takes care of sales tax.",
                question="Should the service be the seller, and pay sales tax for you?",
            ),
            said=r"merchant of record",
            hinted=r"sales tax|vat",
        ),
        "marketplace_payouts": Wanted(
            label="Pays out to other sellers",
            offers="payouts to sellers",
            default=Clue(
                "unknown",
                "guess",
                "No payments to other sellers were seen.",
                question="Does part of each payment go to someone else, as on a marketplace?",
            ),
            said=r"(?:marketplace|seller) payouts?|split payments?",
            hinted=r"marketplace",
        ),
    },
)
