# audit

Who changed what, and when. Services record their own changes, in the same transaction as the change, so an edit
made through the API, a `homelab_kit` command or a job is recorded the same way. Admins see the whole log at `#/audit`
(`GET /api/audit`); a record's page shows its own history (notes: `GET /api/notes/{id}/history`).

## Folder contents

- [models.py](models.py) - `AuditRow`, the `audit_log` table (migration `0004`): when, who (`actor_id`,
  `actor_name`, `via`), what (`entity`, `entity_id`, `action`, `label`) and `changes` (JSON).
- [service.py](service.py) - `record` (add an entry to the caller's transaction), `snapshot` and `diff` (old and new
  values of the fields that changed), and `AuditService.page` (newest first, filtered, for one record or all).
- [routes.py](routes.py) - `GET /api/audit` (admins): `?entity=&entity_id=`, `sort=at|actor|entity|action`, `q=`.

## Record a change

Give the service an `Actor` (`homelab_kit.core.actor`) and record before you commit:

```python
class ThingsService:
    def __init__(self, session: Session, actor: Actor | None = None):
        self.session, self.actor = session, actor or Actor.system("app")

    def rename(self, thing_id: int, name: str) -> Thing:
        row = self.session.get(ThingRow, thing_id)
        before = snapshot(row, ("name",))
        row.name = name
        record(self.session, self.actor, "thing", row.id, "changed", row.name, diff(before, snapshot(row, ("name",))))
        self.session.commit()       # the change and its entry are saved together, or neither is
```

- A route passes `actor: Actor = CURRENT_ACTOR` (`features/users/auth.py`): the signed-in user, `via` "web" (the
  cookie), "app" (a bearer session) or "token tok_…" (a personal token's public prefix).
- A command passes `Actor.system("cli")`, a job `Actor.system("job <kind>")`. No actor means the system.
- Record only real changes: an edit that changes nothing, or is refused, leaves no entry.

## Rules

- **Never a secret.** `record` refuses any field named like a password, token, secret, hash or key. A password
  change is recorded with no values at all.
- The app never edits or deletes entries. History outlives its record: a deleted note's entries stay.
- Sign-ins and failed sign-ins are only logged (`homelab_kit.users`), not audited.
- What's recorded today: notes added, changed and deleted; users added, role and active changes, password resets
  and changes; personal tokens made and revoked.
