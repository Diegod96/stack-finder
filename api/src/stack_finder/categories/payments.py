"""Payment services: taking money, and who the seller is."""

import re

from .base import About, Clue, Generic, Packages, Sign, Wanted

# Words that make "Polar" or "Paddle" in a title the payment service.
_MONEY = re.compile(r"\b(?:payments?|billing|checkout|merchant of record|subscriptions?)\b", re.I)

_PADDLE = re.compile(r"\bcdn\.paddle\.com\b|\bapi\.paddle\.com\b|\bPADDLE_API_KEY\b")
_POLAR = re.compile(r"\bapi\.polar\.sh\b|\bPOLAR_ACCESS_TOKEN\b")
_CREEM = re.compile(r"\bapi\.creem\.io\b|\bCREEM_API_KEY\b")
_LEMON = re.compile(r"\bapi\.lemonsqueezy\.com\b|\bLEMON_?SQUEEZY_API_KEY\b")
_SELLERS = re.compile("|".join(x.pattern for x in (_PADDLE, _POLAR, _CREEM, _LEMON)))

ABOUT = About(
    noun="payment service",
    read_first=re.compile(
        r"pay(?!load)|billing|checkout|subscri|invoice|webhook|pricing|purchase|premium|stripe"
        r"|polar|paddle|creem|(?<![a-z])orders?(?![a-z])",
        re.I,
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
            said=r"(?:paid|monthly|yearly|annual) subscriptions?|recurring (?:payments?|billing)"
            r"|subscription (?:payments?|billing|plans?|fees?)|(?:sells?|selling) subscriptions",
            # People also subscribe to news, calendars and events.
            hinted=r"subscriptions?",
            signs=(
                Sign(
                    re.compile(r"""\bmode["']?\s*[:=]\s*["']subscription["']"""),
                    "The checkout starts a subscription.",
                ),
                Sign(
                    re.compile(
                        r"\b(?:stripe|polar|paddle|creem)(?:\w*\.|::)subscriptions?\.\w+\(", re.I
                    ),
                    "The code works with paid subscriptions.",
                ),
                # The names of messages from payment services. Paddle, Polar and Creem share most.
                Sign(
                    re.compile(
                        r"""["']customer\.subscription\.\w+["']"""
                        r"""|["']subscription\.(?:active|activated|canceled|past_due|revoked"""
                        r"""|trialing|uncanceled)["']"""
                        r"""|\btype\.startsWith\(["'](?:customer\.)?subscription\.["']\)"""
                    ),
                    "The code waits to hear when a paid subscription changes.",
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
            packages=(Packages("@polar-sh/ingestion", "{} counts what each customer uses."),),
            signs=(
                Sign(
                    re.compile(
                        r"\bmeterEvents\.create\(|\bcreateUsageRecord\(|\bcreate_usage_record\("
                        r"|\bbilling\.MeterEvent\.create\("
                        r"""|\busage_type["']?\s*[:=]\s*["']metered["']"""
                        r"|\b(?:polar|creem)\w*\.events\.ingest\w*\(",
                        re.I,
                    ),
                    "The code reports what each customer used, to charge for it.",
                ),
                Sign(
                    # Also done for a trial, a renewal or buying with one click, so it only raises
                    # the question. A comment that says more is a plan, not what the code does.
                    re.compile(
                        r"""\bsetup_?intents?\.create\(|\boff_session["']?\s*[:=]\s*true\b""", re.I
                    ),
                    "The code saves a card or charges a saved one. That can be for use, but also "
                    "for a trial, a renewal or a quick purchase.",
                    level="unknown",
                    question="Does what a person pays depend on how much they use?",
                ),
            ),
        ),
        "merchant_of_record": Wanted(
            label="Pays sales tax for you (merchant of record)",
            offers="merchant of record",
            default=Clue(
                "unknown",
                "guess",
                "No service that pays sales tax for you was seen.",
                question="Should the service be the seller, and pay sales tax for you?",
            ),
            said=r"merchant of record",
            hinted=r"sales tax(?:es)?|vat|gst|tax compliance",
            packages=(
                Packages(
                    "@polar-sh/sdk @polar-sh/checkout @polar-sh/nextjs @polar-sh/better-auth "
                    "polar-sdk polar-sh/sdk @paddle/paddle-js @paddle/paddle-node-sdk "
                    "paddle-python-sdk paddlehq/paddle-php-sdk laravel/cashier-paddle "
                    "@lemonsqueezy/lemonsqueezy.js @waffo/pancake-ts creem @creem_io/nextjs "
                    "@creem_io/better-auth",
                    "The project has code for {}, from a service that is the seller and pays the "
                    "sales tax.",
                    level="unknown",
                    question="Should the service be the seller, and pay sales tax for you?",
                ),
            ),
            signs=(
                Sign(
                    _SELLERS,
                    "The project has code for a service that is the seller and pays the sales tax.",
                    level="unknown",
                    question="Should the service be the seller, and pay sales tax for you?",
                ),
            ),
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
            signs=(
                Sign(
                    re.compile(
                        r"\baccountLinks\.create\(|\bAccountLink\.create\("
                        r"|\bstripe\w*(?:\.|::)transfers?\.create\("
                        r"|\bapplication_fee_(?:amount|percent)\b|\btransfer_data\b"
                        r"|\bplatform_fees\b",
                        re.I,
                    ),
                    "The code sends money on to other people's accounts.",
                ),
            ),
        ),
    },
    used_packages={
        name: product_id
        for product_id, names in {
            "stripe": "stripe @stripe/stripe-js @stripe/react-stripe-js "
            "@stripe/stripe-react-native @better-auth/stripe dj-stripe async-stripe "
            "stripe/stripe-php laravel/cashier github.com/stripe/stripe-go Stripe.net stripe-java",
            "paddle": "@paddle/paddle-js @paddle/paddle-node-sdk paddle-python-sdk "
            "paddlehq/paddle-php-sdk laravel/cashier-paddle github.com/PaddleHQ/paddle-go-sdk",
            "polar": "@polar-sh/sdk @polar-sh/checkout @polar-sh/nextjs @polar-sh/better-auth "
            "@polar-sh/ingestion polar-sdk polar-sh/sdk github.com/polarsource/polar-go",
            "creem": "creem @creem_io/nextjs @creem_io/better-auth",
            "paypal": "@paypal/react-paypal-js @paypal/paypal-js @paypal/paypal-server-sdk "
            "@paypal/checkout-server-sdk paypal-server-sdk paypalrestsdk "
            "paypal/paypal-server-sdk",
        }.items()
        for name in names.split()
    },
    used_code={
        "stripe": re.compile(r"\b(?:js|api)\.stripe\.com\b|\bSTRIPE_(?:SECRET|API)_KEY\b"),
        "paddle": _PADDLE,
        "polar": _POLAR,
        "creem": _CREEM,
        "paypal": re.compile(
            r"\bpaypal\.com/sdk/js\b|\bapi-m\.paypal\.com\b|\bPAYPAL_CLIENT_(?:ID|SECRET)\b"
        ),
    },
    generic={
        # Both are companies with many other products and much news, also on their own sites.
        "stripe": Generic("Stripe payments", ("docs.stripe.com",), _MONEY),
        "paypal": Generic("PayPal payments", ("developer.paypal.com",), _MONEY),
        "paddle": Generic("Paddle payments", ("paddle.com",), _MONEY),
        # polar.sh itself also hosts blogs about anything, written by the people who sell there.
        "polar": Generic(
            "Polar.sh",
            ("blog.polar.sh",),
            re.compile(rf"{_MONEY.pattern}|\bpolar\.sh\b|\b(?:funding|moneti[sz]ation)\b", re.I),
        ),
        "creem": Generic("Creem payments", ("creem.io",), _MONEY),
    },
)
