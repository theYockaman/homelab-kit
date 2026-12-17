"""The hosts table. Passwords and keys are not here: they are in the secret store, under ``host:<id>:...``."""

from __future__ import annotations

from sqlalchemy import Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from homelab_kit.core.db import Base, utc_now


class HostRow(Base):
    """One Linux machine the app manages over SSH."""

    __tablename__ = "hosts"
    __table_args__ = {"sqlite_autoincrement": True}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, unique=True)
    address: Mapped[str] = mapped_column(Text)
    port: Mapped[int] = mapped_column(Integer, default=22)
    username: Mapped[str] = mapped_column(Text)
    # app-key: the app's own key pair | key-file: a private key file on the machine the app runs on |
    # password: a saved password | agent: the local SSH agent (local installs only)
    auth: Mapped[str] = mapped_column(Text, default="app-key")
    key_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    host_key: Mapped[str | None] = mapped_column(Text, nullable=True)   # trusted server key, OpenSSH format
    notes: Mapped[str] = mapped_column(Text, default="", server_default="")
    created_at: Mapped[str] = mapped_column(Text, default=utc_now)
    checked_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    check_json: Mapped[str | None] = mapped_column(Text, nullable=True)   # the last check: facts or the error
