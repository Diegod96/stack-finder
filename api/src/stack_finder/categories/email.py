"""Email services: messages that an app sends, and what comes back."""

import re

from .base import About, Clue, Generic, Packages, Sign, Wanted

# Beside the name in a title, one of these means the service.
_EMAIL = re.compile(
    r"\b(?:transactional|smtp|deliverability|mailgun|sendgrid|mailchimp|amazon ses|aws ses)\b", re.I
)

ABOUT = About(
    noun="email service",
    # By the name of the file. Pages, types and changes to the database only mention email.
    read_first=re.compile(
        r"^(?!.*(?:migrations|interfaces|types|templates)/)"
        r".*(?:mail|smtp|newsletter|broadcast|inbound|(?<!de)bounce|(?<![a-z])ses(?![a-z]))"
        r"[^/]*\.(?!tsx|jsx)\w+$",
        re.I,
    ),
    wanted={
        "smtp": Wanted(
            label="Sends over SMTP",
            offers="SMTP",
            default=Clue(
                "unknown",
                "guess",
                "No use of SMTP was seen.",
                question="Must it work with a tool that can only send over SMTP?",
            ),
            said=r"smtp",
            packages=(
                Packages(
                    "nodemailer aiosmtplib flask-mail fastapi-mail gopkg.in/gomail.v2 "
                    "github.com/wneessen/go-mail lettre phpmailer/phpmailer mailkit",
                    "The app has code that sends email over SMTP, with the {} package.",
                ),
            ),
            signs=(
                Sign(
                    re.compile(
                        r"^\s*(?:import smtplib\b|from smtplib import\b)"
                        r"|^\s*(?:import\s+)?\"net/smtp\"|\bdelivery_method\s*=\s*:smtp\b"
                        r"|\bdjango\.core\.mail\.backends\.smtp\b"
                    ),
                    "The app sends email over SMTP.",
                ),
                Sign(
                    re.compile(r"^\s*\w*(?:SMTP|MAIL)_(?:HOST|SERVER)\s*="),
                    "The example settings have a place for an SMTP server.",
                    level="unknown",
                    question="Will it send email over SMTP?",
                    files=re.compile(r"(^|/)\.?env[^/]*$"),
                ),
            ),
        ),
        "email_webhooks": Wanted(
            label="Tells the app when an email bounces",
            offers="webhooks",
            default=Clue(
                "unknown",
                "guess",
                "No code that listens for bounced emails was seen.",
                question="Must the app know when an email was not delivered?",
            ),
            said=r"bounce (?:webhooks?|notifications?|handling)|delivery webhooks?",
            signs=(
                Sign(
                    # The names that Resend, Amazon SES, Postmark, Mailgun, Cloudflare and SendGrid
                    # give to a bounce or a complaint, or to a field that only comes with one.
                    re.compile(
                        r"""["'`]email\.(?:bounced|complained)["'`]"""
                        r"""|\b(?:notificationType|eventType)\b["'\])]*\s*={2,3}\s*["']"""
                        r"""(?:Bounce|Complaint)["']"""
                        r"""|\bbounce(?:\??\.|\[["'])bouncedRecipients\b"""
                        r"""|\bRecordType\b["'\])]*\s*={2,3}\s*["'](?:Bounce|SpamComplaint)["']"""
                        r"""|["'`]permanent_fail["'`]"""
                        r"""|["'`]cf\.email\.sending\.message\.(?:bounced|complained)["'`]"""
                        r"""|\bsg_message_id\b"""
                    ),
                    "The code acts on messages about emails that bounced.",
                ),
            ),
        ),
        "inbound_email": Wanted(
            label="Receives email",
            offers="inbound email",
            default=Clue(
                "unknown",
                "guess",
                "No code that receives email was seen.",
                question="Must the app read email that people send to it?",
            ),
            said=r"inbound e-?mails?|receiv(?:e|es|ing) e-?mails?",
            packages=(
                Packages(
                    "imapflow imap imap-simple node-imap imapclient imap-tools "
                    "github.com/emersion/go-imap",
                    "The app reads a mailbox with the {} package.",
                    level="unknown",
                    question="Should the email service receive that email instead?",
                ),
            ),
            signs=(
                Sign(
                    # The same six, for an email that comes in.
                    re.compile(
                        r"""["'`]email\.received["'`]"""
                        r"""|\bnotificationType\b["'\])]*\s*={2,3}\s*["']Received["']"""
                        r"""|\bStrippedTextReply\b|["'`](?:stripped-text|body-plain)["'`]"""
                        r"""|\bForwardableEmailMessage\b|\bActionMailbox::Base\b"""
                    ),
                    "The code handles email that people send to the app.",
                ),
            ),
        ),
        "marketing_email": Wanted(
            label="Newsletters and other marketing email",
            offers="marketing emails",
            default=Clue(
                "unknown",
                "guess",
                "No newsletter was seen.",
                question="Will you also send newsletters or offers?",
            ),
            said=r"newsletters?|marketing e-?mails?|e-?mail campaigns?",
            signs=(
                Sign(
                    re.compile(
                        r"""\bresend\.broadcasts\.(?:create|send)\("""
                        r"""|\bMessageStream["']?\s*[:=]\s*["']broadcast"""
                    ),
                    "The code sends one email to a whole list.",
                ),
                Sign(
                    re.compile(
                        r"""["'`]List-Unsubscribe["'`]"""
                        r"""|\b(?:send_?newsletter|newsletter_?subscri(?:ber|ption))s?\b""",
                        re.I,
                    ),
                    "The code has emails that people can unsubscribe from.",
                    level="unknown",
                    question="Do you send newsletters or offers, beside the app's own emails?",
                ),
            ),
        ),
    },
    used_packages={
        **dict.fromkeys(
            ("resend", "github.com/resend/resend-go", "resend/resend-php", "resend/resend-laravel"),
            "resend",
        ),
        **dict.fromkeys(
            ("postmark", "postmarker", "postmark-rails", "wildbit/postmark-php"), "postmark"
        ),
        **dict.fromkeys(
            (
                "@aws-sdk/client-ses",
                "@aws-sdk/client-sesv2",
                "aws-sdk-ses",
                "aws-sdk-sesv2",
                "django-ses",
                "github.com/aws/aws-sdk-go-v2/service/ses",
                "github.com/aws/aws-sdk-go-v2/service/sesv2",
            ),
            "amazon-ses",
        ),
        **dict.fromkeys(
            (
                "mailgun.js",
                "mailgun-js",
                "mailgun-ruby",
                "mailgun/mailgun-php",
                "github.com/mailgun/mailgun-go",
            ),
            "mailgun",
        ),
    },
    # The addresses that email is sent to, over SMTP or the vendor's API.
    used_code={
        "resend": re.compile(r"\b(?:smtp|api)\.resend\.com\b"),
        "postmark": re.compile(r"\b(?:smtp|smtp-broadcasts|api)\.postmarkapp\.com\b"),
        "amazon-ses": re.compile(
            r"""\bemail(?:-smtp)?\.[\w-]+\.amazonaws\.com\b"""
            r"""|\bboto3\.(?:client|resource)\(\s*["']ses(?:v2)?["']"""
        ),
        "mailgun": re.compile(r"\bsmtp\.(?:eu\.)?mailgun\.org\b|\bapi\.(?:eu\.)?mailgun\.net\b"),
        "cloudflare-email": re.compile(
            r"""\bsmtp\.mx\.cloudflare\.net\b|\bfrom\s+["']cloudflare:email["']"""
        ),
    },
    generic={
        "resend": Generic("Resend email", ("resend.com",), _EMAIL),
        "postmark": Generic("Postmark email", ("postmarkapp.com",), _EMAIL),
    },
)
