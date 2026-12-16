#!/bin/sh
# Install a new version of Homelab Kit in Docker. Run it after the new files are in place (git pull, or a new copy):
# 1. Builds the new version. The running app keeps working meanwhile.
# 2. Stops the API and the worker, backs up the database into var/backups (a "pre-update" backup) and applies any
#    new migrations.
# 3. Starts the new version and waits until it answers.
# If the backup or a migration fails, the old version starts again and nothing else changes.
set -e
cd "$(dirname "$0")"
cli() { ./compose.sh run --rm -T api python -m homelab_kit.core.cli "$@"; }

docker info >/dev/null 2>&1 || { echo "Docker isn't running. Open Docker Desktop, wait for it to start, then run this again." >&2; exit 1; }

echo "Building the new version..."
./compose.sh build

case "$(cli db current)" in
  *"database at None"*) echo "Homelab Kit isn't installed here yet. Run ./install.sh first." >&2; exit 1 ;;
esac

echo "Stopping the API and the worker..."
./compose.sh stop api worker
echo "Backing up the database, then applying any new migrations..."
if ! cli backup now --label pre-update || ! cli db upgrade; then
  echo "The backup or a migration failed, so the old version is starting again." >&2
  ./compose.sh start api worker || true
  exit 1
fi

echo "Starting the new version (this can take half a minute)..."
if ! ./compose.sh up -d --wait; then
  echo "The new version didn't start. See what went wrong with: ./compose.sh logs --tail 50 api" >&2
  echo "The backup taken before the update is the newest \"pre-update\" one: ./compose.sh run --rm api python -m homelab_kit.core.cli backup list" >&2
  exit 1
fi
echo "Done. The new version is running."
