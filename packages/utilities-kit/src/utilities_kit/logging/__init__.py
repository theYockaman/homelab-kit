"""JSON Lines logging on the standard library: one object per line, with key-value fields.

Usage::

    configure(level="INFO", file=Path("var/logs/app.jsonl"))
    log = get_logger("api")
    log.info("request.done", path="/livez", ms=3)
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT_NAME = "app"


class JsonFormatter(logging.Formatter):
    """Format a record as one JSON object: time, level, logger, event and any extra fields."""

    def format(self, record: logging.LogRecord) -> str:
        """Return the record as a single JSON line."""
        line: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "event": record.getMessage(),
            **getattr(record, "fields", {}),
        }
        if record.exc_info:
            line["error"] = self.formatException(record.exc_info)
        return json.dumps(line, default=str)


class Logger:
    """A thin wrapper so calls read ``log.info("event", key=value)``."""

    def __init__(self, inner: logging.Logger):
        """Wrap a standard library logger."""
        self.inner = inner

    def _log(self, level: int, event: str, fields: dict[str, Any], exc_info: bool = False) -> None:
        """Emit one event with its fields."""
        self.inner.log(level, event, extra={"fields": fields}, exc_info=exc_info)

    def debug(self, event: str, **fields: Any) -> None:
        """Log at debug level."""
        self._log(logging.DEBUG, event, fields)

    def info(self, event: str, **fields: Any) -> None:
        """Log at info level."""
        self._log(logging.INFO, event, fields)

    def warning(self, event: str, **fields: Any) -> None:
        """Log at warning level."""
        self._log(logging.WARNING, event, fields)

    def error(self, event: str, **fields: Any) -> None:
        """Log at error level."""
        self._log(logging.ERROR, event, fields)

    def exception(self, event: str, **fields: Any) -> None:
        """Log at error level with the current exception's traceback."""
        self._log(logging.ERROR, event, fields, exc_info=True)


def configure(level: str = "INFO", file: Path | None = None, root: str = ROOT_NAME) -> logging.Logger:
    """Send ``root`` and its children to stderr (and ``file`` when given) as JSON Lines."""
    logger = logging.getLogger(root)
    logger.setLevel(level.upper())
    logger.propagate = False
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    if file is not None:
        file.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(file, encoding="utf-8"))
    for handler in handlers:
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
    return logger


def get_logger(name: str, root: str = ROOT_NAME) -> Logger:
    """Return a logger under ``root`` (``app.<name>``)."""
    return Logger(logging.getLogger(f"{root}.{name}"))
