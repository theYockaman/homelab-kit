#!/bin/sh
# Run Homelab Kit's API (and the web UI it serves) and the worker from this checkout, logging to var/logs.
#   scripts/local/start.sh               in the foreground; Ctrl+C stops both
#   scripts/local/start.sh --background  detached; install-local.sh --uninstall (or the pids in var/local.pids) stops them
set -e
cd "$(dirname "$0")/../.."
root="$(pwd)"
export HOMELAB_KIT_ENV=prod HOMELAB_KIT_ROOT="$root"
mkdir -p var/logs

nohup .venv/bin/python apps/worker/main.py >> var/logs/worker.log 2>&1 &
worker=$!
if [ "${1:-}" = "--background" ]; then
  nohup .venv/bin/homelab-kit-api >> var/logs/api.log 2>&1 &
  printf '%s\n%s\n' "$worker" "$!" > var/local.pids
  exit 0
fi
trap 'kill "$worker" 2>/dev/null || true' EXIT INT TERM
.venv/bin/homelab-kit-api 2>&1 | tee -a var/logs/api.log
