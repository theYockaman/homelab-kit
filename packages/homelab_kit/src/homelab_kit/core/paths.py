"""Filesystem layout: ``content/`` is versioned data, ``var/`` is gitignored runtime output."""

from __future__ import annotations

import os
from pathlib import Path


def find_root(start: Path | None = None) -> Path:
    """Find the repository root (the folder holding ``content/`` and ``packages/``).

    ``HOMELAB_KIT_ROOT`` wins; then the working directory and its parents; then this file's parents.
    """
    env = os.environ.get("HOMELAB_KIT_ROOT")
    if env:
        return Path(env).resolve()
    here = (start or Path.cwd()).resolve()
    for candidate in (here, *here.parents, *Path(__file__).resolve().parents):
        if (candidate / "content").is_dir() and (candidate / "packages").is_dir():
            return candidate
    return here


class Paths:
    """Named locations under the repository root."""

    def __init__(self, root: Path, *, content: Path | None = None, var: Path | None = None):
        """Resolve the root and optional overrides for ``content`` and ``var``."""
        self.root = Path(root).resolve()
        self.content = Path(content).resolve() if content else self.root / "content"
        self.var = Path(var).resolve() if var else self.root / "var"

    @property
    def configs(self) -> Path:
        """TOML settings profiles."""
        return self.root / "configs"

    @property
    def schedules(self) -> Path:
        """Worker schedules."""
        return self.content / "schedules.toml"

    @property
    def data(self) -> Path:
        """Databases and other durable runtime state."""
        return self.var / "data"

    @property
    def db(self) -> Path:
        """The SQLite database file."""
        return self.data / "homelab_kit.db"

    @property
    def backups(self) -> Path:
        """Database backups (``homelab_kit backup``)."""
        return self.var / "backups"

    @property
    def logs(self) -> Path:
        """Log files."""
        return self.var / "logs"

    @property
    def web_dist(self) -> Path:
        """The built web UI the API serves at ``/``."""
        return self.root / "apps" / "web" / "dist"

    def ensure(self) -> Paths:
        """Create the runtime folders."""
        for path in (self.data, self.backups, self.logs):
            path.mkdir(parents=True, exist_ok=True)
        return self
