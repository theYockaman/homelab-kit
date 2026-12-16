#!/bin/sh
# Docker Compose for Homelab Kit, from any folder. The stack is infra/compose.yaml, and Compose reads infra/.env.
# On Postgres (HOMELAB_KIT_DATABASE_URL in your shell or infra/.env starts with postgresql) it adds
# --profile postgres, so every command includes the database. For example:
#   ./compose.sh ps                   # api and worker should be running, the api "healthy"
#   ./compose.sh logs --tail 50 api   # what the API is saying
#   ./compose.sh exec api python -m homelab_kit.core.cli backup list
#   ./compose.sh run --rm api python -m homelab_kit.core.cli users set-password <you>
here="$(cd "$(dirname "$0")" && pwd)"

# The last HOMELAB_KIT_DATABASE_URL= line of infra/.env, without quotes or Windows line endings. As in Compose, a value
# set in the shell (even an empty one) wins over the file.
url="${HOMELAB_KIT_DATABASE_URL-}"
if [ -z "${HOMELAB_KIT_DATABASE_URL+set}" ] && [ -f "$here/infra/.env" ]; then
  url="$(sed -n 's/^HOMELAB_KIT_DATABASE_URL=//p' "$here/infra/.env" | tail -n 1 | tr -d "\r\"'")"
fi
case "$url" in
  postgresql*) set -- --profile postgres "$@" ;;
esac

exec docker compose -f "$here/infra/compose.yaml" "$@"
