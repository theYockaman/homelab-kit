"""Notification jobs for the worker."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from homelab_kit.core.logging import get_logger
from homelab_kit.features.notifications.service import NotificationsService, settings_for

if TYPE_CHECKING:
    from homelab_kit.core.lifecycle import App

log = get_logger("notifications")


def register(app: App) -> None:
    """Add the notification job handlers."""

    def deliver() -> dict[str, int]:
        """Send what's due, on a session of its own (in a worker thread: sending blocks)."""
        with app.session() as session:
            return NotificationsService(session, settings_for(session, app.cfg)).deliver_due()

    @app.jobs.handler("notifications.deliver")
    async def deliver_due(_payload: dict[str, Any]) -> dict[str, int]:
        """Send pending email and push deliveries whose time has come (scheduled every minute)."""
        counts = await asyncio.to_thread(deliver)
        if any(counts.values()):
            log.info("notifications.delivered", **counts)
        return counts
