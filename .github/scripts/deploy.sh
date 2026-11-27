#!/usr/bin/env bash
set -euo pipefail
umask 077

base=/opt/prisma
release=${1:?release directory required}
target=${2:?environment required}
[[ "$release" =~ ^/opt/prisma/releases/[0-9a-f]{40}\.[[:alnum:]]{8}$ ]]
bash "$release/.github/scripts/bootstrap.sh" </dev/null
exec 9>"$base/deploy.lock"
flock -n 9

if [[ ! -f "$base/shared/managed-by-ci" ]]; then
  containers=$(docker ps -a --format '{{.Names}}')
  if grep -Ex 'ttxvpn-(backend|scheduler|database|redis|pgbackrest|frontend|bot)' <<< "$containers" >/dev/null; then
    echo "Existing Prisma installation must be adopted before the first CI deploy." >&2
    exit 1
  fi
fi
if [[ ! -e "$base/shared" ]]; then
  bash "$release/.github/scripts/bootstrap-config.sh" "$release" "$target" "${3:-}" "${4:-}" "${5:-}"
fi
[[ "$(cat "$base/shared/environment")" == "$target" ]] || { echo "Server environment does not match $target." >&2; exit 1; }

# Keep normal project/volume names regardless of the versioned release directory.
backend=(docker compose -p ttxvpn --project-directory "$release/ttxvpn-backend-main")
frontend=(docker compose -p ttxvpn-frontend-main --project-directory "$release/ttxvpn-frontend-main")
bot=(docker compose -p ttxvpn-bot-main --project-directory "$release/ttxvpn-bot-main")

for component in backend frontend bot; do
  config="$base/shared/$component.env"
  [[ -s "$config" ]] || { echo "Missing server configuration: $config" >&2; exit 1; }
  test ! -e "$release/ttxvpn-$component-main/.env"
  ln -s "$config" "$release/ttxvpn-$component-main/.env"
done
for folder in backup logs; do
  test -d "$base/shared/$folder"
  test ! -e "$release/ttxvpn-backend-main/$folder"
  ln -s "$base/shared/$folder" "$release/ttxvpn-backend-main/$folder"
done
"${backend[@]}" config --quiet
"${frontend[@]}" config --quiet
"${bot[@]}" config --quiet

touch "$base/shared/managed-by-ci"
docker network inspect ttxvpn-network >/dev/null 2>&1 || docker network create ttxvpn-network
"${backend[@]}" build
"${frontend[@]}" build
"${bot[@]}" build

if [[ -n "$("${backend[@]}" ps -aq postgres)" ]]; then
  mkdir -p "$base/shared/release-backups"
  backup=$(mktemp "$base/shared/release-backups/$(basename "$release").XXXXXXXX")
  if ! "${backend[@]}" exec -T postgres sh -ec 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$backup" ||
     ! "${backend[@]}" exec -T postgres pg_restore --list < "$backup" >/dev/null; then
    rm -f "$backup"
    exit 1
  fi
fi

"${backend[@]}" up -d --no-build --wait --wait-timeout 120 postgres redis
"${backend[@]}" up -d --no-build --no-deps backend
ready=false
for attempt in {1..60}; do
  if "${backend[@]}" exec -T backend python -c 'from urllib.request import urlopen; urlopen("http://127.0.0.1:8080/api/health/ready", timeout=2).close()' >/dev/null 2>&1; then
    ready=true
    break
  fi
  sleep 2
done
[[ "$ready" == true ]]
"${backend[@]}" up -d --no-build --no-deps --wait --wait-timeout 120 scheduler pgbackrest
"${frontend[@]}" up -d --no-build --wait --wait-timeout 120 frontend
"${bot[@]}" up -d --no-build --force-recreate --wait --wait-timeout 90 bot
polling=false
for attempt in {1..30}; do
  if "${bot[@]}" logs --no-color --since 2m bot | grep -F 'Run polling for bot' >/dev/null; then
    polling=true
    break
  fi
  sleep 2
done
[[ "$polling" == true ]]
ln -s "$release" "$base/.current.$(basename "$release")"
mv -Tf "$base/.current.$(basename "$release")" "$base/current"
