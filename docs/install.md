# Installing Homelab Kit

Homelab Kit runs on your own computer, which manages your servers over SSH. Install it one of two ways:

- **Docker**: one container for the app and one for background jobs, with data in a Docker volume. The same on every
  OS. Use this if you already run Docker Desktop.
- **Directly**: a Python environment and the built web page in this folder, started when you sign in. No Docker
  needed, and saved passwords go to your OS keychain.

Either way it answers at http://127.0.0.1:8150, on this computer only. To use it from your phone, put it behind
Tailscale: `tailscale serve --bg http://127.0.0.1:8150`.

The servers you manage need Ubuntu or Debian, SSH, and an account that can use `sudo`.

## Windows

### Docker

1. Install [Docker Desktop](https://www.docker.com/products/docker-desktop/) and start it.
2. In PowerShell, in this folder:

   ```powershell
   .\install.ps1
   ```

   If Windows says running scripts is disabled: `powershell -ExecutionPolicy Bypass -File .\install.ps1`.
3. When it says Done, open the address it prints (http://127.0.0.1:8150/setup) and make the first admin there (see
   [The first admin](#the-first-admin)).

It writes a random key to `infra\.env` (readable only by you) that encrypts saved host passwords. Keep a copy of that
file somewhere safe: a backup of the volume is no use without it.

### Directly

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and the LTS version of
   [Node.js](https://nodejs.org), then open a new PowerShell window.
2. In this folder:

   ```powershell
   .\install-local.ps1
   ```

3. When it says Done, open the address it prints (http://127.0.0.1:8150/setup) and make the first admin there.

It starts by itself when you sign in to Windows (a Task Scheduler task called "Homelab Kit"), and logs to
`var\logs`. Saved host passwords and the app's SSH key go to Windows Credential Manager (under "homelab-kit").

- Don't want it to start at sign-in: `.\install-local.ps1 -NoAutostart`, then start it with
  `powershell -File scripts\local\start.ps1`.
- If Smart App Control blocks a compiled part of SQLAlchemy, the installer sets it aside and SQLAlchemy uses its
  plain-Python code instead. It says so when it happens.
- Remove: `.\install-local.ps1 -Uninstall` (stops it and removes the task; your data in `var\` stays).

## macOS

### Docker

1. Install [Docker Desktop](https://www.docker.com/products/docker-desktop/) and start it.
2. In Terminal, in this folder: `./install.sh`
3. When it says Done, open the address it prints (http://127.0.0.1:8150/setup) and make the first admin there.

### Directly

1. Install uv (`curl -LsSf https://astral.sh/uv/install.sh | sh`, or `brew install uv`) and Node.js
   (`brew install node`, or from https://nodejs.org).
2. In this folder: `./install-local.sh`
3. When it says Done, open the address it prints (http://127.0.0.1:8150/setup) and make the first admin there.

It starts when you sign in (launchd: `com.homelab-kit.api` and `com.homelab-kit.worker` in
`~/Library/LaunchAgents`), and logs to `var/logs`. Saved passwords go to your login Keychain. Remove it with
`./install-local.sh --uninstall`.

## Linux

### Docker

1. Install Docker Engine with the Compose plugin (https://docs.docker.com/engine/install/), and make sure your user
   can run `docker` (or use `sudo`).
2. In this folder: `./install.sh`
3. When it says Done, open the address it prints (http://127.0.0.1:8150/setup) and make the first admin there.

### Directly

1. Install uv (`curl -LsSf https://astral.sh/uv/install.sh | sh`) and Node.js 20+ (from your distribution, NodeSource,
   or https://nodejs.org).
2. In this folder: `./install-local.sh`
3. When it says Done, open the address it prints (http://127.0.0.1:8150/setup) and make the first admin there.

It runs as two systemd user services, `homelab-kit-api` and `homelab-kit-worker`
(`systemctl --user status homelab-kit-api`, logs with `journalctl --user -u homelab-kit-api`). To keep it running
while you're signed out: `sudo loginctl enable-linger $USER`. With no systemd user session (WSL without systemd, some
containers) it starts in the background for now instead.

Saved passwords go to the Secret Service (GNOME Keyring or KWallet) when there is one. On a server with neither, they
go to `var/data/secrets.enc`, encrypted with `var/data/secret.key` (readable only by you), or with
`HOMELAB_KIT_SECRET_KEY` if you set it.

Remove it with `./install-local.sh --uninstall`.

## The first admin

The installers ask nothing. A new install starts with no accounts and a **setup wizard** at
http://127.0.0.1:8150/setup; every page goes there until it's done. It asks for:

1. **The setup code**, a one-time code like `ABCD-EFGH-JKLM` that proves you can see the server. The installer prints
   it at the end. To find it again:
   - Docker: `./compose.sh logs api` (Windows: `.\compose.ps1 logs api`), or
     `./compose.sh exec api python -m homelab_kit.core.cli setup code`.
   - Directly: `var/data/setup-code.txt`, `var/logs`, or `uv run homelab_kit setup code`.
2. **The admin's name and password** (at least 8 characters). If the install already has data (see below), it
   offers to take over the old admin account instead, keeping everything it made.
3. **The app's name, time zone, and who can join**: invite only (admins add people on the People page; the
   default), open (anyone who can reach the app makes their own read-only account), or off.
4. **Notification links** (optional): the address people use to reach the app, for links in emails.

Finishing signs you in, and the code stops working for good. On a machine with no browser, make the admin from a
terminal instead, which also closes the wizard: `uv run homelab_kit users create-admin <you>` (or
`./compose.sh run --rm api python -m homelab_kit.core.cli users create-admin <you>` in Docker).

To hand a running install back to the wizard without losing anything (say, nobody remembers the admin password and
you'd rather start over than reset it): back up, then run `homelab_kit setup reset --keep-data` (Docker:
`./compose.sh exec api python -m homelab_kit.core.cli setup reset --keep-data`) and restart the app. The old accounts
are disabled, not deleted, and the wizard offers to take one over.

**Reaching it by another name** (a tailnet name like `http://my-pc:8150`, or a LAN address) works over plain http.
To answer only to names you list, set `allowed_hosts` in `configs/local/homelab_kit.toml` (or
`HOMELAB_KIT_ALLOWED_HOSTS='["my-pc"]'`, a JSON list); localhost always works.

## Updating

- Docker: get the new files (`git pull`), then `./update.sh` (or `.\update.ps1`). It backs up, migrates and restarts.
- Directly: get the new files, then run `./install-local.sh` (or `.\install-local.ps1`) again. It stops the app,
  backs up the database, updates and starts it again.

## Things to know

- **Your SSH config in Docker**: the container can't see `~/.ssh/config`. On the Hosts page choose **Import**, then
  **Paste**, and paste it in.
- **Ping in Docker** measures from inside the container, which is behind Docker's network. Installed directly, it
  measures from your computer.
- **Another app already uses port 8150**: set `HOMELAB_KIT_API_PORT` (in `infra/.env` for Docker, or in your
  environment before running `install-local`).
- **Docker says "all predefined address pools have been fully subnetted"**: Docker has run out of networks to hand
  out, because of other Compose projects. Remove the ones you no longer use (`docker network prune` removes every
  network no container uses), or make this one yourself on a free range, then run the installer again:
  `docker network create --subnet 10.231.150.0/24 --label com.docker.compose.network=default --label com.docker.compose.project=homelab-kit homelab-kit_default`
- **Uninstalling leaves saved passwords in your keychain** (installed directly). Delete the "homelab-kit" entries
  yourself: Windows Credential Manager (`cmdkey /list | findstr homelab-kit`), Keychain Access on a Mac, or Seahorse
  on Linux.
- **Forgot the admin password**: `uv run homelab_kit users reset-password <name>` (directly), or
  `./compose.sh run --rm api python -m homelab_kit.core.cli users reset-password <name>` (Docker).
