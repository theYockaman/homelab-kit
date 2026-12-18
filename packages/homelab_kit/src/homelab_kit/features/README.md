# features

One folder per domain. [`__init__.py`](__init__.py) finds them by convention, so a new feature is a new folder and
nothing else changes.

| File | Provides | Used by |
| --- | --- | --- |
| `models.py` | SQLAlchemy models on `core.db.Base` (each change gets a migration) | services, and Alembic's autogenerate |
| `service.py` | The logic, taking the caller's own `Session` and returning pydantic models | routes (`DATABASE`) and jobs (`with app.session()`) |
| `routes.py` | `router` (FastAPI), under `/api/<feature>`, with `CURRENT_USER` or `ADMIN` | `apps/api` |
| `jobs.py` | `register(app)`, adding `app.jobs` handlers | `apps/worker` |
| `tools.py` | `TOOLS` for AI clients (MCP) | `core/mcp.py`, served at `/mcp` |
| `setup_steps.py` | `STEPS`, extra steps for the first-run setup wizard (an API key, an address) | the [setup](setup/README.md) wizard |
| `README.md` | What the feature does and its API | people |

Every file is optional. Keep FastAPI out of `service.py` so jobs and tests can reuse it.

## Folder contents

- [audit/](audit/README.md) - Who changed what, and when: services record their own changes (old and new values,
  never secrets); admins read the log at `/api/audit`.
- [instance/](instance/README.md) - Settings an admin chose for this install (name, time zone, who can join, and
  what setup steps stored), in the database.
- [backups/](backups/README.md) - Database snapshots in `var/backups`, retention, and restore (`homelab_kit backup`).
  A job and a service, no tables or routes.
- [notes/](notes/README.md) - The worked example: a table, a service, REST routes and a job. Copy it to
  start a feature. Adding a note notifies everyone else.
- [notifications/](notifications/README.md) - In-app, email and push notifications, delivered by the worker with
  retries; per-user channel preferences.
- [setup/](setup/README.md) - The first-run setup wizard's API: the one-time setup code, the lock, and the steps
  features add (`setup_steps.py`).
- [users/](users/README.md) - Users and roles, sign-in sessions, personal API tokens, and `CURRENT_USER` /
  `ADMIN`, which every protected route uses (`homelab_kit users`).

## Add a feature

1. `cp -R notes tasks` and rename inside (`notes` to `tasks`, `Note` to `Task`).
2. Write its tests in `packages/homelab_kit/tests/test_<feature>.py`.
3. Add a schedule for its jobs to `content/schedules.toml` if it has any.
4. For its tables: `uv run homelab_kit db revision -m "add tasks"`, read the migration, then `uv run homelab_kit db upgrade`.
5. `uv run homelab_kit validate`, then `uv run pytest`.
