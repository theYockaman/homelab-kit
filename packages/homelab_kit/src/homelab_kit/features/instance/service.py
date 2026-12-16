"""``InstanceSettings``: settings an admin chose for this install, on a database session. No FastAPI.

The setup wizard writes them; anything may read them. A setting that was never chosen falls back to the config
(``app_name``, ``timezone``) or a default (``signup_mode`` is ``invite``). Keys are dotted, such as
``notifications.public_url``; a setup step's values are kept under ``<step id>.<field>``.

These are not secrets storage: a value here is shown to admins who ask for it by key. Integration secrets an app
must keep (an API key for an outside service) may live here, but the API never returns them.
"""

from __future__ import annotations

import re
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from homelab_kit.core.config import AppConfig
from homelab_kit.features.instance.models import InstanceSettingRow

SignupMode = Literal["open", "invite", "off"]
SIGNUP_MODES: tuple[SignupMode, ...] = ("open", "invite", "off")
DEFAULT_SIGNUP: SignupMode = "invite"
ZONE_NAME = re.compile(r"^(UTC|[A-Za-z][A-Za-z0-9_+-]*(/[A-Za-z0-9_+-]+)+)$")


class Basics(BaseModel):
    """What the wizard's "App basics" step sets."""

    app_name: str
    timezone: str
    signup_mode: SignupMode


def check_app_name(name: str) -> str:
    """The name, trimmed, or ValueError."""
    clean = " ".join(name.split())
    if not 1 <= len(clean) <= 64:
        raise ValueError("the app's name must be 1 to 64 characters")
    return clean


def check_timezone(name: str) -> str:
    """An IANA time zone name such as ``America/Chicago``, or ValueError.

    Checked against the time zone database when this machine has one; a slim container without it still accepts a
    well-formed name."""
    zone = name.strip()
    known = available_timezones()
    if known:
        if zone not in known and zone != "UTC":
            raise ValueError(f"unknown time zone {zone!r}: use a name such as America/Chicago")
        return zone
    if not ZONE_NAME.match(zone):
        raise ValueError(f"unknown time zone {zone!r}: use a name such as America/Chicago")
    try:
        ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError):
        pass  # no database to check against: the shape is all we can check
    return zone


def check_basics(basics: Basics) -> Basics:
    """The basics with a clean name and a known time zone, or ValueError."""
    if basics.signup_mode not in SIGNUP_MODES:
        raise ValueError("sign-up must be open, invite or off")
    return Basics(app_name=check_app_name(basics.app_name), timezone=check_timezone(basics.timezone),
                  signup_mode=basics.signup_mode)


class InstanceSettings:
    """Read and write this install's chosen settings."""

    def __init__(self, session: Session, cfg: AppConfig):
        """Use the caller's session; ``cfg`` gives the fallbacks."""
        self.session = session
        self.cfg = cfg

    def get(self, key: str, default: Any = None) -> Any:
        """The value stored under ``key``, or ``default``."""
        row = self.session.get(InstanceSettingRow, key)
        return default if row is None else row.value

    def values(self, prefix: str) -> dict[str, Any]:
        """Every stored value whose key starts with ``prefix.``, keyed by the rest (``{"public_url": ...}``)."""
        start = f"{prefix}."
        rows = self.session.scalars(select(InstanceSettingRow).where(InstanceSettingRow.key.startswith(start)))
        return {row.key[len(start):]: row.value for row in rows}

    def set(self, key: str, value: Any) -> None:
        """Store ``value`` under ``key`` (None removes it). The caller commits."""
        row = self.session.get(InstanceSettingRow, key)
        if value is None:
            if row is not None:
                self.session.delete(row)
            return
        if row is None:
            self.session.add(InstanceSettingRow(key=key, value=value))
        else:
            row.value = value

    def basics(self) -> Basics:
        """The app's name, time zone and sign-up mode: the chosen ones, else the config's."""
        return Basics(app_name=self.get("app_name", self.cfg.app_name),
                      timezone=self.get("timezone", self.cfg.timezone),
                      signup_mode=self.get("signup_mode", DEFAULT_SIGNUP))

    def set_basics(self, basics: Basics) -> Basics:
        """Store checked basics (ValueError when one is wrong). The caller commits."""
        clean = check_basics(basics)
        self.set("app_name", clean.app_name)
        self.set("timezone", clean.timezone)
        self.set("signup_mode", clean.signup_mode)
        return clean
