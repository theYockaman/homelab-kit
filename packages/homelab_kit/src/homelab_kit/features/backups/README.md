# backups

Database backups in `var/backups/`: a daily snapshot from the worker, a retention rule, and restore from the
`homelab_kit` command. No tables and no API routes.

| Format | Made | Restores onto |
| --- | --- | --- |
| `homelab-kit-<time>.sqlite3` | On SQLite: the online backup API, an exact copy taken while the app runs | SQLite |
| `homelab-kit-<time>.jsonl.gz` | On Postgres, or `--portable`: the migration revision, every row, and the id counters | SQLite or Postgres |

A portable backup is also how an app moves its data from SQLite to Postgres (or back): take one with `--portable`,
point `database_url` at the other database, and restore it there.

```sh
uv run homelab_kit backup now [--portable] [--label before-import]   # a snapshot now
uv run homelab_kit backup list                                       # newest first, with sizes
uv run homelab_kit backup prune                                      # apply the retention rule now
uv run homelab_kit backup restore homelab-kit-20261209T120000Z.sqlite3     # stop the API (and worker) first
```

**Restore** replaces the whole database, then migrates it to the latest revision, so a backup from an older version
of the app still restores. It refuses while the API answers on its host and port (`--force` to override) and saves
a `pre-restore` snapshot first. A portable backup from a newer version of the app (a migration this one doesn't
have) is refused. Stop the worker too: it can't be detected.

**Retention** (`[backups]` in `configs/`): the newest backup always stays, plus the newest of each of the last
`keep_daily` (7) days and of the last `keep_weekly` (4) ISO weeks that have one. Only files named like a backup are
ever deleted. The worker's `backups.snapshot` job (daily, in `content/schedules.toml`) prunes after each snapshot.

Backups live on the same disk as the database. Copy `var/backups/` somewhere else for real safety. They hold
everything the database does, users' password hashes included: keep them as private as the database.

## Folder contents

- [service.py](service.py) - `snapshot`, `list_backups`, `prune`, `restore`, `api_running`, and the portable format.
- [jobs.py](jobs.py) - `backups.snapshot`: a snapshot, then the retention rule.
