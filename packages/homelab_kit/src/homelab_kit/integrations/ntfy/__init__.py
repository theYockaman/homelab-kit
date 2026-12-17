"""Publish one push message to an ntfy server (https://ntfy.sh or self-hosted) with the standard library."""

from __future__ import annotations

import base64
import re
import urllib.request

from homelab_kit.core.config import PushSettings

TOPIC = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def header_text(value: str) -> str:
    """``value`` as an HTTP header: as is when ASCII, else RFC 2047 encoded (ntfy decodes it)."""
    if value.isascii():
        return value
    return f"=?UTF-8?B?{base64.b64encode(value.encode()).decode()}?="


def request(settings: PushSettings, topic: str, title: str, message: str,
            click: str | None = None) -> urllib.request.Request:
    """The HTTP request that publishes ``message`` to ``topic``."""
    if not TOPIC.match(topic):
        raise ValueError("an ntfy topic is 1-64 letters, digits, - or _")
    headers = {"Title": header_text(title), "Content-Type": "text/plain; charset=utf-8"}
    if click:
        headers["Click"] = click
    if settings.token:
        headers["Authorization"] = f"Bearer {settings.token}"
    url = f"{(settings.server or '').rstrip('/')}/{topic}"
    return urllib.request.Request(url, data=message.encode("utf-8"), headers=headers, method="POST")


def publish(settings: PushSettings, topic: str, title: str, message: str, click: str | None = None) -> None:
    """Send it; raises on any failure (the caller retries)."""
    if not settings.configured:
        raise RuntimeError("push is not set up: [notifications.push] needs server")
    with urllib.request.urlopen(request(settings, topic, title, message, click), timeout=settings.timeout_seconds):
        pass
