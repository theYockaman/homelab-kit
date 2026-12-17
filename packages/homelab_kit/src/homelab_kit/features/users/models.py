"""The users, sessions, api_tokens and login_failures tables."""

from __future__ import annotations

from sqlalchemy import Boolean, ForeignKey, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from homelab_kit.core.db import Base, utc_now


class UserRow(Base):
    """A person who can sign in. ``username`` is stored lowercase."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(Text, unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Text)  # "admin" or "staff"
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[str] = mapped_column(Text, default=utc_now)


class SessionRow(Base):
    """A signed-in browser or app. Only the token's SHA-256 is stored."""

    __tablename__ = "sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token_hash: Mapped[str] = mapped_column(Text, unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[str] = mapped_column(Text, default=utc_now)
    expires_at: Mapped[str] = mapped_column(Text)


class ApiTokenRow(Base):
    """A personal API token for the CLI and scripts. Only its SHA-256 is stored; ``prefix`` identifies it."""

    __tablename__ = "api_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token_hash: Mapped[str] = mapped_column(Text, unique=True)
    prefix: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[str] = mapped_column(Text, default=utc_now)
    last_used_at: Mapped[str | None] = mapped_column(Text, default=None)
    revoked_at: Mapped[str | None] = mapped_column(Text, default=None)


class LoginFailureRow(Base):
    """One wrong password (or unknown username), counted for the lockout rule."""

    __tablename__ = "login_failures"
    __table_args__ = (Index("ix_login_failures_username_at", "username", "at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(Text)
    at: Mapped[str] = mapped_column(Text, default=utc_now)
