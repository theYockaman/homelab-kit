"""Server-side paging: slices, sorting with a stable tiebreak, literal search, and refused sorts."""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from sqlalchemy.orm import Session

from homelab_kit.core.paging import PageQuery, escape_like
from homelab_kit.features.notes.service import NoteIn, NotesService


@pytest.fixture
def notes(session: Session) -> NotesService:
    """Twelve notes: titles "B 00".."B 11", every third one "A ...", one body with wildcards."""
    service = NotesService(session)
    for i in range(12):
        service.add(NoteIn(title=f"{'A' if i % 3 == 0 else 'B'} {i:02d}", body="50% off_now" if i == 5 else ""))
    return service


def titles(notes: NotesService, **query: object) -> list[str]:
    """The titles on one page."""
    return [n.title for n in notes.page(PageQuery(**query)).items]


def test_pages_cover_everything_once(notes: NotesService) -> None:
    """Walking the pages in any sort sees every note exactly once, even with equal sort values."""
    for sort in ("created_at", "-created_at", "title", "-title"):
        seen = []
        for offset in range(0, 12, 5):
            seen += titles(notes, limit=5, offset=offset, sort=sort)
        assert sorted(seen) == sorted(titles(notes, limit=50)) and len(set(seen)) == 12


def test_sorting_and_defaults(notes: NotesService) -> None:
    """Newest first by default; title sorts both ways; the page reports what it applied."""
    page = notes.page(PageQuery(limit=3))
    assert (page.total, page.sort) == (12, "-created_at") and [n.title for n in page.items] == ["B 11", "B 10", "A 09"]
    assert titles(notes, limit=4, sort="title") == ["A 00", "A 03", "A 06", "A 09"]
    assert titles(notes, limit=2, sort="-title") == ["B 11", "B 10"]
    assert titles(notes, limit=5, offset=10) == ["B 01", "A 00"]
    with pytest.raises(HTTPException) as refused:
        notes.page(PageQuery(sort="body"))
    assert refused.value.status_code == 422 and "created_at, title" in str(refused.value.detail)


def test_search_is_literal_and_case_insensitive(notes: NotesService) -> None:
    """q matches titles or bodies, ignoring case; % and _ are plain characters; total counts the matches."""
    page = notes.page(PageQuery(q="a 0", sort="title"))
    assert page.total == 4 and [n.title for n in page.items] == ["A 00", "A 03", "A 06", "A 09"]
    assert titles(notes, q="50%") == ["B 05"]
    assert titles(notes, q="f_n") == ["B 05"]
    assert titles(notes, q="%") == ["B 05"] and titles(notes, q="_") == ["B 05"]
    assert notes.page(PageQuery(q="nothing like this")).total == 0
    assert escape_like(r"a%b_c\d") == r"a\%b\_c\\d"
