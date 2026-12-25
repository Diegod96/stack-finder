"""What the code says about the email it sends."""

import pytest

from stack_finder.projects import github as reader
from stack_finder.shapes import Feature

from .conftest import Web
from .test_audit import package
from .test_github import need, read


@pytest.mark.parametrize(
    ("files", "feature", "level"),
    [
        ({"package.json": package("nodemailer")}, "smtp", "must"),
        ({"app/mail.py": "import smtplib"}, "smtp", "must"),
        ({"mail/send.go": 'import (\n\t"net/smtp"\n)'}, "smtp", "must"),
        ({"config/mail.rb": "config.action_mailer.delivery_method = :smtp"}, "smtp", "must"),
        ({"package.json": package("express")}, "smtp", "unknown"),
        ({"app/mail.py": "# import smtplib"}, "smtp", "unknown"),
        ({"config/mail.rb": "config.action_mailer.delivery_method = :test"}, "smtp", "unknown"),
        # A bounce, as each vendor names it, and other things that bounce.
        ({"api/mail.ts": 'if (event.type === "email.bounced") {'}, "email_webhooks", "must"),
        ({"api/ses.ts": 'if (m.notificationType === "Bounce") {'}, "email_webhooks", "must"),
        ({"api/mail.py": 'if body["RecordType"] == "Bounce":'}, "email_webhooks", "must"),
        ({"api/mail.py": 'if event == "permanent_fail":'}, "email_webhooks", "must"),
        ({"api/mail.ts": 'if (event.type === "email.sent") {'}, "email_webhooks", "unknown"),
        ({"ui/ball.ts": 'const easing = "Bounce"; ball.bounce();'}, "email_webhooks", "unknown"),
        ({"api/mail.ts": 'if (event.type === "email.received") {'}, "inbound_email", "must"),
        ({"api/mail.py": 'reply = body["StrippedTextReply"]'}, "inbound_email", "must"),
        ({"package.json": package("imapflow")}, "inbound_email", "unknown"),
        ({"api/pay.ts": 'if (event.type === "payment.received") {'}, "inbound_email", "unknown"),
        ({"lib/news.ts": "await resend.broadcasts.send(id);"}, "marketing_email", "must"),
        ({"lib/news.ts": 'send({ MessageStream: "broadcast" })'}, "marketing_email", "must"),
        ({"lib/mail.ts": 'send({ MessageStream: "outbound" })'}, "marketing_email", "unknown"),
        ({"lib/mail.ts": "await resend.emails.send(message);"}, "marketing_email", "unknown"),
    ],
)
async def test_found_in_code(
    web: Web, files: dict[str, str], feature: Feature, level: str | None
) -> None:
    found = need(await read(web, files), feature)
    assert found and found.level == level
    assert bool(found.evidence) == (found.source == "code")


@pytest.mark.parametrize(
    ("files", "feature"),
    [
        ({".env.example": "SMTP_HOST=smtp.example.com"}, "smtp"),
        ({"package.json": package("imapflow")}, "inbound_email"),
        ({"lib/mail.ts": 'headers: { "List-Unsubscribe": link }'}, "marketing_email"),
    ],
)
async def test_only_a_hint_is_asked_about(
    web: Web, files: dict[str, str], feature: Feature
) -> None:
    found = need(await read(web, files), feature)
    assert found and (found.level, found.source) == ("unknown", "code") and found.question


@pytest.mark.parametrize(
    ("files", "tool"),
    [
        ({"package.json": package("resend")}, "resend"),
        ({"package.json": package("postmark")}, "postmark"),
        ({"package.json": package("@aws-sdk/client-ses")}, "amazon-ses"),
        ({"app/mail.py": 'ses = boto3.client("ses")'}, "amazon-ses"),
        ({"package.json": package("mailgun.js")}, "mailgun"),
        ({"src/mail.ts": 'import { EmailMessage } from "cloudflare:email";'}, "cloudflare-email"),
        ({"package.json": package("@aws-sdk/client-s3")}, None),
        # uptime-kuma: people connect their own account, one of many.
        ({"server/notification-providers/a.js": 'post("https://api.resend.com/emails")'}, None),
        ({"app/mail.py": 'sessions = boto3.client("sessions")'}, None),
        ({"src/mail.ts": 'import { env } from "cloudflare:workers";'}, None),
    ],
)
async def test_the_service_a_project_uses(
    web: Web, files: dict[str, str], tool: str | None
) -> None:
    email = {"resend", "postmark", "amazon-ses", "mailgun", "cloudflare-email"}
    used = {u.product_id for u in (await read(web, files)).uses}
    assert used & email == ({tool} if tool else set())


async def test_email_files_are_read_before_others(
    web: Web, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A page or a change to the database that mentions email takes no place."""
    monkeypatch.setitem(reader.MAX_FILES, "source", 1)
    bounced = 'if (m.notificationType === "Bounce") {'
    files = {"src/server.ts": "listen()", "src/deep/er/aws-ses-controller.ts": bounced}
    skipped = {"src/deep/er/debounce.ts": "", "src/deep/er/pg-migrations/add-email.ts": ""}
    skipped |= {"src/deep/er/email-form.tsx": ""}
    found = need(await read(web, files | skipped), "email_webhooks")
    assert found and [e.path for e in found.evidence] == ["src/deep/er/aws-ses-controller.ts"]
    assert not [url for url in web.urls if any(url.endswith(path) for path in skipped)]
