"""Layered TOML configuration: base, then a profile, then private local overrides, then the environment.

Layout under a config folder, for an app called ``name``::

    base/<name>.toml           shared defaults
    <profile>/<name>.toml      dev, prod, ... (picked by the env argument, local ``env =``, or the default)
    local/<name>.toml          private machine overrides, gitignored

Nested tables merge key by key; lists and scalars replace.
"""

from __future__ import annotations

import json
import os
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any


def read_toml(path: Path) -> dict[str, Any]:
    """Return the parsed TOML file, or an empty dict when it does not exist."""
    if not path.is_file():
        return {}
    with path.open("rb") as stream:
        return tomllib.load(stream)


def deep_merge(base: Mapping[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    """Merge ``override`` onto ``base``: tables merge recursively, everything else replaces."""
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, Mapping) and isinstance(merged.get(key), Mapping):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load_layers(
    config_dir: Path,
    name: str,
    *,
    env: str | None = None,
    use_local: bool = True,
    default_env: str = "dev",
) -> dict[str, Any]:
    """Merge ``base``, the selected profile and ``local`` for ``name``; the result's ``env`` is the profile.

    The profile is ``env`` when given, else ``env`` in the local file, else ``default_env``.
    Profile ``"base"`` means base and local only.
    """
    base = read_toml(config_dir / "base" / f"{name}.toml")
    local = read_toml(config_dir / "local" / f"{name}.toml") if use_local else {}
    profile = env or local.get("env") or default_env
    layer = read_toml(config_dir / profile / f"{name}.toml") if profile != "base" else {}
    merged = deep_merge(deep_merge(base, layer), local)
    merged["env"] = profile
    return merged


def parse_value(text: str) -> Any:
    """Read an environment value as JSON (numbers, booleans, lists, tables), else as plain text."""
    try:
        return json.loads(text)
    except ValueError:
        return text


def env_overrides(
    prefix: str,
    environ: Mapping[str, str] | None = None,
    *,
    exclude: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """Collect ``<PREFIX>KEY`` variables as nested settings; ``__`` separates table levels.

    ``HOMELAB_KIT_API_PORT=8097`` gives ``{"api_port": 8097}`` and ``HOMELAB_KIT_SERVER__WORKERS=4`` gives
    ``{"server": {"workers": 4}}``. Names in ``exclude`` (without the prefix, any case) are skipped.
    """
    environ = os.environ if environ is None else environ
    skip = {item.lower() for item in exclude}
    found: dict[str, Any] = {}
    for key, value in environ.items():
        if not key.startswith(prefix):
            continue
        name = key[len(prefix):].lower()
        if not name or name in skip:
            continue
        parts = name.split("__")
        target = found
        for part in parts[:-1]:
            target = target.setdefault(part, {})
        target[parts[-1]] = parse_value(value)
    return found
