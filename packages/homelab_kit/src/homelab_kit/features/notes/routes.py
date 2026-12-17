"""REST routes for notes under ``/api/notes``. Adding one notifies every other active user (the notifications
feature's example); every add, edit and delete is in the audit log, and ``/{id}/history`` shows a note's own."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from homelab_kit.core.actor import Actor
from homelab_kit.core.paging import PAGE_QUERY, Page, PageQuery
from homelab_kit.core.web import DATABASE
from homelab_kit.features.audit.service import AuditService, Entry
from homelab_kit.features.notes.service import Note, NoteChange, NoteIn, NotesService
from homelab_kit.features.notifications.routes import service as notifications_service
from homelab_kit.features.notifications.service import NotificationsService
from homelab_kit.features.users.auth import CURRENT_ACTOR, CURRENT_USER
from homelab_kit.features.users.service import User

router = APIRouter(prefix="/api/notes", tags=["notes"], dependencies=[CURRENT_USER])


def service(session: Session = DATABASE, actor: Actor = CURRENT_ACTOR) -> NotesService:
    """A NotesService on this request's own session, acting as the signed-in user."""
    return NotesService(session, actor)


@router.get("")
def list_notes(query: PageQuery = PAGE_QUERY, notes: NotesService = Depends(service)) -> Page[Note]:
    """One page of notes: ``?limit=&offset=``, ``sort=title|-title|created_at|-created_at`` (default newest
    first) and ``q=`` to search titles and bodies."""
    return notes.page(query)


@router.post("", status_code=201)
def add_note(note: NoteIn, notes: NotesService = Depends(service), user: User = CURRENT_USER,
             notifications: NotificationsService = Depends(notifications_service)) -> Note:
    """Add a note, and tell everyone else."""
    try:
        added = notes.add(note)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    notifications.notify(notifications.others(user.id), "note.added", f"{user.username} added a note",
                         added.title, link=f"#/notes/{added.id}")
    return added


@router.get("/{note_id}")
def get_note(note_id: int, notes: NotesService = Depends(service)) -> Note:
    """One note."""
    found = notes.get(note_id)
    if found is None:
        raise HTTPException(status_code=404, detail="No such note")
    return found


@router.patch("/{note_id}")
def update_note(note_id: int, change: NoteChange, notes: NotesService = Depends(service)) -> Note:
    """Edit a note's title or body (send only what changes)."""
    try:
        updated = notes.update(note_id, change)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail="No such note")
    return updated


@router.get("/{note_id}/history")
def note_history(note_id: int, query: PageQuery = PAGE_QUERY, session: Session = DATABASE) -> Page[Entry]:
    """Who added, edited or deleted this note, newest first (kept after the note is deleted)."""
    return AuditService(session).page(query, entity="note", entity_id=note_id)


@router.delete("/{note_id}", status_code=204)
def delete_note(note_id: int, notes: NotesService = Depends(service)) -> None:
    """Delete a note."""
    if not notes.delete(note_id):
        raise HTTPException(status_code=404, detail="No such note")
