"""Background jobs: named async handlers the worker runs on a schedule or on demand."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from homelab_kit.core.logging import get_logger

Handler = Callable[[dict[str, Any]], Awaitable[Any]]
log = get_logger("jobs")


class Jobs:
    """A registry of job kinds and their handlers."""

    def __init__(self) -> None:
        """Start with no handlers."""
        self.handlers: dict[str, Handler] = {}

    def handler(self, kind: str) -> Callable[[Handler], Handler]:
        """Decorator: register ``func`` as the handler for ``kind``."""

        def register(func: Handler) -> Handler:
            """Store the handler under its kind."""
            if kind in self.handlers:
                raise ValueError(f"Job kind {kind!r} already has a handler")
            self.handlers[kind] = func
            return func

        return register

    def kinds(self) -> list[str]:
        """Every registered job kind."""
        return sorted(self.handlers)

    async def run(self, kind: str, payload: dict[str, Any] | None = None) -> Any:
        """Run one job now; failures are logged and re-raised."""
        if kind not in self.handlers:
            raise KeyError(f"No handler for job kind {kind!r}")
        log.info("job.start", kind=kind)
        try:
            result = await self.handlers[kind](payload or {})
        except Exception:
            log.exception("job.failed", kind=kind)
            raise
        log.info("job.done", kind=kind)
        return result
