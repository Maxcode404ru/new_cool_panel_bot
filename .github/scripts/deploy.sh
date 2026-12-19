#!/usr/bin/env bash
# Existing Prisma installation only. Infrastructure remains under separate control.
set -euo pipefail
umask 077
base=/opt/prisma
release=${1:?}
target=${2:?}
[[ $release =~ ^/opt/prisma/releases/[0-9a-f]{40}\.[[:alnum:]]{8}$ ]] || exit 1
[[ $target == production || $target == dev ]] || exit 1
cd "$release"
exec 9>"$base/deploy.lock"
flock -n 9
shared=$base/shared
[[ $(cat "$shared/environment") == "$target" && -f $shared/managed-by-ci ]] || exit 1
[[ -s $shared/monorepo.env && -f $shared/monorepo-ready ]] || {
  echo "Complete the one-time Prisma cutover checklist first" >&2
  exit 1
}
ln -s "$shared/monorepo.env" .env
dc() { docker compose -p ttxvpn "$@"; }
sql() { docker exec -i ttxvpn-database sh -ec 'exec psql -XAtq -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'; }
dc config -q
docker volume inspect ttxvpn_postgres_data_pg18 ttxvpn_postgres_socket ttxvpn_pitr_config ttxvpn_backup_data ttxvpn_log_data ttxvpn_bot_state >/dev/null
docker network inspect ttxvpn-network "$(dc config --format json | python3 -c 'import json,sys; print(json.load(sys.stdin)["networks"]["cabinet"]["name"])')" >/dev/null
[[ $(dc ps -q postgres) == "$(docker inspect -f '{{.Id}}' ttxvpn-database)" ]] || exit 1
[[ $(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql"}}{{.Name}}{{end}}{{end}}' ttxvpn-database) == ttxvpn_postgres_data_pg18 ]] || exit 1
for name in backend scheduler bot frontend; do
  [[ $(docker inspect -f '{{.State.Running}}' "ttxvpn-$name") == true ]] || exit 1
done
dc build backend scheduler frontend bot
dc run --rm --no-deps -T backend python -m scripts.preflight
# Ensure the new container sees the same cluster and database before stopping writers.
identity=$(sql <<<"SELECT system_identifier::text || '/' || current_database() FROM pg_control_system()")
[[ -n $identity ]] || exit 1
actual=$(dc run --rm --no-deps -T backend python - <<'PYTHON'
import asyncio
import os
from sqlalchemy.ext.asyncio import create_async_engine

async def identity():
    engine = create_async_engine(os.environ["DATABASE_URL"])
    async with engine.connect() as conn:
        result = await conn.exec_driver_sql(
            "SELECT system_identifier::text || '/' || current_database() FROM pg_control_system()"
        )
        print(result.scalar_one())
    await engine.dispose()

asyncio.run(identity())
PYTHON
)
[[ $identity == "$actual" ]] || exit 1
revision=$(sql <<<"SELECT version_num FROM alembic_version")
[[ $revision =~ ^[0-9]+$ ]] || exit 1
if [[ $revision == 103 ]]; then
  [[ $(sql <<<"SELECT to_regclass('admin_bot_runtime_settings') IS NULL AND EXISTS (SELECT FROM information_schema.columns WHERE table_name='project_branding' AND column_name='name' AND column_default LIKE '%Prisma VPN%')") == t ]] || exit 1
fi
[[ $(sql <<<"SELECT count(*) FROM autopay_attempts WHERE status IN ('charging','charged_pending_provision','autopay_reconciliation_required')") == 0 || $revision -ge 124 ]] || exit 1
mkdir -p "$shared/release-backups"
backup=$(mktemp -d "$shared/release-backups/$(basename "$release").XXXXXXXX")
for name in backend scheduler bot frontend; do
  docker inspect -f '{{.Image}}' "ttxvpn-$name" > "$backup/$name.id"
done
echo "Recovery directory: $backup"
trap 'echo "Release interrupted. Check database revision and recovery directory before restarting writers." >&2' ERR
resume_legacy() {
  if [[ $(sql <<<"SELECT version_num FROM alembic_version") == 103 ]]; then
    docker start ttxvpn-backend ttxvpn-scheduler ttxvpn-frontend ttxvpn-bot
  fi
}
if [[ $revision == 103 && $target == production ]]; then
  dc run --rm --no-deps -T backend python -I -c 'from alembic.script import ScriptDirectory; assert ScriptDirectory("alembic").get_heads() == ["128"]'
  trap resume_legacy EXIT
  docker exec ttxvpn-bot sh -c 'test ! -e /app/state'
fi
docker stop -t 90 ttxvpn-bot ttxvpn-scheduler ttxvpn-frontend ttxvpn-backend
if [[ $revision == 103 && $target == production ]]; then
  for pair in backup:backup logs:log; do
    dest=$(docker volume inspect -f '{{.Mountpoint}}' "ttxvpn_${pair#*:}_data")
    [[ -d $dest && $dest == /var/lib/docker/volumes/ttxvpn_*_data/_data ]]
    cp -a "$shared/${pair%:*}/." "$dest/"
    diff -qr "$shared/${pair%:*}/" "$dest/" >/dev/null
    chown -R 1000:1000 "$dest"
    chmod 750 "$dest"
  done
  totals="SELECT count(*),sum(balance) FROM users; SELECT count(*) FROM payments; SELECT count(*) FROM autopay_attempts;"
  sql <<<"$totals" > "$backup/before.txt"
fi
docker exec ttxvpn-database sh -ec 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$backup/db.dump"
docker exec -i ttxvpn-database pg_restore -f /dev/null < "$backup/db.dump"
if [[ $revision == 103 ]]; then
  dc run --rm --no-deps -T backend python -I - < scripts/migrations/prisma103.py
  if [[ $target == production ]]; then
    trap - EXIT
    sql <<<"$totals" > "$backup/after.txt"
    cmp "$backup/before.txt" "$backup/after.txt"
    echo "Verified user count, total balance, payment and autopay counts"
  fi
else
  dc run --rm --no-deps -T backend alembic upgrade head
fi
dc run --rm --no-deps -T backend python -m scripts.preflight
for name in frontend bot; do
  if [[ $(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "ttxvpn-$name") != ttxvpn ]]; then
    docker rename "ttxvpn-$name" "ttxvpn-$name-$(basename "$release")"
  fi
done
dc up -d --no-deps --no-build backend
wait_backend() {
  local probe=$1 attempt
  for attempt in {1..60}; do
    if dc exec -T backend python -c 'import sys; from urllib.request import urlopen; urlopen("http://127.0.0.1:8080/api/health/"+sys.argv[1],timeout=2).close()' "$probe" >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done
  echo "Backend probe failed: $probe" >&2
  return 1
}
# Readiness requires a heartbeat from the bot after backend startup.
wait_backend live
dc up -d --no-deps --no-build bot frontend scheduler
wait_backend ready
dc up -d --no-deps --no-build --wait --wait-timeout 120 frontend scheduler bot
for attempt in {1..30}; do
  if dc logs --no-color --since 2m bot | grep -F 'Run polling for bot' >/dev/null; then
    ln -s "$release" "$base/.current.$(basename "$release")"
    mv -Tf "$base/.current.$(basename "$release")" "$base/current"
    trap - ERR
    exit 0
  fi
  sleep 2
done
echo "Polling was not confirmed" >&2
exit 1
