"""``/api/audit``: the whole audit log, for admins. A record's own history is served by its feature (for example
``/api/notes/{id}/history``), which decides who may see it."""

from __future__ import annotations

from fastapi import APIRouter, Query
from sqlalchemy.orm import Session

from homelab_kit.core.paging import PAGE_QUERY, Page, PageQuery
from homelab_kit.core.web import DATABASE
from homelab_kit.features.audit.service import AuditService, Entry
from homelab_kit.features.users.auth import ADMIN

router = APIRouter(prefix="/api/audit", tags=["audit"], dependencies=[ADMIN])


@router.get("")
def list_entries(query: PageQuery = PAGE_QUERY, entity: str | None = Query(None, max_length=32),
                 entity_id: str | None = Query(None, max_length=64),
                 session: Session = DATABASE) -> Page[Entry]:
    """One page of the log, newest first: ``sort=at|actor|entity|action`` (``-`` for descending), ``q=`` searches
    labels, names, entities and actions; ``entity=note&entity_id=4`` narrows it to one record."""
    return AuditService(session).page(query, entity=entity, entity_id=entity_id)
