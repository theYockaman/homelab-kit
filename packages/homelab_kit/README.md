# homelab_kit

The app layer: everything that knows what Homelab Kit is. Apps in `apps/` only wire this package up.

## Folder contents

- [src/homelab_kit/core/](src/homelab_kit/core/) - Shared plumbing:
  - `config.py` - `AppConfig` and `get_config()`: defaults, then `configs/` TOML layers, then `HOMELAB_KIT_*` variables.
    `database_url` (default: SQLite in `var/data`) picks the database; `db_url` is the one in effect.
  - `paths.py` - `find_root()` and `Paths`: `content/` is versioned data, `var/` is runtime output (`data/`,
    `backups/`, `logs/`).
  - `db.py` - SQLAlchemy 2 on SQLite in `var/data/homelab_kit.db`: `Base` for every feature's models, the engine, and
    the Alembic helpers (`upgrade`, `revision`, `current`). Each request, job or command uses its own session
    (`app.session()`, or `DATABASE` in routes) and never shares it.
  - `lifecycle.py` - `startup()` (which migrates the database) and `shutdown()`, shared by the API and the worker.
  - `jobs.py` - the background job registry the worker runs.
  - `actor.py` - `Actor`: who is making a change (a user and how they came in, or the system from a command or
    job), for the audit log.
  - `paging.py` - `paginate`, `Page` and `PAGE_QUERY` (`?limit=&offset=&sort=&q=`): server-side paging, sorting by
    allowed columns only, and literal, case-insensitive search, for any list the web UI's table shows.
  - `web.py` - `DATABASE`, a session for one request, `current_app`, and `client_key` (the caller's address, for
    rate limits). Who is calling is decided in `features/users/auth.py`.
  - `ratelimit.py` - `RateLimit`: at most N hits per key in a sliding window, in memory (the setup wizard and
    sign-up use it).
  - `cli.py` - the `homelab_kit` command (`validate`, `config`, `paths`, `db upgrade|current|revision`,
    `backup now|list|prune|restore`, `users list|create-admin|create|reset-password|deactivate`,
    `setup status|code`).
- [src/homelab_kit/features/](src/homelab_kit/features/README.md) - One folder per domain, found by convention. `notes` is the
  worked example: copy it to start a feature.
- [src/homelab_kit/testing.py](src/homelab_kit/testing.py) - The pytest plugin pytest loads wherever homelab_kit is installed:
  `--postgres` runs any suite on a throwaway Postgres database per test, and no test ever reaches a real database.
  It also lowers the password-hashing cost so tests that make users stay fast, and replaces the notification
  senders with the `outbox` fake so no test sends email or push.
- [src/homelab_kit/migrations/](src/homelab_kit/migrations/README.md) - Alembic migrations for every feature's tables, one
  history, applied at every start.
- [src/homelab_kit/integrations/](src/homelab_kit/integrations/README.md) - Wrappers around outside programs and services:
  `email` (SMTP) and `ntfy` (push).
- [tests/](tests/) - pytest suite for core and features.

```sh
cd packages/homelab_kit && uv run pytest
uv run homelab_kit validate
```
