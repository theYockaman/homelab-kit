"""Notes logic on a database session. Routes and jobs both call this. Every add, edit and delete is audited."""

from __future__ import annotations

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from homelab_kit.core.actor import Actor
from homelab_kit.core.paging import Page, PageQuery, paginate
from homelab_kit.features.audit.service import diff, record, snapshot
from homelab_kit.features.notes.models import NoteRow

# What the notes table can sort by (newest first by default) and search in.
SORTS = {"title": NoteRow.title, "created_at": NoteRow.id}
SEARCH = (NoteRow.title, NoteRow.body)
AUDITED = ("title", "body")


class NoteIn(BaseModel):
    """What a caller sends to add a note."""

    title: str
    body: str = ""


class NoteChange(BaseModel):
    """What a caller sends to edit a note: only the fields to change."""

    title: str | None = None
    body: str | None = None


class Note(NoteIn):
    """A stored note."""

    id: int
    created_at: str


def to_note(row: NoteRow) -> Note:
    """The API's view of a stored row."""
    return Note.model_validate(row, from_attributes=True)


class NotesService:
    """Add, list, get, edit and delete notes, as ``actor`` (the system, unless the caller says who)."""

    def __init__(self, session: Session, actor: Actor | None = None):
        """Use the caller's own session on a migrated database; changes are audited as ``actor``."""
        self.session = session
        self.actor = actor or Actor.system("app")

    def add(self, note: NoteIn) -> Note:
        """Store a note and return it."""
        if not note.title.strip():
            raise ValueError("title must not be empty")
        row = NoteRow(title=note.title.strip(), body=note.body)
        self.session.add(row)
        self.session.flush()  # assigns the id the audit entry names
        record(self.session, self.actor, "note", row.id, "added", row.title, diff({}, snapshot(row, AUDITED)))
        self.session.commit()
        return to_note(row)

    def update(self, note_id: int, change: NoteChange) -> Note | None:
        """Change a note's title or body; None when there's no such note. An edit that changes nothing is not
        recorded."""
        row = self.session.get(NoteRow, note_id)
        if row is None:
            return None
        before = snapshot(row, AUDITED)
        if change.title is not None:
            if not change.title.strip():
                raise ValueError("title must not be empty")
            row.title = change.title.strip()
        if change.body is not None:
            row.body = change.body
        changes = diff(before, snapshot(row, AUDITED))
        if changes:
            record(self.session, self.actor, "note", row.id, "changed", row.title, changes)
            self.session.commit()
        return to_note(row)

    def list(self, limit: int = 50) -> list[Note]:
        """The newest notes first."""
        rows = self.session.scalars(select(NoteRow).order_by(NoteRow.id.desc()).limit(limit))
        return [to_note(row) for row in rows]

    def page(self, query: PageQuery) -> Page[Note]:
        """One page of notes, filtered and sorted as asked (newest first by default)."""
        return paginate(self.session, select(NoteRow), query, to_note, sorts=SORTS, search=SEARCH,
                        default_sort="-created_at")

    def get(self, note_id: int) -> Note | None:
        """One note, or None."""
        row = self.session.get(NoteRow, note_id)
        return to_note(row) if row else None

    def delete(self, note_id: int) -> bool:
        """Delete a note; returns whether it existed."""
        row = self.session.get(NoteRow, note_id)
        if row is None:
            return False
        record(self.session, self.actor, "note", row.id, "deleted", row.title, diff(snapshot(row, AUDITED), {}))
        self.session.delete(row)
        self.session.commit()
        return True

    def count(self) -> int:
        """How many notes there are."""
        return self.session.scalar(select(func.count()).select_from(NoteRow)) or 0
