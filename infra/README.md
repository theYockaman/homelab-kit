# infra

The Docker image and the Compose stack for the web UI and the API.

| File | What |
| --- | --- |
| [Dockerfile](Dockerfile) | Multi-stage build. `web-build` builds `apps/web/dist`. `api` (the default target) runs `homelab-kit-api` on :8150 and serves that UI at `/`. `web-dev` runs the Vite dev server on :5200. |
| [compose.yaml](compose.yaml) | `api` and `worker` (background jobs: host checks, notification delivery, the daily backup) always run. `web` (Vite with hot reload) runs only with `--profile dev`, and `db` (Postgres 17) only with `--profile postgres`. |
| [../.dockerignore](../.dockerignore) | Keeps `.venv`, `node_modules`, `var/`, secrets, tests and the unshipped apps out of the build. |

## Run it

With Docker running, the scripts in the repository root do the usual jobs. Each is safe to run again:

```sh
./install.sh              # build, start, wait until it answers, print the setup address and its one-time code
./install.sh --postgres   # the same on Postgres: a random password goes into infra/.env (first install only)
./update.sh               # after getting new files: build, stop, back up ("pre-update"), migrate, start
./compose.sh logs -f api  # any other Compose command, from any folder; adds --profile postgres on Postgres
```

`install.sh` asks nothing and never replaces `infra/.env`, a database or an admin, and backs up an existing database before touching
it. If `update.sh`'s backup or a migration fails, it starts the old version again.

**On Windows**, with Docker Desktop, the PowerShell versions take the same options and do the same steps:
`.\install.ps1` (or `.\install.ps1 --postgres`), `.\update.ps1` and `.\compose.ps1 logs -f api`. They work in the
Windows PowerShell 5.1 that comes with Windows and in PowerShell 7. Windows blocks scripts by default; if it says
running scripts is disabled, run them as `powershell -ExecutionPolicy Bypass -File .\install.ps1`, which allows them
for that one run only. `--postgres` makes `infra\.env` readable by your account alone.

The same steps by hand, from the repository root:

```sh
docker compose -f infra/compose.yaml build
docker compose -f infra/compose.yaml up -d                  # http://127.0.0.1:8150 (API + web UI)
docker compose -f infra/compose.yaml --profile dev up -d    # also http://127.0.0.1:5200 (Vite, hot reload)
docker compose -f infra/compose.yaml logs -f api
docker compose -f infra/compose.yaml --profile dev down     # add -v to delete the database volume too
```

On a new install, open http://127.0.0.1:8150/setup and make the first admin with the one-time setup code from
`./compose.sh logs api` (or `./compose.sh exec api python -m homelab_kit.core.cli setup code`). No browser?
`./compose.sh run --rm api python -m homelab_kit.core.cli users create-admin <you>` makes the admin instead and
closes the wizard. Add everyone else on the **People** page. For a terminal or a script, make a
personal token on the **Account** page: `curl -H "Authorization: Bearer $HOMELAB_KIT_TOKEN" http://127.0.0.1:8150/health`.
Locked out? `docker compose -f infra/compose.yaml run --rm api python -m homelab_kit.core.cli users reset-password <you>`.
To hand a running install to its setup wizard again, keeping all its data: back up, then `./compose.sh exec api
python -m homelab_kit.core.cli setup reset --keep-data` and `./compose.sh restart api` (details in
[the setup feature](../packages/homelab_kit/src/homelab_kit/features/setup/README.md)).

`infra/.env`, which Compose reads automatically, is the place for settings such as `HOMELAB_KIT_DB_PASSWORD`. It is
gitignored and excluded from the image.

## Settings

The image sets `HOMELAB_KIT_ENV=prod`, `HOMELAB_KIT_ROOT=/app`, `HOMELAB_KIT_USE_LOCAL_CONFIG=false` and `HOMELAB_KIT_API_HOST=0.0.0.0`.
Everything else comes from `configs/` and `HOMELAB_KIT_*` variables, as outside Docker. Compose passes these through from
your shell or `infra/.env`:

| Variable | Default | What |
| --- | --- | --- |
| `HOMELAB_KIT_ENV` | `prod` | Config profile (`configs/<env>/homelab_kit.toml`). |
| `HOMELAB_KIT_API_PORT` / `HOMELAB_KIT_WEB_PORT` | `8150` / `5200` | Host ports. |
| `HOMELAB_KIT_DATABASE_URL` | empty (SQLite) | The database. See "Postgres" below. |
| `HOMELAB_KIT_DB_PASSWORD` | none | The Postgres password, with `--profile postgres`. |
| `HOMELAB_KIT_SECRET_KEY` | written by `install.sh` | Encrypts saved host passwords and the app's SSH key (`var/data/secrets.enc`). Keep a copy: a backup of the volume can't be read without it. |

The database (with SQLite) and logs live in the `homelab-kit-var` volume, mounted at `/app/var`.

## Postgres

SQLite is the default. To run on Postgres instead, add to `infra/.env` (gitignored):

```sh
HOMELAB_KIT_DB_PASSWORD=<openssl rand -hex 32>
HOMELAB_KIT_DATABASE_URL=postgresql+psycopg://homelab_kit:<the same password>@db:5432/homelab_kit
```

Then start with the profile, every time:

```sh
docker compose -f infra/compose.yaml --profile postgres up --build -d
docker compose -f infra/compose.yaml exec db psql -U homelab_kit             # a SQL shell
docker compose -f infra/compose.yaml --profile postgres down           # add -v to delete both volumes
```

The API migrates the database on start, as with SQLite. Postgres keeps its data in the `homelab-kit-db` volume and has no
published port: the API reaches it as `db:5432` inside Compose, so it never collides with another Postgres on the
machine. Moving existing data from SQLite to Postgres is not automated; export and import it, or start fresh.

Outside Docker, set `database_url` in `configs/local/homelab_kit.toml` (or `HOMELAB_KIT_DATABASE_URL`) to any Postgres server.

## Backups

Backups go to `var/backups/` in the `homelab-kit-var` volume (an exact copy on SQLite, a portable `.jsonl.gz` on
Postgres; see [backups](../packages/homelab_kit/src/homelab_kit/features/backups/README.md)). The `worker` service takes one
daily. To take one now, or list them, use the API container:

```sh
docker compose -f infra/compose.yaml exec api python -m homelab_kit.core.cli backup now
docker compose -f infra/compose.yaml exec api python -m homelab_kit.core.cli backup list
docker compose -f infra/compose.yaml cp api:/app/var/backups ./backups      # copy them off the machine's volume
```

Restore needs the API and the worker stopped, so run it in a one-off container on the same volume (add
`--profile postgres` to each command on Postgres):

```sh
docker compose -f infra/compose.yaml stop worker api
docker compose -f infra/compose.yaml run --rm --no-deps api python -m homelab_kit.core.cli backup restore <file>
docker compose -f infra/compose.yaml start api worker
```

## Notifications

Email and push go out from the `worker` service (in-app notifications need nothing). Set the channels with these
variables in your shell or `infra/.env`; unset means off. See
[notifications](../packages/homelab_kit/src/homelab_kit/features/notifications/README.md).

| Variable | What |
| --- | --- |
| `HOMELAB_KIT_NOTIFICATIONS__PUBLIC_URL` | The app's address, for links in email and push. |
| `HOMELAB_KIT_NOTIFICATIONS__EMAIL__HOST`, `__PORT` (587), `__USERNAME`, `__PASSWORD`, `__FROM_ADDRESS` | The SMTP server. |
| `HOMELAB_KIT_NOTIFICATIONS__PUSH__SERVER`, `__TOKEN` | The ntfy server, and an access token if it needs one. |

## Security

- Until an admin exists, the only thing anyone can do is the setup wizard, and it needs the one-time setup code
  that only the server's log and data folder hold. Its endpoints are rate-limited, it's locked for good once setup
  finishes (enforced by the API, in one transaction, so two people can't both claim it), and the code is never in
  an HTTP response. Every route but `/livez`, `/api/auth/status`, sign-in, the setup wizard and the web UI needs a
  signed-in user.
- A browser write needs `X-Requested-With: homelab_kit` and must come from the app's own address: its `Origin` must
  match the `Host` it was sent to (so `http://127.0.0.1:8099`, `http://nathan-pc:8099` over Tailscale or a LAN
  address all work, over plain http too), or be in `cors_origins` or `notifications.public_url`. The session
  cookie is `HttpOnly`, `SameSite=Lax`, and `Secure` whenever the request came over https.
- `HOMELAB_KIT_ALLOWED_HOSTS='["nathan-pc","*.ts.net","100.111.135.58"]'` limits the host names the API answers to
  (localhost always works); other names get 400. Empty, the default, allows any, because a container can't see
  the names it's reached by.
- Host ports bind to `127.0.0.1` only. To reach the stack from your own devices, use
  [Tailscale](#run-it-on-a-mac-for-your-tailnet) rather than changing `ports`. To open it to a wider network,
  change the host side of `ports` in `compose.yaml` and put TLS in front of it.
- The API runs as an unprivileged user (`homelab_kit`, uid 10001). `var/` is its only writable folder.
- `configs/local/homelab_kit.toml` and `.env` files never enter the image.
- There is no OS keychain in a container, so host passwords and the app's SSH key are kept in the volume, encrypted
  with `HOMELAB_KIT_SECRET_KEY` from `infra/.env` (readable by your account only). Neither is ever in the database
  or a log.
- The container can't read your `~/.ssh`. Import hosts by pasting your SSH config, and let the app use its own key.

## Run it on a Mac for your tailnet

To use the app from your own devices (phone, laptop) without opening it to the internet: run the stack on a Mac
that stays on, and let [Tailscale](https://tailscale.com) give it an HTTPS address that only your tailnet can reach.
The ports stay on `127.0.0.1`; Tailscale forwards to them on the Mac itself.

1. **Install** Docker Desktop and the Tailscale app, and sign in to Tailscale. In the tailnet's admin console, turn
   on MagicDNS and HTTPS certificates (DNS page).
2. **Start the stack** with `./install.sh` from the repository root (see [Run it](#run-it)). It waits until
   the app answers on `http://127.0.0.1:8150`, then prints the setup address and code: make the first admin there. Install new versions later with `./update.sh`.

3. **Serve it on the tailnet.** The Mac app's CLI is inside the app bundle:

   ```sh
   alias tailscale=/Applications/Tailscale.app/Contents/MacOS/Tailscale
   tailscale serve --bg http://127.0.0.1:8150      # https://<mac-name>.<tailnet>.ts.net -> the API and web UI
   tailscale serve status                          # shows the address and "(tailnet only)"
   ```

   Open `https://<mac-name>.<tailnet>.ts.net` on another device in the tailnet and sign in as that admin.
   The first request can take a few seconds while Tailscale gets the certificate. Never run `tailscale funnel`:
   that publishes to the internet.
4. **Start on boot.** In Docker Desktop's settings, turn on "Start Docker Desktop when you sign in"; the `api`
   service has `restart: unless-stopped`, so it comes back with Docker. Tailscale starts at login too (its menu
   has "Launch at login"), and `--bg` keeps the serve setting across restarts. Both are apps, so the Mac must be
   signed in: turn on automatic login, and in System Settings > Battery (or Energy) stop the Mac sleeping when
   the display is off.
5. **Stop or remove it:** `tailscale serve --https=443 off`, then `docker compose -f infra/compose.yaml down`.

Who can reach it: every device your tailnet's access rules allow, and devices you share this Mac with. They still
have to sign in: only `/livez`, sign-in and the web UI's files are open.

### Backups

The database lives in the `homelab-kit-var` volume, inside Docker Desktop's virtual disk, which Time Machine doesn't
back up usefully. Copy it out while the app runs (SQLite's backup API takes a consistent copy):

```sh
docker compose -f infra/compose.yaml exec api python -c \
  "import sqlite3; sqlite3.connect('var/data/homelab_kit.db').backup(sqlite3.connect('/tmp/homelab_kit.db'))"
docker compose -f infra/compose.yaml cp api:/tmp/homelab_kit.db ~/Backups/homelab-kit-$(date +%F).db
```

Then let Time Machine or another backup tool keep that folder. To restore, copy a backup in and write it over the
database the same way, so the file keeps the app user's ownership:

```sh
docker compose -f infra/compose.yaml cp ~/Backups/homelab-kit-2026-01-31.db api:/tmp/restore.db
docker compose -f infra/compose.yaml exec api python -c \
  "import sqlite3; sqlite3.connect('/tmp/restore.db').backup(sqlite3.connect('var/data/homelab_kit.db'))"
```

## When you change the app

- **Add or remove a uv workspace member:** update the `COPY .../pyproject.toml` lines in the Dockerfile to match the
  root `pyproject.toml`. uv needs every member's `pyproject.toml` to read the lock file.
- **Drop the web UI:** delete the `web-*` stages, the `COPY --from=web-build` line and the `web` service.
- **Add a setting the worker or API reads from the environment:** add it to `x-app-environment` in `compose.yaml`,
  so both services get it.
