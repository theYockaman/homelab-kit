"""The app's loggers, all under ``homelab_kit`` and written as JSON Lines."""

from __future__ import annotations

from pathlib import Path

from utilities_kit.logging import Logger
from utilities_kit.logging import configure as _configure
from utilities_kit.logging import get_logger as _get_logger

ROOT = "homelab_kit"


def configure(level: str = "INFO", file: Path | None = None) -> None:
    """Send the app's logs to stderr and, when given, ``file``."""
    _configure(level, file, root=ROOT)


def get_logger(name: str) -> Logger:
    """Return ``homelab_kit.<name>``."""
    return _get_logger(name, root=ROOT)
