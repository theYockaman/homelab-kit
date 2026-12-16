"""Runs of setup tasks and their log lines. Secret parameters are never stored."""

from __future__ import annotations

from sqlalchemy import Boolean, ForeignKey, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from homelab_kit.core.db import Base, utc_now


class RunRow(Base):
    """One task action on one host: queued, running, then succeeded, failed or cancelled."""

    __tablename__ = "runs"
    __table_args__ = {"sqlite_autoincrement": True}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    host_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("hosts.id", ondelete="SET NULL"),
                                                nullable=True, index=True)
    host_name: Mapped[str] = mapped_column(Text)            # kept after the host is removed
    task_id: Mapped[str] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text)
    params_json: Mapped[str] = mapped_column(Text, default="{}")   # secrets shown as **********
    dry_run: Mapped[bool] = mapped_column(Boolean, default=False)
    delete_data: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(Text, default="queued", index=True)
    summary: Mapped[str] = mapped_column(Text, default="", server_default="")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[str] = mapped_column(Text, default=utc_now)
    started_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    finished_at: Mapped[str | None] = mapped_column(Text, nullable=True)


class RunLogRow(Base):
    """One line of a run's log."""

    __tablename__ = "run_logs"
    __table_args__ = {"sqlite_autoincrement": True}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(Integer, ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    at: Mapped[str] = mapped_column(Text, default=utc_now)
    level: Mapped[str] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)
