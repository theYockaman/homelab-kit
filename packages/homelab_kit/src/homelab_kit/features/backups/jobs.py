"""Backup jobs for the worker."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from homelab_kit.core.logging import get_logger
from homelab_kit.features.backups.service import prune, snapshot

if TYPE_CHECKING:
    from homelab_kit.core.lifecycle import App

log = get_logger("backups")


def register(app: App) -> None:
    """Add the backup job handlers."""

    @app.jobs.handler("backups.snapshot")
    async def take(_payload: dict[str, Any]) -> str:
        """Back the database up into var/backups, then delete what the retention rule doesn't keep."""
        folder, keep = app.cfg.paths.backups, app.cfg.backups
        backup = await asyncio.to_thread(snapshot, app.engine, folder)
        removed = await asyncio.to_thread(prune, folder, keep.keep_daily, keep.keep_weekly)
        log.info("backups.snapshot", file=backup.path.name, bytes=backup.size, pruned=len(removed))
        return backup.path.name
