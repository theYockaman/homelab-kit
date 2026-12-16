"""The audit log table: one row per change, never edited or deleted by the app."""

from __future__ import annotations

from typing import Any

from sqlalchemy import JSON, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from homelab_kit.core.db import Base, utc_now


class AuditRow(Base):
    """One change: who (``actor_*``, ``via``), what (``entity``, ``entity_id``, ``action``, ``changes``), when."""

    __tablename__ = "audit_log"
    # AUTOINCREMENT: an entry's id is never reused, and backups keep the counter on SQLite as on Postgres.
    __table_args__ = (Index("ix_audit_log_entity", "entity", "entity_id"), {"sqlite_autoincrement": True})

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[str] = mapped_column(Text, default=utc_now)
    actor_id: Mapped[int | None] = mapped_column(Integer)  # no foreign key: history outlives what it names
    actor_name: Mapped[str] = mapped_column(Text)
    via: Mapped[str] = mapped_column(Text)
    entity: Mapped[str] = mapped_column(Text)
    entity_id: Mapped[str] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text)
    label: Mapped[str] = mapped_column(Text, default="", server_default="")
    changes: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
