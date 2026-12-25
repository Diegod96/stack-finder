"""What the code says about how money is taken."""

import pytest

from stack_finder.shapes import Feature

from .conftest import Web
from .test_audit import package
from .test_github import need, read

SUBSCRIPTIONS, USAGE = "subscriptions", "usage_billing"
SELLER, PAYOUTS = "merchant_of_record", "marketplace_payouts"


@pytest.mark.parametrize(
    ("files", "feature", "level"),
    [
        ({"src/pay.ts": 'create({ mode: "subscription" })'}, SUBSCRIPTIONS, "must"),
        ({"src/pay.ts": '// mode: "subscription"'}, SUBSCRIPTIONS, "unknown"),
        ({"src/pay.ts": 'create({ mode: "payment" })'}, SUBSCRIPTIONS, "unknown"),
        ({"src/billing.ts": "await stripe.subscriptions.update(id)"}, SUBSCRIPTIONS, "must"),
        ({"src/billing.py": "stripe.Subscription.modify(id)"}, SUBSCRIPTIONS, "must"),
        ({"src/webhook.ts": 'case "customer.subscription.deleted":'}, SUBSCRIPTIONS, "must"),
        ({"src/webhook.ts": 'if (type.startsWith("subscription.")) {}'}, SUBSCRIPTIONS, "must"),
        # Subscriptions to news and events, not paid ones.
        ({"src/webhook.ts": "this.subscriptions.add(events$)"}, SUBSCRIPTIONS, "unknown"),
        ({"src/webhook.ts": 'on("subscription.created", send)'}, SUBSCRIPTIONS, "unknown"),
        ({"src/billing.ts": "pubsub.subscriptions.create(topic)"}, SUBSCRIPTIONS, "unknown"),
        ({"src/usage-billing.ts": "stripe.billing.meterEvents.create({})"}, USAGE, "must"),
        ({"src/billing.ts": 'recurring: { usage_type: "metered" }'}, USAGE, "must"),
        ({"src/billing.ts": 'recurring: { usage_type: "licensed" }'}, USAGE, "unknown"),
        ({"src/billing.ts": "analytics.events.ingest(rows)"}, USAGE, "unknown"),
        ({"src/pay.ts": "payment_intent_data: { transfer_data: {} }"}, PAYOUTS, "must"),
        ({"src/pay.ts": "stripe.transfers.create({ destination })"}, PAYOUTS, "must"),
        ({"src/pay.ts": "bank.transfers.create({ to })"}, PAYOUTS, "unknown"),
        ({"package.json": package("express")}, SELLER, "unknown"),
        ({"package.json": package("stripe")}, SELLER, "unknown"),
    ],
)
async def test_found_in_code(
    web: Web, files: dict[str, str], feature: Feature, level: str | None
) -> None:
    found = need(await read(web, files), feature)
    assert found and found.level == level
    assert bool(found.evidence) == (found.source == "code")


async def test_a_seller_in_use_is_a_question(web: Web) -> None:
    """Its line is shown, but moving to a service that leaves the tax to them stays possible."""
    found = need(await read(web, {"package.json": package("@polar-sh/sdk")}), SELLER)
    assert found and found.level == "unknown" and found.evidence
    assert found.question and "stay the seller" in found.question


@pytest.mark.parametrize(
    ("files", "uses"),
    [
        ({"package.json": package("@stripe/stripe-js", "@paypal/paypal-js")}, "paypal stripe"),
        ({"package.json": package("@polar-sh/better-auth")}, "polar"),
        ({"package.json": package("@paddle/paddle-js", "creem")}, "creem paddle"),
        ({"src/pay.js": 'load("https://cdn.paddle.com/paddle/v2/paddle.js")'}, "paddle"),
        # The same names for other things: a chart type, a game, a CSS effect.
        ({"package.json": package("polar", "paddle", "stripes", "react-stripe-menu")}, ""),
        ({"src/chart.ts": "const polar = toPolar(x, y); paddle.move(polar)"}, ""),
    ],
)
async def test_the_service_in_use(web: Web, files: dict[str, str], uses: str) -> None:
    project = await read(web, files)
    ours = {"stripe", "paddle", "polar", "creem", "paypal"}
    assert sorted(ours & {u.product_id for u in project.uses if u.product_id}) == uses.split()
