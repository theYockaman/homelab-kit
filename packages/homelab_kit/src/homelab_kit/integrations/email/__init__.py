"""Send one email over SMTP with the standard library (``smtplib``): plain text, with an HTML alternative."""

from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage

from homelab_kit.core.config import EmailSettings


def build(settings: EmailSettings, to: str, subject: str, text: str, html: str | None = None) -> EmailMessage:
    """The message: ``text`` as the body, ``html`` (if any) as the alternative part."""
    message = EmailMessage()
    message["From"] = settings.from_address or ""
    message["To"] = to
    message["Subject"] = subject
    message.set_content(text)
    if html:
        message.add_alternative(html, subtype="html")
    return message


def send(settings: EmailSettings, message: EmailMessage) -> None:
    """Hand ``message`` to the SMTP server; raises on any failure (the caller retries)."""
    if not settings.configured:
        raise RuntimeError("email is not set up: [notifications.email] needs host and from_address")
    host, port, timeout = settings.host or "", settings.port, settings.timeout_seconds
    context = ssl.create_default_context()
    if settings.security == "ssl":
        server: smtplib.SMTP = smtplib.SMTP_SSL(host, port, timeout=timeout, context=context)
    else:
        server = smtplib.SMTP(host, port, timeout=timeout)
    with server:
        if settings.security == "starttls":
            server.starttls(context=context)
        if settings.username:
            server.login(settings.username, settings.password or "")
        server.send_message(message)
