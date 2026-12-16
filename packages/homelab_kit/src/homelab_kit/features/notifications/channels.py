"""How each channel sends one notification. ``SENDERS`` maps a channel to its sender.

A sender raises on failure; ``service.deliver`` counts the attempt and retries later. The test plugin
(``homelab_kit.testing``) swaps ``SENDERS`` for fakes, so nothing is ever sent from a test.
"""

from __future__ import annotations

import html
from collections.abc import Callable
from dataclasses import dataclass

from homelab_kit.core.config import NotificationSettings
from homelab_kit.integrations import email, ntfy


@dataclass(frozen=True)
class Outgoing:
    """What a sender needs: the message, where it goes, and a full link (when ``public_url`` is set)."""

    channel: str
    to: str              # an email address or an ntfy topic
    title: str
    body: str
    url: str | None


Sender = Callable[[NotificationSettings, Outgoing], None]
CHANNELS = ("email", "push")


def send_email(settings: NotificationSettings, out: Outgoing) -> None:
    """Email it: the body as text, and a small HTML part with the link as a button."""
    text = out.body + (f"\n\nOpen: {out.url}" if out.url else "")
    link = f'<p><a href="{html.escape(out.url)}">Open</a></p>' if out.url else ""
    page = f"<h2>{html.escape(out.title)}</h2><p>{html.escape(out.body)}</p>{link}"
    email.send(settings.email, email.build(settings.email, out.to, out.title, text, page))


def send_push(settings: NotificationSettings, out: Outgoing) -> None:
    """Push it to the user's ntfy topic; tapping it opens the link."""
    ntfy.publish(settings.push, out.to, out.title, out.body or out.title, click=out.url)


SENDERS: dict[str, Sender] = {"email": send_email, "push": send_push}


def configured(settings: NotificationSettings, channel: str) -> bool:
    """Whether this server can send on ``channel`` at all."""
    return settings.email.configured if channel == "email" else settings.push.configured
