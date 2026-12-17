"""The ``instance_settings`` table: settings an admin chose for this install, by key."""

from __future__ import annotations

from typing import Any

from sqlalchemy import JSON, Text
from sqlalchemy.orm import Mapped, mapped_column

from homelab_kit.core.db import Base, utc_now


class InstanceSettingRow(Base):
    """One setting, such as ``app_name`` or ``notifications.public_url``. ``value`` is any JSON value."""

    __tablename__ = "instance_settings"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[Any] = mapped_column(JSON)
    updated_at: Mapped[str] = mapped_column(Text, default=utc_now, onupdate=utc_now)
