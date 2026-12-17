# Application configuration

Homelab Kit reads TOML files in this folder. There are no `.env` files.

| File | Purpose |
| --- | --- |
| `base/homelab_kit.toml` | Shared defaults. |
| `dev/homelab_kit.toml` | Development overrides (the default profile). |
| `prod/homelab_kit.toml` | Production overrides. |
| `local/homelab_kit.toml` | Private machine overrides, including credentials. Gitignored and kept out of Docker builds. |
| `local/homelab_kit.example.toml` | Safe template for the local file. |

Precedence, highest first: keyword arguments to `load_config`, `HOMELAB_KIT_*` process environment, `local`, the
selected profile, `base`, the Python defaults in `packages/homelab_kit/src/homelab_kit/core/config.py`. Nested tables merge by
key; lists replace. `HOMELAB_KIT_SECTION__KEY=x` sets `key` in a `[section]` table.

`HOMELAB_KIT_ENV` picks the profile (else `env =` in the local file, else `dev`). `HOMELAB_KIT_ROOT` points at another
repository root. `HOMELAB_KIT_USE_LOCAL_CONFIG=false` skips the local file (tests, isolated deployments). Unknown keys
fail startup. Restart after a change: the config is loaded once per process.

```sh
uv run homelab_kit config      # the effective settings, secrets masked
uv run homelab_kit validate
```

`database_url` picks the database: unset means SQLite in `var/data/homelab_kit.db`; Postgres is
`postgresql+psycopg://user:password@host:5432/name`. It holds a password, so set it only in `local` or
`HOMELAB_KIT_DATABASE_URL`. `homelab_kit config` masks the password.

`[backups]` sets the retention rule: `keep_daily = 7` and `keep_weekly = 4` (the newest backup always stays).

`[auth]` sets sign-in: `session_days = 30`, the lockout rule (`lockout_attempts = 5` wrong passwords within
`lockout_minutes = 15`), and `secure_cookie` (default: Secure when the request came over https; set `true` behind a
TLS proxy that talks plain http to the API). The 0.1.0 `api_key` is gone: setting it stops startup with directions.

`[notifications]` sets `public_url` (links in email and push), `max_attempts` (5), and the channels:
`[notifications.email]` (SMTP `host`, `port`, `security`, `username`, `password`, `from_address`) and
`[notifications.push]` (ntfy `server`, `token`). Unset means that channel is off. The password and token are
secrets: `local` or `HOMELAB_KIT_NOTIFICATIONS__EMAIL__PASSWORD` / `HOMELAB_KIT_NOTIFICATIONS__PUSH__TOKEN` only.

To add a setting: add the field to `AppConfig` (or a nested model) with a default, then set it in `base` only if
the default should differ.
