"""Features, one folder per domain, discovered by convention.

Each feature may provide any of:

- ``models.py`` - its tables, as SQLAlchemy models on ``homelab_kit.core.db.Base`` (migrations in ``homelab_kit/migrations``).
- ``service.py`` - the logic, taking a database session (no FastAPI here, so routes and jobs share it).
- ``routes.py`` - a FastAPI ``router`` (or ``routers``), mounted by ``apps/api``.
- ``jobs.py`` - ``register(app)``, adding handlers to ``app.jobs`` for the worker.
- ``tools.py`` - ``TOOLS`` for AI clients, served at ``/mcp`` by ``homelab_kit.core.mcp``.

Adding a feature never means editing a central file: the database, the API and the worker find it here. A new
table also needs a migration (``homelab_kit db revision``).
"""

from __future__ import annotations

import importlib
import pkgutil
from types import ModuleType
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from homelab_kit.core.lifecycle import App


def feature_names() -> list[str]:
    """Return the names of feature packages."""
    return sorted(info.name for info in pkgutil.iter_modules(__path__) if info.ispkg)


def feature_modules(kind: str) -> list[ModuleType]:
    """Import ``<feature>.<kind>`` for every feature that has one."""
    found = []
    for name in feature_names():
        module_name = f"{__name__}.{name}.{kind}"
        try:
            found.append(importlib.import_module(module_name))
        except ModuleNotFoundError as exc:
            if exc.name != module_name:
                raise
    return found


def routers() -> list[Any]:
    """Every feature's FastAPI ``router`` (or each of its ``routers``)."""
    found: list[Any] = []
    for module in feature_modules("routes"):
        several = getattr(module, "routers", None)
        found.extend(several if several is not None else [module.router])
    return found


def register_jobs(app: App) -> None:
    """Let every feature add its job handlers."""
    for module in feature_modules("jobs"):
        module.register(app)
