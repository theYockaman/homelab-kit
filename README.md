# Homelab Kit

Set up and look after your home servers from a web page. Homelab Kit runs on your Windows, macOS or Linux computer (in
Docker, or installed directly) and manages Ubuntu and Debian servers over SSH: media apps, file shares, backups,
Tailscale, a static IP. Every task can be dry-run first, is safe to run again, and keeps a full log.

It replaces the old Bash menu (`ubuntu/`), and takes over Jellyfin and PhotoPrism from the old `homelab` repository.

## What it does

- **Hosts**: add servers by hand or import them from `~/.ssh/config`. You trust each server's SSH key by comparing its
  fingerprint once. The app then uses its own SSH key, which it installs for you with the account's password once.
  It checks every host every 5 minutes: online, OS, disk, memory, load.
- **Tasks**: install, reconfigure and remove services on a host. Each one checks first and only changes what's
  missing.

  | Group | Tasks |
  | --- | --- |
  | System | Base tools, Docker Engine, Python 3, SSH server |
  | Media | Media stack (qBittorrent, Sonarr, Radarr, Lidarr, Prowlarr and Seerr, run by [media-kit](https://github.com/theYockaman/media-kit)), Jellyfin (with backup and restore), PhotoPrism |
  | Files | Samba share, FileBrowser, Nextcloud, scheduled backups (rsync snapshots on a systemd timer, restore into an empty folder) |
  | Network | Tailscale, NordVPN, static IP (with an automatic rollback if the host drops off), Pi-hole + Caddy on your tailnet |

- **Runs**: every run is a dry run unless you switch that off. A real run asks first, and deleting an app's data asks
  you to type the host's name. Logs stream live and stay in the database. Passwords never appear in a log.
- **Network tools**, from wherever the app runs: ping, DNS lookup (any record type, any DNS server), a port check of
  your own machines, and a speed test against Cloudflare.
- **People**: admins change servers; members can look. Admins add people; setup can also open sign-up to anyone
  who can reach the app (new accounts are members).

Secrets stay out of the database and out of git: host passwords and the app's SSH key go to the OS keychain (Windows
Credential Manager, macOS Keychain, Linux Secret Service), or, in Docker, to a file encrypted with a key in the
gitignored `infra/.env`.

## Install

Pick one. Both give you http://127.0.0.1:8150, on this computer only. [docs/install.md](docs/install.md) has the
details for each OS, updating, uninstalling and troubleshooting.

**Docker** (Windows, macOS or Linux, with Docker Desktop or Docker Engine):

```sh
./install.sh          # macOS, Linux
.\install.ps1         # Windows PowerShell
```

**Directly on this computer** (needs [uv](https://docs.astral.sh/uv/) and [Node.js](https://nodejs.org) 20+; starts
at sign-in):

```sh
./install-local.sh    # macOS (launchd), Linux (systemd user service)
.\install-local.ps1   # Windows (Task Scheduler)
```

The installers ask nothing. At the end they print http://127.0.0.1:8150/setup and a one-time setup code: open it,
enter the code, and make the first admin, name the app and choose who can join (see
[docs/install.md](docs/install.md#the-first-admin)). Then add a host, trust its key, install the app's key, and press
**Check**.

## Moving from the old Bash menu

| Old menu | Now |
| --- | --- |
| qBittorrent, Sonarr, Radarr, Lidarr, Prowlarr, Jellyseerr (torrent-utility) | The Media stack task, which installs [media-kit](https://github.com/theYockaman/media-kit) on the host and runs `media-kit stack up`: Docker containers, wired together through their APIs. Jellyseerr is now Seerr; Readarr is gone (archived upstream). |
| Jellyfin, PhotoPrism (old `homelab` repo) | Tasks. Jellyfin restore no longer deletes the config first; PhotoPrism no longer uses the default password. |
| Samba | Task: no SMB1, no 0777 folders, no force user root; Samba passwords go over stdin. |
| FileBrowser, Nextcloud | Tasks |
| Backup cron and `/etc/backup_dirs.list` | Scheduled backups task: the folders to back up are a list in the task, on a systemd timer; old snapshots are pruned; restore into an empty folder only |
| SSH, Tailscale, NordVPN, Python | Tasks (NordVPN Meshnet stays off unless you turn it on) |
| Static IP | Task, with a rollback timer: if the app can't reach the new address, the old settings come back |
| Tailscale + Pi-hole + Caddy stack | Task, with your own domain and names instead of hard-coded ones |
| Uninstall menu | Each task's Uninstall. It keeps data unless you tick "Also delete its data" and type the host's name. |
| Cron Manager, Cron Manager Refresh | Dropped: both were broken (the generated script never ran, and the refresh script didn't exist), and the design ran any script in a JSON file as root. Use a systemd timer, as the backups task does. |
| Reset Ubuntu | Dropped: it deleted users and home folders and rewrote networking to `eth0`, which takes most servers offline. Reinstall the OS instead. |
| Local static IP, Tailscale and NordVPN on macOS or Windows, PXE, git-utility | Dropped |
| Upload Backup | Replaced by restoring into an empty folder |

There is no terminal in the app: use Hermit for SSH sessions.

## Development

From the repository root, with Python 3.11+, uv and Node.js 20+:

```sh
uv sync
npm --prefix apps/web ci
uv run homelab_kit setup code              # or open /setup; `users create-admin <you>` skips the wizard
uv run homelab-kit-api                    # http://127.0.0.1:8150 (serves apps/web/dist once built)
npm --prefix apps/web run dev             # http://127.0.0.1:5200 with hot reload
uv run python apps/worker/main.py         # host checks and other jobs
```

Tests: `uv run pytest packages apps scripts/tests` and `npm --prefix apps/web run check`. The task engine is tested
against a fake shell; nothing in the test suite connects to a real machine.

## Folder contents

- [packages/homelab_kit](packages/homelab_kit/README.md) - The app: `remote/` (SSH, facts, idempotent steps),
  `features/hosts`, `features/tasks` (the catalog of tasks and the runner), `features/network`, `features/secrets`,
  plus users, audit and notifications from AppTemplate.
- [apps/](apps/README.md) - `api` (FastAPI on :8150), `worker` (background jobs), `web` (React on `@theyockaman/ui`),
  `cli`, `desktop` (Electron).
- [infra/](infra/README.md) - The Docker image and the Compose stack (project `homelab-kit`).
- [install.sh](install.sh), [update.sh](update.sh), [compose.sh](compose.sh) and their `.ps1` twins - Docker install,
  update and Compose wrapper. [install-local.sh](install-local.sh) and [install-local.ps1](install-local.ps1) - the
  install without Docker, with [scripts/local](scripts/local) to start it by hand.
- [configs/](configs/README.md), [content/](content/README.md) - Settings and schedules.
- [docs/install.md](docs/install.md) - Installing on each OS.

## MCP tools

AI clients such as Winston, Workbench or Claude Desktop can use the app through
[MCP](https://modelcontextprotocol.io). It is off until you switch it on, and every client signs in with its own token.

| Tool | What it does | Asks first |
| --- | --- | --- |
| `list_hosts`, `get_host` | The servers, and what their last check found | no |
| `list_tasks` | What can be set up on a server | no |
| `list_runs`, `read_run_log` | Past runs and their logs | no |
| `ping_host`, `look_up_dns` | Ping and DNS from where the app runs | no |
| `dry_run_task` | Check what a task would do on a server, changing nothing (admins only) | yes |

No tool starts a real run, runs a command you choose, changes a host, or reads a password. A real run is only ever
started from the app's own page. A member's token can look; only an admin's can dry-run.

1. Switch it on: put `HOMELAB_KIT_MCP__ENABLED=true` in `infra/.env`, then run `./compose.sh up -d`.
2. Make a token for one client:
   `./compose.sh exec api python -m homelab_kit.core.cli mcp create Winston --user <you>`. It is shown once, acts as that
   user, and only reads. Add `--write` for a client that asks you before it changes anything.
3. Give the client the address `http://127.0.0.1:8150/mcp` and the header `Authorization: Bearer <token>`.

`mcp list` shows the tokens and `mcp revoke <id>` stops one at once. Only their hashes are stored, in
`var/data/mcp-tokens.json`. An MCP token doesn't open the REST API, and an API token doesn't open `/mcp`. Calls are
logged without their contents, and changes are in the audit log. A client that starts programs itself can run
`homelab_kit mcp stdio` with the token in `HOMELAB_KIT_MCP_TOKEN`.

To add tools, list them as `TOOLS` in a feature's `tools.py`
([tasks](packages/homelab_kit/src/homelab_kit/features/tasks/tools.py) is the example). Check a running app with tool-kit's
`toolkit mcp-check http://127.0.0.1:8150/mcp`.

## Versions

Built on AppTemplate 0.2.0 ([TEMPLATE_VERSION](TEMPLATE_VERSION)). `python3 scripts/template_diff.py -o template.patch`
shows what a newer template would change.

## Status

Rebuilt on AppTemplate (December 2026). What has been tried is listed in the pull request that brought it in;
macOS and the Linux install outside a container have not been tried yet.
