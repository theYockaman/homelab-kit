"""The notes feature through its service and job."""

from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from homelab_kit.core.lifecycle import App
from homelab_kit.features.notes.service import NoteIn, NotesService


async def test_service_round_trip(session: Session) -> None:
    """Add, list, get and delete."""
    notes = NotesService(session)
    first = notes.add(NoteIn(title=" One ", body="b"))
    notes.add(NoteIn(title="Two"))
    assert first.title == "One"
    assert [n.title for n in notes.list()] == ["Two", "One"]
    assert notes.get(first.id) == first
    assert notes.delete(first.id) and not notes.delete(first.id)


async def test_empty_title_rejected(session: Session) -> None:
    """A blank title is refused."""
    with pytest.raises(ValueError):
        NotesService(session).add(NoteIn(title="  "))


async def test_count_job(app: App, session: Session) -> None:
    """The job, on its own session, counts the notes the service wrote."""
    NotesService(session).add(NoteIn(title="Counted"))
    assert await app.jobs.run("notes.count") == 1
