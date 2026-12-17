"""Notes jobs for the worker."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homelab_kit.core.logging import get_logger
from homelab_kit.features.notes.service import NotesService

if TYPE_CHECKING:
    from homelab_kit.core.lifecycle import App

log = get_logger("notes")


def register(app: App) -> None:
    """Add the notes job handlers."""

    @app.jobs.handler("notes.count")
    async def count(_payload: dict[str, Any]) -> int:
        """Log how many notes there are (an example scheduled job)."""
        with app.session() as session:
            total = NotesService(session).count()
        log.info("notes.count", total=total)
        return total
