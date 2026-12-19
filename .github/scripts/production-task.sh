#!/bin/bash
set -euo pipefail
umask 077
s=/opt/prisma/shared
[[ $(cat "$s/environment") == production && -f $s/managed-by-ci ]]
exec 9>/opt/prisma/deploy.lock
flock -n 9
sql() { docker exec -i ttxvpn-database sh -ec 'exec psql -XAtq -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'; }
cd /opt/prisma/releases/51c8cbc51f9df187957dfbc918261278ef5be739.TrAwKnZm
test "$(sql <<<'SELECT version_num FROM alembic_version')" = 128
docker compose -p ttxvpn up -d --no-deps --no-build frontend scheduler
docker ps -a --filter name=ttxvpn --format '{{.Names}} {{.Status}}'
docker logs --tail 150 ttxvpn-backend 2>&1 |grep -E 'Error|Exception|ERROR|failed|CRITICAL|File "'|tail -12|cut -c1-155 || true
curl -sS -m 5 http://127.0.0.1:53080/api/health/ready | head -c 200 || true
if curl -fsS -m 4 http://127.0.0.1:53080/api/health/ready >/dev/null; then docker compose -p ttxvpn up -d --no-deps --no-build bot; fi
