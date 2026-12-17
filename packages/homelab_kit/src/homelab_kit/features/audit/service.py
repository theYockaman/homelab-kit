"""Write and read the audit log. No FastAPI.

A service that changes data records the change itself, before it commits, so the change and its entry are one
transaction (both saved, or neither) whether the API, a command or a job made it::

    before = snapshot(row, FIELDS)
    row.title = "New"
    record(self.session, self.actor, "note", row.id, "changed", row.title, diff(before, snapshot(row, FIELDS)))
    self.session.commit()

Entries keep old and new values of the fields that changed, so never pass a secret: ``record`` refuses any field
whose name looks like one (password, token, secret, hash, key), and a password change is recorded with no values.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from homelab_kit.core.actor import Actor
from homelab_kit.core.paging import Page, PageQuery, paginate
from homelab_kit.features.audit.models import AuditRow

SECRET = re.compile(r"password|token|secret|hash|key", re.IGNORECASE)
SORTS = {"at": AuditRow.id, "actor": AuditRow.actor_name, "entity": AuditRow.entity, "action": AuditRow.action}
SEARCH = (AuditRow.label, AuditRow.actor_name, AuditRow.entity, AuditRow.action)

Changes = dict[str, dict[str, Any]]


class Entry(BaseModel):
    """One audit entry as the API shows it. ``changes`` maps a field to ``{"old": ..., "new": ...}``."""

    id: int
    at: str
    actor_id: int | None
    actor_name: str
    via: str
    entity: str
    entity_id: str
    action: str
    label: str
    changes: Changes


def to_entry(row: AuditRow) -> Entry:
    """The API's view of an audit row."""
    return Entry.model_validate(row, from_attributes=True)


def snapshot(obj: object, fields: Iterable[str]) -> dict[str, Any]:
    """The values of ``fields`` on ``obj``, to compare before and after a change."""
    return {name: getattr(obj, name) for name in fields}


def diff(before: Mapping[str, Any], after: Mapping[str, Any]) -> Changes:
    """``{field: {"old": ..., "new": ...}}`` for each field whose value differs (a missing side is None)."""
    return {name: {"old": before.get(name), "new": after.get(name)}
            for name in sorted(set(before) | set(after)) if before.get(name) != after.get(name)}


def record(session: Session, actor: Actor, entity: str, entity_id: object, action: str, label: str = "",
           changes: Changes | None = None) -> None:
    """Add an entry to the caller's transaction (the caller commits). ValueError for a field that looks secret."""
    changes = changes or {}
    secret = sorted(name for name in changes if SECRET.search(name))
    if secret:
        raise ValueError(f"the audit log never stores secrets: drop {', '.join(secret)}")
    session.add(AuditRow(actor_id=actor.user_id, actor_name=actor.name, via=actor.via, entity=entity,
                         entity_id=str(entity_id), action=action, label=label[:200], changes=changes))


class AuditService:
    """Read the audit log, newest first."""

    def __init__(self, session: Session):
        """Use the caller's session."""
        self.session = session

    def page(self, query: PageQuery, *, entity: str | None = None, entity_id: object = None) -> Page[Entry]:
        """One page of entries, for one entity type (and one record of it) or all; filtered and sorted."""
        rows = select(AuditRow)
        if entity:
            rows = rows.where(AuditRow.entity == entity)
        if entity_id is not None:
            rows = rows.where(AuditRow.entity_id == str(entity_id))
        return paginate(self.session, rows, query, to_entry, sorts=SORTS, search=SEARCH, default_sort="-at")
