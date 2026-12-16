"""Users, passwords, sessions, API tokens, the lockout rule and ``homelab_kit users``."""

from __future__ import annotations

import io
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from homelab_kit.core import cli
from homelab_kit.core.config import AppConfig, AuthSettings, load_config
from homelab_kit.core.lifecycle import App
from homelab_kit.features.users import passwords
from homelab_kit.features.users.models import ApiTokenRow, SessionRow
from homelab_kit.features.users.service import LoginFailed, UsersService

PASSWORD = "correct horse battery"


@pytest.fixture
def users(session: Session) -> UsersService:
    """A UsersService with a short lockout rule (3 tries)."""
    return UsersService(session, AuthSettings(lockout_attempts=3, lockout_minutes=15))


def test_passwords_hash_at_the_real_cost_and_verify(monkeypatch: pytest.MonkeyPatch) -> None:
    """At the production cost a hash verifies, salts differ, and malformed or wrong input is just False."""
    monkeypatch.setattr(passwords, "COST", (17, 8, 1))
    stored = passwords.hash_password(PASSWORD)
    assert stored.startswith("scrypt$17$8$1$")
    assert stored != passwords.hash_password(PASSWORD)
    assert passwords.verify_password(PASSWORD, stored)
    assert not passwords.verify_password("wrong password!", stored)
    assert not passwords.verify_password(PASSWORD, passwords.dummy_hash())
    for broken in ("", "plain", "bcrypt$1$2$3$4$5", "scrypt$x$8$1$AA==$AA=="):
        assert not passwords.verify_password(PASSWORD, broken)


def test_create_checks_names_and_passwords(users: UsersService) -> None:
    """Usernames are lowercased and unique; short passwords and odd names are refused."""
    alice = users.create("Alice", PASSWORD, "admin")
    assert (alice.username, alice.role, alice.active) == ("alice", "admin", True)
    assert users.by_username("ALICE") == alice
    for name, password in (("alice", PASSWORD), ("a", PASSWORD), ("has space", PASSWORD), ("bob", "7 chars")):
        with pytest.raises(ValueError):
            users.create(name, password)
    assert users.count() == 1


def test_a_name_taken_by_a_racing_request_is_a_value_error(users: UsersService,
                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    """Two requests that both pass the name check: the second one's insert fails as "taken" (422), not a 500."""
    users.create("ada", PASSWORD)
    monkeypatch.setattr(users, "row_named", lambda _name: None)  # as if the other insert landed after our check
    with pytest.raises(ValueError, match="taken"):
        users.create("ada", PASSWORD)
    assert users.count() == 1


def test_sign_in_and_the_lockout_rule(users: UsersService) -> None:
    """Wrong passwords, unknown names and inactive users fail alike; 3 failures lock the name even with the right
    password; an admin's password reset lifts it."""
    alice = users.create("alice", PASSWORD, "admin")
    users.create("bob", PASSWORD)
    assert users.authenticate(" Alice ", PASSWORD) == alice
    with pytest.raises(LoginFailed):
        users.authenticate("nobody", PASSWORD)
    for _ in range(3):
        with pytest.raises(LoginFailed):
            users.authenticate("alice", "wrong password")
    with pytest.raises(LoginFailed):
        users.authenticate("alice", PASSWORD)
    assert users.authenticate("bob", PASSWORD).username == "bob"  # one name's lockout doesn't touch another
    users.set_password(alice.id, "a brand new password")
    assert users.authenticate("alice", "a brand new password") == alice

    bob = users.by_username("bob")
    users.update(bob.id, active=False)
    with pytest.raises(LoginFailed):
        users.authenticate("bob", PASSWORD)


def test_sessions_expire_end_and_never_store_the_token(users: UsersService, session: Session) -> None:
    """A session token finds its user until it expires, is ended, or the user is deactivated or changes password."""
    alice = users.create("alice", PASSWORD, "admin")
    bob = users.create("bob", PASSWORD)
    token, _expires = users.start_session(bob.id)
    assert token.startswith("ses_") and users.user_for(token) == bob
    assert session.scalar(select(SessionRow.token_hash)) != token
    assert users.user_for("ses_made-up") is None and users.user_for("anything") is None

    users.end_session(token)
    assert users.user_for(token) is None

    token, _ = users.start_session(bob.id)
    session.execute(update(SessionRow).values(expires_at="2000-01-01T00:00:00Z"))
    session.commit()
    assert users.user_for(token) is None

    token, _ = users.start_session(bob.id)
    users.update(bob.id, active=False)
    assert users.user_for(token) is None
    users.update(bob.id, active=True)
    assert users.user_for(token) is None  # reactivating doesn't bring old sessions back

    here, _ = users.start_session(alice.id)
    elsewhere, _ = users.start_session(alice.id)
    with pytest.raises(ValueError):
        users.change_password(alice.id, "not the password", "another long password", keep_session=here)
    users.change_password(alice.id, PASSWORD, "another long password", keep_session=here)
    assert users.user_for(here) == alice
    assert users.user_for(elsewhere) is None


def test_api_tokens(users: UsersService, session: Session) -> None:
    """A token signs its user in until revoked; it's stored hashed; only its owner can revoke it."""
    alice = users.create("alice", PASSWORD, "admin")
    bob = users.create("bob", PASSWORD)
    token, info = users.create_token(bob.id, "laptop cli")
    assert token.startswith("tok_") and token.startswith(info.prefix) and len(info.prefix) == 12
    assert token not in {row.token_hash for row in session.scalars(select(ApiTokenRow))}
    assert users.user_for(token) == bob
    assert users.tokens(bob.id)[0].last_used_at is not None
    with pytest.raises(LookupError):
        users.revoke_token(alice.id, info.id)
    with pytest.raises(ValueError):
        users.create_token(bob.id, " ")
    assert users.revoke_token(bob.id, info.id).revoked_at is not None
    assert users.user_for(token) is None

    token, _ = users.create_token(bob.id, "script")
    users.update(bob.id, active=False)
    assert users.user_for(token) is None


def test_the_last_admin_stays(users: UsersService) -> None:
    """The last active admin can be neither demoted nor deactivated; with a second admin, either can."""
    alice = users.create("alice", PASSWORD, "admin")
    for change in ({"role": "staff"}, {"active": False}):
        with pytest.raises(ValueError, match="last active admin"):
            users.update(alice.id, **change)
    carol = users.create("carol", PASSWORD, "admin")
    assert users.update(alice.id, role="staff").role == "staff"
    with pytest.raises(ValueError):
        users.update(carol.id, active=False)
    with pytest.raises(LookupError):
        users.update(999, active=False)


def test_the_password_minimum_is_8_raisable_but_never_lower(session: Session, tmp_path: Path,
                                                            monkeypatch: pytest.MonkeyPatch) -> None:
    """8 by default; ``[auth] min_password_length`` (or ``HOMELAB_KIT_AUTH__MIN_PASSWORD_LENGTH``) raises it; nothing
    can set it below 8. Creating, resetting and changing a password all follow the same rule."""
    default = UsersService(session)
    dora = default.create("dora", "8 chars!")
    with pytest.raises(ValueError, match="8 to 256"):
        default.create("ed", "7 chars")
    with pytest.raises(ValueError, match="8 to 256"):
        default.set_password(dora.id, "7 chars")
    with pytest.raises(ValueError, match="8 to 256"):
        default.change_password(dora.id, "8 chars!", "7 chars")
    with pytest.raises(ValueError, match="12 to 256"):
        UsersService(session, AuthSettings(min_password_length=12)).create("fay", "eleven char")
    with pytest.raises(ValueError):
        AuthSettings(min_password_length=7)
    for folder in ("content", "packages"):
        (tmp_path / folder).mkdir(exist_ok=True)
    assert load_config(tmp_path, use_local=False).auth.min_password_length == 8
    monkeypatch.setenv("HOMELAB_KIT_AUTH__MIN_PASSWORD_LENGTH", "10")
    assert load_config(tmp_path, use_local=False).auth.min_password_length == 10
    monkeypatch.setenv("HOMELAB_KIT_AUTH__MIN_PASSWORD_LENGTH", "6")
    with pytest.raises(ValueError):
        load_config(tmp_path, use_local=False)


def test_the_removed_api_key_fails_with_directions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An old ``api_key`` setting or ``HOMELAB_KIT_API_KEY`` stops startup and says what replaced it."""
    with pytest.raises(ValueError, match="users create-admin"):
        load_config(tmp_path, use_local=False, api_key="secret")
    monkeypatch.setenv("HOMELAB_KIT_API_KEY", "secret")
    with pytest.raises(ValueError, match="personal API token"):
        load_config(tmp_path, use_local=False)


@contextmanager
def load_app_session(cfg: AppConfig) -> Iterator[Session]:
    """A session on ``cfg``'s database, outside any running app."""
    from homelab_kit.core.db import make_engine

    engine = make_engine(cfg.db_url)
    try:
        with App(cfg=cfg, engine=engine).session() as session:
            yield session
    finally:
        engine.dispose()


def test_cli_users(cfg: AppConfig, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """``homelab_kit users``: the first admin from stdin, a staff user, list, set-password, deactivate and refusals."""
    monkeypatch.setenv("HOMELAB_KIT_ROOT", str(cfg.paths.root))
    monkeypatch.setenv("HOMELAB_KIT_USE_LOCAL_CONFIG", "false")

    def run(*argv: str, stdin: str = "") -> int:
        """Run ``homelab_kit`` with ``stdin`` as its input."""
        monkeypatch.setattr("sys.stdin", io.StringIO(stdin))
        return cli.main(list(argv))

    assert run("users", "create-admin", "Alice", "--password-stdin", stdin=PASSWORD + "\n") == 0
    assert run("users", "create", "bob", "--password-stdin", stdin="short\n") == 1
    assert "8 to 256" in capsys.readouterr().out
    assert run("users", "create", "bob", "--password-stdin", stdin=PASSWORD + "\n") == 0
    assert run("users", "deactivate", "alice") == 1
    assert "last active admin" in capsys.readouterr().out
    assert run("users", "set-password", "bob", "--password-stdin", stdin="a brand new password\n") == 0
    assert run("users", "deactivate", "bob") == 0
    assert run("users", "set-password", "nobody", "--password-stdin", stdin=PASSWORD + "\n") == 1
    capsys.readouterr()
    assert run("users", "list") == 0
    out = capsys.readouterr().out
    assert "alice" in out and "admin" in out and "bob" in out and "(deactivated)" in out


async def test_users_tables_exist_on_this_database(app: App) -> None:
    """Migration 0002 made the four tables here (SQLite by default, Postgres with --postgres)."""
    with app.session() as session:
        for table in ("users", "sessions", "api_tokens", "login_failures"):
            assert session.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar() == 0
