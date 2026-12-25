"""Email services: messages that an app sends, and what comes back."""

import re

from .base import About, Clue, Packages, Sign, Wanted

ABOUT = About(
    noun="email service",
    read_first=re.compile(r"e?mail|smtp|notif|newsletter|campaign|webhook|inbound", re.I),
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
                    "nodemailer aiosmtplib flask-mail gopkg.in/gomail.v2 lettre",
                    "The app sends email over SMTP with the {} package.",
                ),
            ),
            signs=(
                Sign(
                    re.compile(r"^\s*(?:import smtplib\b|from smtplib import\b)"),
                    "The app sends email over SMTP.",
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
        ),
    },
)
