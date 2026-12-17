"""The audit log: one correct entry per change, in the same transaction, with no secrets, from any caller."""

from __future__ import annotations

import asyncio
import io
import json

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from homelab_kit.core import cli
from homelab_kit.core.actor import Actor
from homelab_kit.core.config import AppConfig
from homelab_kit.core.lifecycle import App, shutdown, startup
from homelab_kit.core.paging import PageQuery
from homelab_kit.features.audit.models import AuditRow
from homelab_kit.features.audit.service import AuditService, Entry, diff, record
from homelab_kit.features.notes.models import NoteRow
from homelab_kit.features.notes.service import NoteChange, NoteIn, NotesService
from homelab_kit.features.users.service import UsersService

PASSWORD = "correct horse battery"
ADA = Actor(user_id=7, name="ada", via="web")


def entries(session: Session, **where: object) -> list[Entry]:
    """Every entry (for one entity and id, if given), oldest first."""
    page = AuditService(session).page(PageQuery(limit=200, sort="at"), **where)  # type: ignore[arg-type]
    return page.items


def test_add_edit_and_delete_each_leave_one_correct_entry(session: Session) -> None:
    """The done criterion of #9: who, what, which fields with old and new values, and when."""
    notes = NotesService(session, ADA)
    note = notes.add(NoteIn(title=" Milk ", body="2 litres"))
    notes.update(note.id, NoteChange(title="Oat milk"))
    notes.delete(note.id)

    added, changed, deleted = entries(session, entity="note", entity_id=note.id)
    for entry in (added, changed, deleted):
        assert (entry.actor_id, entry.actor_name, entry.via, entry.entity, entry.entity_id) == (7, "ada", "web",
                                                                                                "note", str(note.id))
        assert entry.at.endswith("Z")
    assert (added.action, added.label) == ("added", "Milk")
    assert added.changes == {"title": {"old": None, "new": "Milk"}, "body": {"old": None, "new": "2 litres"}}
    assert (changed.action, changed.label) == ("changed", "Oat milk")
    assert changed.changes == {"title": {"old": "Milk", "new": "Oat milk"}}  # body didn't change
    assert (deleted.action, deleted.label) == ("deleted", "Oat milk")
    assert deleted.changes == {"title": {"old": "Oat milk", "new": None}, "body": {"old": "2 litres", "new": None}}
    assert len(entries(session)) == 3


def test_no_change_and_refused_changes_leave_no_entry(session: Session) -> None:
    """An edit that changes nothing, a blank title, a missing note: nothing is recorded."""
    notes = NotesService(session, ADA)
    note = notes.add(NoteIn(title="Same", body="b"))
    assert notes.update(note.id, NoteChange(title=" Same ", body="b")) == note
    with pytest.raises(ValueError):
        notes.update(note.id, NoteChange(title="  "))
    with pytest.raises(ValueError):
        notes.add(NoteIn(title=""))
    assert notes.update(999, NoteChange(title="x")) is None and not notes.delete(999)
    assert [e.action for e in entries(session)] == ["added"]


def test_the_change_and_its_entry_commit_together(app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    """If writing the entry fails, the change isn't saved either."""
    def broken(*_args: object, **_kwargs: object) -> None:
        """Fail like a database error would."""
        raise RuntimeError("audit write failed")

    monkeypatch.setattr("homelab_kit.features.notes.service.record", broken)
    with app.session() as session, pytest.raises(RuntimeError):
        NotesService(session, ADA).add(NoteIn(title="Lost"))
    with app.session() as session:
        assert session.scalar(select(func.count()).select_from(NoteRow)) == 0
        assert session.scalar(select(func.count()).select_from(AuditRow)) == 0


def test_secrets_are_refused_and_never_stored(session: Session) -> None:
    """``record`` refuses secret-looking fields; account actions store no password, hash or token."""
    for field in ("password", "password_hash", "token_hash", "api_key", "client_secret"):
        with pytest.raises(ValueError, match="never stores secrets"):
            record(session, ADA, "user", 1, "changed", changes={field: {"old": None, "new": "x"}})

    users = UsersService(session, actor=ADA)
    bob = users.create("bob", PASSWORD)
    users.set_password(bob.id, "a brand new password")
    users.change_password(bob.id, "a brand new password", "another long password")
    token, info = users.create_token(bob.id, "laptop")
    users.revoke_token(bob.id, info.id)
    users.revoke_token(bob.id, info.id)  # already revoked: no second entry

    stored = json.dumps([e.model_dump() for e in entries(session)])
    for secret in (PASSWORD, "a brand new password", "another long password", token, token[4:], "scrypt"):
        assert secret not in stored
    assert [(e.entity, e.action) for e in entries(session)] == [
        ("user", "added"), ("user", "password_reset"), ("user", "password_changed"), ("token", "added"),
        ("token", "revoked")]
    password_entries = entries(session)[1:3]
    assert all(e.changes == {} and e.label == "bob" for e in password_entries)


def test_account_actions(session: Session) -> None:
    """Users added, role changes and deactivations, with old and new values; tokens name their owner."""
    users = UsersService(session, actor=ADA)
    bob = users.create("Bob", PASSWORD)
    users.update(bob.id, active=False)
    users.update(bob.id, role="admin", active=True)
    users.update(bob.id, role="admin")  # no change: no entry
    _, info = users.create_token(bob.id, "script")

    added, deactivated, promoted, token = entries(session)
    assert (added.entity_id, added.label, added.changes) == (str(bob.id), "bob", {
        "username": {"old": None, "new": "bob"}, "role": {"old": None, "new": "staff"},
        "active": {"old": None, "new": True}})
    assert deactivated.changes == {"active": {"old": True, "new": False}}
    assert promoted.changes == {"role": {"old": "staff", "new": "admin"}, "active": {"old": False, "new": True}}
    assert (token.entity, token.entity_id, token.label) == ("token", str(info.id), "script (bob)")
    assert token.changes == {"name": {"old": None, "new": "script"}, "owner": {"old": None, "new": "bob"}}


def test_without_an_actor_the_system_did_it(session: Session) -> None:
    """A job or a script that doesn't say who is recorded as the system."""
    NotesService(session).add(NoteIn(title="From a job"))
    NotesService(session, Actor.system("job notes.import")).add(NoteIn(title="Imported"))
    assert [(e.actor_id, e.actor_name, e.via) for e in entries(session)] == [
        (None, "system", "app"), (None, "system", "job notes.import")]


def test_paging_filtering_and_one_records_history(session: Session) -> None:
    """Newest first by default; search over labels, names and actions; one record's history only."""
    notes = NotesService(session, ADA)
    first = notes.add(NoteIn(title="Apples"))
    second = notes.add(NoteIn(title="Bread"))
    notes.update(first.id, NoteChange(body="green"))
    service = AuditService(session)
    assert [e.label for e in service.page(PageQuery()).items] == ["Apples", "Bread", "Apples"]
    assert service.page(PageQuery(q="bread")).total == 1
    assert service.page(PageQuery(q="changed")).total == 1
    assert [e.action for e in service.page(PageQuery(), entity="note", entity_id=first.id).items] == [
        "changed", "added"]
    assert service.page(PageQuery(), entity="note", entity_id=second.id).total == 1
    assert service.page(PageQuery(), entity="user").total == 0
    assert diff({"a": 1, "b": 2}, {"a": 1, "b": 3}) == {"b": {"old": 2, "new": 3}}


def test_admin_commands_are_recorded_as_the_system_via_cli(cfg: AppConfig, monkeypatch: pytest.MonkeyPatch,
                                                            capsys: pytest.CaptureFixture[str]) -> None:
    """``homelab_kit users`` changes are in the log as "system via cli", without the password."""
    monkeypatch.setenv("HOMELAB_KIT_ROOT", str(cfg.paths.root))
    monkeypatch.setenv("HOMELAB_KIT_USE_LOCAL_CONFIG", "false")
    monkeypatch.setattr("sys.stdin", io.StringIO(PASSWORD + "\n"))
    assert cli.main(["users", "create-admin", "alice", "--password-stdin"]) == 0
    assert cli.main(["users", "deactivate", "alice"]) == 1  # the last admin: refused, so not recorded
    capsys.readouterr()

    app = asyncio.run(startup(cfg))
    try:
        with app.session() as session:
            [entry] = entries(session)
    finally:
        asyncio.run(shutdown(app))
    assert (entry.actor_name, entry.via, entry.action, entry.label) == ("system", "cli", "added", "alice")
    assert PASSWORD not in entry.model_dump_json()
