"""Users, sign-in, sessions, personal API tokens and the lockout rule, on a database session. No FastAPI.

Secrets never touch the database in the clear: passwords are scrypt hashes (``passwords.py``), and session and API
tokens are random strings stored only as their SHA-256. A session token starts ``ses_``, an API token ``tok_``.

Account changes are audited as the service's ``actor``: users added, role and active changes, password resets and
changes (recorded without any value), and tokens made or revoked. Sign-ins are only logged.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from homelab_kit.core.actor import Actor
from homelab_kit.core.config import AuthSettings
from homelab_kit.core.db import utc_now
from homelab_kit.core.logging import get_logger
from homelab_kit.features.audit.service import diff, record, snapshot
from homelab_kit.features.users import passwords
from homelab_kit.features.users.models import ApiTokenRow, LoginFailureRow, SessionRow, UserRow

log = get_logger("users")

Role = Literal["admin", "staff"]
USERNAME = re.compile(r"^[a-z0-9][a-z0-9._-]{1,31}$")
MIN_PASSWORD = 8       # the default for [auth] min_password_length
FLOOR_PASSWORD = 8     # no setting goes below this
MAX_PASSWORD = 256
AUDITED = ("username", "role", "active")


class LoginFailed(Exception):
    """Wrong username or password, or a locked username: the caller can't tell which, on purpose."""


class User(BaseModel):
    """A user as the API shows them."""

    id: int
    username: str
    role: Role
    active: bool
    created_at: str


class ApiToken(BaseModel):
    """A personal API token as the API shows it (never the token itself after creation)."""

    id: int
    name: str
    prefix: str
    created_at: str
    last_used_at: str | None
    revoked_at: str | None


def to_user(row: UserRow) -> User:
    """The API's view of a user row."""
    return User.model_validate(row, from_attributes=True)


def to_token(row: ApiTokenRow) -> ApiToken:
    """The API's view of a token row."""
    return ApiToken.model_validate(row, from_attributes=True)


def digest(token: str) -> str:
    """What the database stores for a token."""
    return hashlib.sha256(token.encode()).hexdigest()


def check_username(username: str) -> str:
    """The username, lowercased, or ValueError."""
    name = username.strip().lower()
    if not USERNAME.match(name):
        raise ValueError("username must be 2-32 characters: lowercase letters, digits, dots, hyphens, underscores")
    return name


def check_password(password: str, minimum: int = MIN_PASSWORD) -> str:
    """The password, or ValueError when it is shorter than ``minimum`` (``[auth] min_password_length``, never
    below 8) or longer than 256 characters."""
    minimum = max(minimum, FLOOR_PASSWORD)
    if not minimum <= len(password) <= MAX_PASSWORD:
        raise ValueError(f"password must be {minimum} to {MAX_PASSWORD} characters")
    return password


class UsersService:
    """Everything about users, sign-in and tokens."""

    def __init__(self, session: Session, settings: AuthSettings | None = None, actor: Actor | None = None):
        """Use the caller's session; ``settings`` set session length and the lockout rule; changes are audited as
        ``actor`` (the system, unless the caller says who)."""
        self.session = session
        self.settings = settings or AuthSettings()
        self.actor = actor or Actor.system("app")

    # Users

    def count(self, *, role: Role | None = None, active_only: bool = False) -> int:
        """How many users there are (of one role, or active only)."""
        query = select(func.count()).select_from(UserRow)
        if role:
            query = query.where(UserRow.role == role)
        if active_only:
            query = query.where(UserRow.active.is_(True))
        return self.session.scalar(query) or 0

    def list(self) -> list[User]:
        """Every user, by username."""
        return [to_user(row) for row in self.session.scalars(select(UserRow).order_by(UserRow.username))]

    def get(self, user_id: int) -> User | None:
        """One user, or None."""
        row = self.session.get(UserRow, user_id)
        return to_user(row) if row else None

    def by_username(self, username: str) -> User | None:
        """The user with ``username`` (any case), or None."""
        row = self.row_named(username)
        return to_user(row) if row else None

    def row_named(self, username: str) -> UserRow | None:
        """The user row with ``username`` (any case), or None."""
        return self.session.scalar(select(UserRow).where(UserRow.username == username.strip().lower()))

    def create(self, username: str, password: str, role: Role = "staff") -> User:
        """Add a user; ValueError when the name is taken or invalid, or the password too short."""
        name = check_username(username)
        if self.row_named(name):
            raise ValueError(f"username {name!r} is taken")
        row = UserRow(username=name, password_hash=passwords.hash_password(check_password(password, self.settings.min_password_length)), role=role,
                      active=True)
        self.session.add(row)
        try:
            self.session.flush()
        except IntegrityError:  # another request made the same name since the check above
            self.session.rollback()
            raise ValueError(f"username {name!r} is taken") from None
        record(self.session, self.actor, "user", row.id, "added", name, diff({}, snapshot(row, AUDITED)))
        self.session.commit()
        log.info("users.created", user=name, role=role)
        return to_user(row)

    def take_over(self, user_id: int, username: str, password: str) -> User:
        """Turn a disabled account into an active admin with a new name and password, so whoever sets the app up
        again inherits everything that account owns. Ends its sessions and revokes its tokens; ValueError when the
        name belongs to another account or the password is too short."""
        row = self.required(user_id)
        name = check_username(username)
        other = self.row_named(name)
        if other is not None and other.id != row.id:
            raise ValueError(f"username {name!r} is taken")
        before = snapshot(row, AUDITED)
        old_name = row.username
        row.username = name
        row.password_hash = passwords.hash_password(check_password(password, self.settings.min_password_length))
        row.role = "admin"
        row.active = True
        self.end_sessions(row.id)
        self.revoke_all_tokens(row.id)
        self.session.execute(delete(LoginFailureRow).where(LoginFailureRow.username.in_({old_name, name})))
        try:
            self.session.flush()
        except IntegrityError:
            self.session.rollback()
            raise ValueError(f"username {name!r} is taken") from None
        record(self.session, self.actor, "user", row.id, "taken_over", name, diff(before, snapshot(row, AUDITED)))
        self.session.commit()
        log.info("users.taken_over", user=name, was=old_name)
        return to_user(row)

    def revoke_all_tokens(self, user_id: int | None = None) -> int:
        """Revoke every live API token (of one user, or everyone's); returns how many. The caller commits."""
        query = select(ApiTokenRow).where(ApiTokenRow.revoked_at.is_(None))
        if user_id is not None:
            query = query.where(ApiTokenRow.user_id == user_id)
        rows = list(self.session.scalars(query))
        for row in rows:
            row.revoked_at = utc_now()
        return len(rows)

    def update(self, user_id: int, *, role: Role | None = None, active: bool | None = None) -> User:
        """Change a user's role or active flag. The last active admin can't be demoted or deactivated."""
        row = self.required(user_id)
        losing_admin = row.role == "admin" and row.active and (role == "staff" or active is False)
        if losing_admin and self.count(role="admin", active_only=True) <= 1:
            raise ValueError("this is the last active admin: make another admin first")
        before = snapshot(row, AUDITED)
        if role is not None:
            row.role = role
        if active is not None:
            row.active = active
            if not active:
                self.end_sessions(row.id)
        changes = diff(before, snapshot(row, AUDITED))
        if changes:
            record(self.session, self.actor, "user", row.id, "changed", row.username, changes)
        self.session.commit()
        log.info("users.updated", user=row.username, role=row.role, active=row.active)
        return to_user(row)

    def set_password(self, user_id: int, password: str, *, keep_session: str | None = None,
                     action: str = "password_reset") -> None:
        """Set a new password, end every other session, and clear the username's lockout. Audited as ``action``
        with no values."""
        row = self.required(user_id)
        row.password_hash = passwords.hash_password(check_password(password, self.settings.min_password_length))
        self.end_sessions(row.id, keep=keep_session)
        record(self.session, self.actor, "user", row.id, action, row.username)
        self.session.execute(delete(LoginFailureRow).where(LoginFailureRow.username == row.username))
        self.session.commit()
        log.info("users.password_set", user=row.username)

    def change_password(self, user_id: int, current: str, new: str, *, keep_session: str | None = None) -> None:
        """The signed-in user's own change: the current password must match."""
        if not passwords.verify_password(current, self.required(user_id).password_hash):
            raise ValueError("the current password is wrong")
        self.set_password(user_id, new, keep_session=keep_session, action="password_changed")

    def required(self, user_id: int) -> UserRow:
        """The user row, or LookupError."""
        row = self.session.get(UserRow, user_id)
        if row is None:
            raise LookupError("No such user")
        return row

    # Sign-in

    def authenticate(self, username: str, password: str) -> User:
        """The active user with these credentials, or LoginFailed. Failures count toward the lockout."""
        name = username.strip().lower()
        window = utc_now(-timedelta(minutes=self.settings.lockout_minutes))
        failures = self.session.scalar(select(func.count()).select_from(LoginFailureRow)
                                       .where(LoginFailureRow.username == name, LoginFailureRow.at >= window)) or 0
        row = self.row_named(name)
        matched = passwords.verify_password(password, row.password_hash if row else passwords.dummy_hash())
        if failures >= self.settings.lockout_attempts:
            log.warning("users.locked_out", user=name, failures=failures)
            raise LoginFailed
        if not (matched and row and row.active):
            self.session.add(LoginFailureRow(username=name[:64]))
            self.session.commit()
            log.info("users.login_failed", user=name)
            raise LoginFailed
        self.session.execute(delete(LoginFailureRow).where(LoginFailureRow.username == name))
        self.session.commit()
        return to_user(row)

    def start_session(self, user_id: int) -> tuple[str, datetime]:
        """A new session for the user: returns the token (shown once) and when it expires."""
        token = f"ses_{secrets.token_urlsafe(32)}"
        expires = datetime.now(UTC) + timedelta(days=self.settings.session_days)
        self.session.add(SessionRow(token_hash=digest(token), user_id=user_id,
                                    expires_at=expires.strftime("%Y-%m-%dT%H:%M:%SZ")))
        self.session.commit()
        return token, expires

    def end_session(self, token: str) -> None:
        """Sign one session out."""
        self.session.execute(delete(SessionRow).where(SessionRow.token_hash == digest(token)))
        self.session.commit()

    def end_sessions(self, user_id: int, *, keep: str | None = None) -> None:
        """Sign the user out everywhere (except the session ``keep``); the caller commits."""
        query = delete(SessionRow).where(SessionRow.user_id == user_id)
        if keep:
            query = query.where(SessionRow.token_hash != digest(keep))
        self.session.execute(query)

    def user_for(self, token: str) -> User | None:
        """The active user a session or API token belongs to, or None (unknown, expired, revoked, inactive)."""
        now = utc_now()
        if token.startswith("ses_"):
            row = self.session.scalar(select(UserRow).join(SessionRow, SessionRow.user_id == UserRow.id)
                                      .where(SessionRow.token_hash == digest(token), SessionRow.expires_at > now,
                                             UserRow.active.is_(True)))
            return to_user(row) if row else None
        if token.startswith("tok_"):
            api_token = self.session.scalar(select(ApiTokenRow).where(ApiTokenRow.token_hash == digest(token),
                                                                      ApiTokenRow.revoked_at.is_(None)))
            row = self.session.get(UserRow, api_token.user_id) if api_token else None
            if not (api_token and row and row.active):
                return None
            if (api_token.last_used_at or "") < utc_now(-timedelta(minutes=5)):  # don't write on every request
                api_token.last_used_at = now
                self.session.commit()
            return to_user(row)
        return None

    # Personal API tokens

    def create_token(self, user_id: int, name: str) -> tuple[str, ApiToken]:
        """A new personal API token: returns the token (shown once) and its listing."""
        label = name.strip()
        if not 1 <= len(label) <= 64:
            raise ValueError("token name must be 1 to 64 characters")
        token = f"tok_{secrets.token_urlsafe(32)}"
        owner = self.required(user_id)
        row = ApiTokenRow(token_hash=digest(token), prefix=token[:12], name=label, user_id=owner.id)
        self.session.add(row)
        self.session.flush()
        record(self.session, self.actor, "token", row.id, "added", f"{label} ({owner.username})",
               {"name": {"old": None, "new": label}, "owner": {"old": None, "new": owner.username}})
        self.session.commit()
        log.info("users.token_created", user_id=user_id, prefix=row.prefix)
        return token, to_token(row)

    def tokens(self, user_id: int) -> list[ApiToken]:
        """The user's tokens, newest first, revoked ones included."""
        rows = self.session.scalars(select(ApiTokenRow).where(ApiTokenRow.user_id == user_id)
                                    .order_by(ApiTokenRow.id.desc()))
        return [to_token(row) for row in rows]

    def revoke_token(self, user_id: int, token_id: int) -> ApiToken:
        """Revoke one of the user's tokens; LookupError when it isn't theirs."""
        row = self.session.get(ApiTokenRow, token_id)
        if row is None or row.user_id != user_id:
            raise LookupError("No such token")
        if row.revoked_at is None:
            row.revoked_at = utc_now()
            owner = self.required(row.user_id).username
            record(self.session, self.actor, "token", row.id, "revoked", f"{row.name} ({owner})",
                   {"revoked_at": {"old": None, "new": row.revoked_at}})
            self.session.commit()
            log.info("users.token_revoked", user_id=user_id, prefix=row.prefix)
        return to_token(row)
