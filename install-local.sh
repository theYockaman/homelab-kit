#!/bin/sh
# Install Homelab Kit on this Mac or Linux computer without Docker. Safe to run again. From any folder:
#   ./install-local.sh                 install or update, start it now and at every sign-in; asks nothing
# A new install ends with the setup address and its one-time code: you make the first admin in the browser.
# Headless? .venv/bin/homelab_kit users create-admin <you> makes it instead, and closes the setup wizard.
#   ./install-local.sh --no-autostart  the same, but don't start it at sign-in (start it with scripts/local/start.sh)
#   ./install-local.sh --uninstall     stop it and remove the sign-in service (your data in var/ stays)
# Needs uv (https://docs.astral.sh/uv/) and Node.js 20+ (https://nodejs.org). Saved host passwords and the app's SSH key
# go to the macOS Keychain or the Linux Secret Service (GNOME Keyring, KWallet); on a Linux machine with neither, to an
# encrypted file in var/data. It answers on http://127.0.0.1:8150, on this computer only.
set -e
cd "$(dirname "$0")"
root="$(pwd)"
export HOMELAB_KIT_ENV=prod
autostart=1
uninstall=0
for arg in "$@"; do
  case "$arg" in
    --no-autostart) autostart=0 ;;
    --uninstall) uninstall=1 ;;
    *) echo "Unknown option: $arg (options: --no-autostart, --uninstall)" >&2; exit 1 ;;
  esac
done

os="$(uname -s)"
plist_dir="$HOME/Library/LaunchAgents"
unit_dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
label=com.homelab-kit

stop_running() {
  case "$os" in
    Darwin)
      for name in api worker; do
        launchctl bootout "gui/$(id -u)/$label.$name" 2>/dev/null || true
      done ;;
    Linux)
      if command -v systemctl >/dev/null 2>&1; then
        systemctl --user stop homelab-kit-api.service homelab-kit-worker.service 2>/dev/null || true
      fi ;;
  esac
  if [ -f var/local.pids ]; then
    while read -r pid; do kill "$pid" 2>/dev/null || true; done < var/local.pids
    rm -f var/local.pids
  fi
}

if [ "$uninstall" = 1 ]; then
  stop_running
  case "$os" in
    Darwin) rm -f "$plist_dir/$label.api.plist" "$plist_dir/$label.worker.plist" ;;
    Linux)
      systemctl --user disable homelab-kit-api.service homelab-kit-worker.service 2>/dev/null || true
      rm -f "$unit_dir/homelab-kit-api.service" "$unit_dir/homelab-kit-worker.service"
      systemctl --user daemon-reload 2>/dev/null || true ;;
  esac
  echo "Stopped Homelab Kit and removed the sign-in service. Your data is still in var/; delete the folder to remove it."
  exit 0
fi

command -v uv >/dev/null 2>&1 || {
  echo "uv isn't installed. Install it (https://docs.astral.sh/uv/getting-started/installation/), open a new terminal," >&2
  echo "then run this again." >&2
  exit 1
}
command -v npm >/dev/null 2>&1 || {
  echo "Node.js isn't installed. Install the LTS version (https://nodejs.org, or your package manager), then run this again." >&2
  exit 1
}

stop_running   # an update replaces files the running app has open

echo "Installing Python packages..."
uv sync --frozen --no-dev --package homelab-kit-api

echo "Building the web UI..."
(cd apps/web && npm ci --no-audit --no-fund && npm run build)

cli=".venv/bin/homelab_kit"
if ! "$cli" db current 2>&1 | grep -q "database at None"; then
  echo "There is a database already, so backing it up first..."
  "$cli" backup now --label pre-install
fi
"$cli" db upgrade

mkdir -p var/logs
started=0
if [ "$autostart" = 1 ]; then
  case "$os" in
    Darwin)
      mkdir -p "$plist_dir"
      for name in api worker; do
        if [ "$name" = api ]; then
          program="<string>$root/.venv/bin/homelab-kit-api</string>"
        else
          program="<string>$root/.venv/bin/python</string><string>$root/apps/worker/main.py</string>"
        fi
        cat > "$plist_dir/$label.$name.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$label.$name</string>
  <key>ProgramArguments</key><array>$program</array>
  <key>WorkingDirectory</key><string>$root</string>
  <key>EnvironmentVariables</key><dict>
    <key>HOMELAB_KIT_ENV</key><string>prod</string>
    <key>HOMELAB_KIT_ROOT</key><string>$root</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$root/var/logs/$name.log</string>
  <key>StandardErrorPath</key><string>$root/var/logs/$name.log</string>
</dict>
</plist>
EOF
        launchctl bootstrap "gui/$(id -u)" "$plist_dir/$label.$name.plist"
      done
      started=1 ;;
    Linux)
      if command -v systemctl >/dev/null 2>&1 && systemctl --user show-environment >/dev/null 2>&1; then
        mkdir -p "$unit_dir"
        cat > "$unit_dir/homelab-kit-api.service" <<EOF
[Unit]
Description=Homelab Kit (API and web UI)

[Service]
WorkingDirectory=$root
Environment=HOMELAB_KIT_ENV=prod HOMELAB_KIT_ROOT=$root
ExecStart=$root/.venv/bin/homelab-kit-api
Restart=on-failure

[Install]
WantedBy=default.target
EOF
        cat > "$unit_dir/homelab-kit-worker.service" <<EOF
[Unit]
Description=Homelab Kit (background jobs)
After=homelab-kit-api.service

[Service]
WorkingDirectory=$root
Environment=HOMELAB_KIT_ENV=prod HOMELAB_KIT_ROOT=$root
ExecStart=$root/.venv/bin/python $root/apps/worker/main.py
Restart=on-failure

[Install]
WantedBy=default.target
EOF
        systemctl --user daemon-reload
        systemctl --user enable --now homelab-kit-api.service homelab-kit-worker.service
        started=1
      else
        echo "No systemd user session here, so it won't start by itself; starting it for now."
      fi ;;
    *) echo "Starting at sign-in isn't set up on $os; starting it for now." ;;
  esac
fi
if [ "$started" = 0 ]; then
  scripts/local/start.sh --background
fi

port="${HOMELAB_KIT_API_PORT:-8150}"
echo "Starting..."
i=0
until curl -fsS "http://127.0.0.1:$port/livez" >/dev/null 2>&1; do
  i=$((i + 1))
  [ "$i" -eq 30 ] && echo "Still starting (the first start is the slowest)..."
  if [ "$i" -ge 180 ]; then
    echo "It didn't answer on port $port after 3 minutes. See the logs in var/logs." >&2
    exit 1
  fi
  sleep 1
done
echo
# Exit 0 with the code while setup is needed; 1 once an admin exists. The API printed it to var/logs too.
if code="$("$cli" setup code 2>/dev/null)" && [ -n "$code" ]; then
  echo "Done. To finish, open http://127.0.0.1:$port/setup and make the first admin there."
  echo "The setup wizard asks for this one-time code:"
  echo
  echo "    $(printf '%s\n' "$code" | tail -n 1)"
  echo
  echo "(It's also in var/data/setup-code.txt. It stops working once the admin exists.)"
else
  echo "Done. Open http://127.0.0.1:$port and sign in as an admin."
fi
if [ "$started" = 1 ]; then
  case "$os" in
    Darwin) echo "It starts by itself when you sign in (launchd: $label.api and $label.worker)." ;;
    Linux)
      echo "It starts by itself when you sign in (systemctl --user status homelab-kit-api)."
      echo "To keep it running when you're signed out: sudo loginctl enable-linger $(id -un)" ;;
  esac
fi
echo "To update later: get the new files, then run ./install-local.sh again. To remove: ./install-local.sh --uninstall"
