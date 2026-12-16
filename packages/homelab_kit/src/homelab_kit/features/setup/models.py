"""The ``setup_state`` table: one row, written once, when the first admin is made."""

from __future__ import annotations

from sqlalchemy import CheckConstraint, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from homelab_kit.core.db import Base, utc_now


class SetupStateRow(Base):
    """Setup is done. ``id`` is always 1, so a second claim collides on the primary key and fails, even when two
    arrive at the same moment from different processes."""

    __tablename__ = "setup_state"
    __table_args__ = (CheckConstraint("id = 1", name="ck_setup_state_single_row"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    completed_at: Mapped[str] = mapped_column(Text, default=utc_now)
    via: Mapped[str] = mapped_column(Text)          # "web" (the wizard), "cli" (create-admin) or "upgrade"
    admin: Mapped[str] = mapped_column(Text, default="")
