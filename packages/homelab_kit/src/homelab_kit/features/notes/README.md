# notes

The example feature. Copy this folder to start a new one.

## Folder contents

- [models.py](models.py) - `NoteRow`, the `notes` table (created by migration `0001`).
- [service.py](service.py) - `NotesService` on a `Session`, acting as an `Actor`: add, page, list, get, update,
  delete. Every add, edit and delete is audited in the same transaction. Returns pydantic `Note`s. No FastAPI.
- [routes.py](routes.py) - `/api/notes`: `GET` (one page: `?limit=&offset=`, `sort=title|created_at` with `-` for
  descending, newest first by default, `q=` searches titles and bodies), `POST` (add, which notifies every other
  active user), `GET /{id}`, `PATCH /{id}` (edit the title or body), `DELETE /{id}`, `GET /{id}/history` (its audit
  entries, kept after a delete).
- [jobs.py](jobs.py) - `notes.count`, scheduled in `content/schedules.toml`.

## API

Any signed-in user (`CURRENT_USER`). From a terminal, with a personal API token from the web UI's Account page:

```sh
curl -X POST http://127.0.0.1:8150/api/notes -H "Authorization: Bearer $HOMELAB_KIT_TOKEN" \
  -H 'Content-Type: application/json' -d '{"title":"Hi","body":"First"}'
curl -H "Authorization: Bearer $HOMELAB_KIT_TOKEN" http://127.0.0.1:8150/api/notes
```
