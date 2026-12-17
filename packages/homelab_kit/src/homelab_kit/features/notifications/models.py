"""The notifications, deliveries and notification_preferences tables."""

from __future__ import annotations

from sqlalchemy import Boolean, ForeignKey, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from homelab_kit.core.db import Base, utc_now


class NotificationRow(Base):
    """One notification for one user: what the bell shows. ``read_at`` is set when they read it."""

    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(Text)              # e.g. "note.added"
    title: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text, default="")
    link: Mapped[str | None] = mapped_column(Text, default=None)   # a web UI hash route, e.g. "#/notes/3"
    created_at: Mapped[str] = mapped_column(Text, default=utc_now)
    read_at: Mapped[str | None] = mapped_column(Text, default=None)


class DeliveryRow(Base):
    """Sending one notification on one channel (email or push): its status, attempts and last error."""

    __tablename__ = "deliveries"
    __table_args__ = (Index("ix_deliveries_status_next", "status", "next_attempt_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    notification_id: Mapped[int] = mapped_column(ForeignKey("notifications.id", ondelete="CASCADE"), index=True)
    channel: Mapped[str] = mapped_column(Text)           # "email" or "push"
    status: Mapped[str] = mapped_column(Text)            # "pending", "sent", "failed" or "skipped"
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[str | None] = mapped_column(Text, default=None)
    last_error: Mapped[str | None] = mapped_column(Text, default=None)
    sent_at: Mapped[str | None] = mapped_column(Text, default=None)


class PreferenceRow(Base):
    """Which channels besides the app a user gets, and where. In-app is always on."""

    __tablename__ = "notification_preferences"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    email: Mapped[bool] = mapped_column(Boolean, default=False)
    email_address: Mapped[str | None] = mapped_column(Text, default=None)
    push: Mapped[bool] = mapped_column(Boolean, default=False)
    ntfy_topic: Mapped[str | None] = mapped_column(Text, default=None)
