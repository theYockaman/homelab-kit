"""Server-side paging, sorting and filtering for any list the web UI's table shows.

A route takes ``query: PageQuery = PAGE_QUERY`` (``?limit=&offset=&sort=&q=``); the service runs ``paginate`` on a
select with the columns it allows sorting by and searching in, and returns ``Page[Model]``::

    def page(self, query: PageQuery) -> Page[Note]:
        return paginate(self.session, select(NoteRow), query, to_note,
                        sorts={"title": NoteRow.title, "created_at": NoteRow.id}, search=[NoteRow.title, NoteRow.body])

``sort`` is a column name, ``-name`` for descending; anything not in ``sorts`` is a 422, so callers can't sort by a
column nobody meant to expose. ``q`` matches any search column, case-insensitively, as plain text (``%`` and ``_``
are not wildcards). Rows with equal sort values keep a stable order by primary key, so pages never repeat or skip.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any, Generic, TypeVar

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

T = TypeVar("T")
MAX_LIMIT = 200


class PageQuery(BaseModel):
    """What the caller asked for: a slice, an order and a search."""

    limit: int = 25
    offset: int = 0
    sort: str | None = None
    q: str = ""


class Page(BaseModel, Generic[T]):
    """One page of results, and how many there are in all (with the search applied)."""

    items: list[T]
    total: int
    limit: int
    offset: int
    sort: str | None
    q: str


def page_query(limit: int = Query(25, ge=1, le=MAX_LIMIT), offset: int = Query(0, ge=0),
               sort: str | None = Query(None, max_length=64), q: str = Query("", max_length=200)) -> PageQuery:
    """Read ``?limit=&offset=&sort=&q=`` from the request."""
    return PageQuery(limit=limit, offset=offset, sort=sort or None, q=q.strip())


PAGE_QUERY = Depends(page_query)


def escape_like(text: str) -> str:
    """``text`` with LIKE's wildcards escaped (with backslash), so it matches literally."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def order(sort: str | None, sorts: Mapping[str, ColumnElement[Any] | Any], default: str | None) -> tuple[str | None, Any]:
    """The sort that applies and its ORDER BY clause; 422 for a column not in ``sorts``."""
    chosen = sort or default
    if chosen is None:
        return None, None
    name = chosen.removeprefix("-")
    if name not in sorts:
        allowed = ", ".join(sorted(sorts)) or "nothing"
        raise HTTPException(status_code=422, detail=f"can't sort by {name!r}: choose from {allowed}")
    column = sorts[name]
    return chosen, column.desc() if chosen.startswith("-") else column.asc()


def paginate(session: Session, query: Select[Any], page: PageQuery, convert: Callable[[Any], T], *,
             sorts: Mapping[str, Any], search: Sequence[Any] = (), default_sort: str | None = None,
             tiebreak: Any = None) -> Page[T]:
    """Run ``query`` (a select of one entity) as one page: filtered by ``page.q`` over ``search``, sorted, sliced.

    ``tiebreak`` (default: the entity's primary key) orders rows with equal sort values. ``convert`` turns each row
    into what the API returns.
    """
    if page.q and search:
        pattern = f"%{escape_like(page.q)}%"
        query = query.where(or_(*(column.ilike(pattern, escape="\\") for column in search)))
    total = session.scalar(select(func.count()).select_from(query.order_by(None).subquery())) or 0
    applied, clause = order(page.sort, sorts, default_sort)
    if tiebreak is None:
        entity = query.column_descriptions[0]["entity"]
        tiebreak = entity.__mapper__.primary_key[0]
    if clause is not None:
        query = query.order_by(clause)
    descending = bool(applied and applied.startswith("-"))
    query = query.order_by(tiebreak.desc() if descending else tiebreak.asc())
    rows = session.scalars(query.limit(min(page.limit, MAX_LIMIT)).offset(page.offset))
    return Page[T](items=[convert(row) for row in rows], total=total, limit=page.limit, offset=page.offset,
                   sort=applied, q=page.q)
