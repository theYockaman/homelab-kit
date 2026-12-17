# migrations

Alembic migrations for every feature's tables, in one history. `homelab_kit.core.db.upgrade` runs them at every start
(the API, the worker, the CLI and the tests), so every database ends up on the latest revision.

```sh
uv run homelab_kit db revision -m "add due date to notes"   # write the next migration from the models
uv run homelab_kit db revision -m "backfill" --empty         # an empty one, for data changes
uv run homelab_kit db upgrade                                # apply them now (startup does this too)
uv run homelab_kit db current                                # the revision the database is on
```

Review every generated migration before committing it: autogenerate misses renames (it sees a drop and an add)
and some type changes. Never edit a migration that has shipped; write a new one. Numbers are four digits and
consecutive; two branches that both add `0003` must renumber one before merging.

## Folder contents

- [env.py](env.py) - Runs migrations on the connection the app hands over, in batch mode so SQLite can alter
  tables. There is no `alembic.ini`; use `homelab_kit db`, not the `alembic` command.
- [script.py.mako](script.py.mako) - The template new migrations are written from.
- [versions/](versions/) - The migrations, oldest first. `0001_notes.py` creates the notes table, or keeps the
  one a template 0.1.0 database already has.
