"""The one-time setup code: what proves the person in the wizard can see the server.

While setup is needed, the API makes a random code at startup, prints it to its console (``docker compose logs
api`` shows it) and writes it to ``var/data/setup-code.txt``, readable only by the server's user. The wizard asks
for it before it makes anything. Once the first admin exists the file is deleted and the code no longer works.

The code never goes into an HTTP response or the JSON log file. It is 12 characters from an alphabet without
look-alikes (no I, O, 0 or 1), about 60 bits, shown as ``ABCD-EFGH-JKLM``; case, spaces and dashes don't matter
when it's typed.
"""

from __future__ import annotations

import hmac
import os
import re
import secrets
import sys
import time
from pathlib import Path
from typing import TextIO

from homelab_kit.core.config import AppConfig

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
LENGTH = 12
FILE_NAME = "setup-code.txt"


def code_file(cfg: AppConfig) -> Path:
    """Where the code is kept: ``var/data/setup-code.txt``."""
    return cfg.paths.data / FILE_NAME


def normalize(code: str) -> str:
    """The code without spaces or dashes, in capitals."""
    return re.sub(r"[^A-Z0-9]", "", code.upper())


def pretty(code: str) -> str:
    """``ABCDEFGHJKLM`` as ``ABCD-EFGH-JKLM``."""
    raw = normalize(code)
    return "-".join(raw[i:i + 4] for i in range(0, len(raw), 4))


def new_code() -> str:
    """A fresh random code."""
    return "".join(secrets.choice(ALPHABET) for _ in range(LENGTH))


def read(cfg: AppConfig) -> str | None:
    """The current code, or None when there is none (or the file is damaged)."""
    try:
        raw = normalize(code_file(cfg).read_text(encoding="utf-8"))
    except OSError:
        return None
    if len(raw) != LENGTH or any(char not in ALPHABET for char in raw):
        return None
    return raw


def ensure(cfg: AppConfig) -> str:
    """The current code, making and saving one (owner-only file) when there is none. A restart keeps the code, so
    what the install script printed stays right."""
    current = read(cfg)
    if current:
        return current
    code = new_code()
    path = code_file(cfg)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(pretty(code) + "\n")
    return code


def matches(cfg: AppConfig, given: str) -> bool:
    """Whether ``given`` is the current code (compared in constant time). False when there is no code."""
    current = read(cfg)
    if not current or not given:
        return False
    return hmac.compare_digest(normalize(given).encode(), current.encode())


def clear(cfg: AppConfig) -> None:
    """Delete the code: setup is done. On Windows a request reading the file at that moment blocks the delete, so try
    a few times; a file left behind is harmless (setup is locked in the database, so the code is never checked
    again) and the next start deletes it."""
    path = code_file(cfg)
    for attempt in range(20):
        try:
            path.unlink(missing_ok=True)
            return
        except PermissionError:
            time.sleep(0.05 * (attempt + 1))


def announce(cfg: AppConfig, code: str, stream: TextIO | None = None) -> None:
    """Print the code and where to use it to the console (never to the JSON log file)."""
    base = (cfg.notifications.public_url or f"http://127.0.0.1:{cfg.host_port or cfg.api_port}").rstrip("/")
    lines = [
        "",
        "=" * 64,
        f"  {cfg.app_name} needs its first admin.",
        f"  Open {base}/setup and enter this setup code:",
        "",
        f"      {pretty(code)}",
        "",
        f"  It is also in {code_file(cfg)} on the server.",
        "  It stops working once the admin is made.",
        "=" * 64,
        "",
    ]
    out = stream or sys.stderr
    out.write("\n".join(lines))
    out.flush()
