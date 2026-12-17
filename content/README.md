# content

Versioned data, not code: schedules, seed data, templates and anything else the app reads that people edit. Code
lives in `packages/` and `apps/`; `homelab_kit.core.paths` (`cfg.paths.content`, `.schedules`) is how it finds these
files. Runtime output never goes here; it goes to `var/`. `HOMELAB_KIT_ROOT` points the app at another checkout.

The worker reads `schedules.toml` at startup, so restart it after editing. Check your edits first:

```sh
uv run homelab_kit validate                      # schedules parse, every feature imports
uv run pytest scripts/tests/test_content.py   # every TOML file parses, schedules are well formed
```

## Folder contents

- [schedules.toml](schedules.toml) - Worker schedules: `[[schedules]]` with `name`, `job` (a job kind from a
  feature's `jobs.py`) and `every_minutes`. `notes-count` is the example; `daily-backup` runs `backups.snapshot`
  once a day (see [backups](../packages/homelab_kit/src/homelab_kit/features/backups/README.md)); `deliver-notifications` sends
  due email and push every minute (see [notifications](../packages/homelab_kit/src/homelab_kit/features/notifications/README.md)).
