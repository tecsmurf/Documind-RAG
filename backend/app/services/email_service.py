"""
Outgoing email
==============

One function, ``send_email``, behind a pluggable sender picked by EMAIL_PROVIDER:

- ``resend``  → Resend HTTP API (RESEND_API_KEY, EMAIL_FROM)
- ``smtp``    → any SMTP server: Gmail, Brevo, Mailgun, SES... (SMTP_HOST, SMTP_PORT,
                SMTP_USERNAME, SMTP_PASSWORD, SMTP_SECURITY, EMAIL_FROM)
- ``console`` → writes the email to the server log (development only; production
                refuses to start with it because reset links are secrets)

With nothing configured in production, ``send_email`` logs a warning and returns
False. Errors never include credentials or message bodies.
"""
import asyncio
import logging
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage

import httpx

from app.core.config import settings

logger = logging.getLogger("documind.email")

RESEND_URL = "https://api.resend.com/emails"


@dataclass(frozen=True)
class Email:
    to: str
    subject: str
    text: str
    html: str


class EmailNotConfigured(RuntimeError):
    pass


async def _send_console(email: Email) -> None:
    logger.info("Email (console sender) to=%s subject=%r\n%s", email.to, email.subject, email.text)


async def _send_resend(email: Email) -> None:
    async with httpx.AsyncClient(timeout=settings.EMAIL_TIMEOUT_SECONDS) as client:
        r = await client.post(
            RESEND_URL,
            headers={"Authorization": f"Bearer {settings.RESEND_API_KEY}"},
            json={
                "from": settings.EMAIL_FROM,
                "to": [email.to],
                "subject": email.subject,
                "text": email.text,
                "html": email.html,
            },
        )
    if r.status_code >= 300:
        raise RuntimeError(f"Resend rejected the email (HTTP {r.status_code})")


def _send_smtp_blocking(email: Email) -> None:
    msg = EmailMessage()
    msg["From"] = settings.EMAIL_FROM
    msg["To"] = email.to
    msg["Subject"] = email.subject
    msg.set_content(email.text)
    msg.add_alternative(email.html, subtype="html")
    context = ssl.create_default_context()
    timeout = settings.EMAIL_TIMEOUT_SECONDS
    if settings.SMTP_SECURITY == "ssl":
        server = smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT, timeout=timeout, context=context)
    else:
        server = smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=timeout)
    with server:
        if settings.SMTP_SECURITY == "starttls":
            server.starttls(context=context)
        if settings.SMTP_USERNAME:
            server.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
        server.send_message(msg)


async def _send_smtp(email: Email) -> None:
    await asyncio.to_thread(_send_smtp_blocking, email)


_SENDERS = {"console": _send_console, "resend": _send_resend, "smtp": _send_smtp}


async def send_email(email: Email) -> bool:
    """Send one email. Returns False (and logs why) instead of raising."""
    provider = settings.email_provider
    sender = _SENDERS.get(provider)
    if sender is None:
        logger.warning("Email not sent: EMAIL_PROVIDER is not configured.")
        return False
    try:
        await sender(email)
    except Exception as exc:  # noqa: BLE001 - never let email failures reach the client
        logger.error("Email via %s failed: %s", provider, type(exc).__name__)
        return False
    return True
