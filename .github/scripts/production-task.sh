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
curl -fsS http://127.0.0.1:53080/api/health/live
docker compose -p ttxvpn up -d --no-deps --no-build bot frontend scheduler
for i in {1..40}; do
 if curl -fsS http://127.0.0.1:53080/api/health/ready 2>/dev/null && curl -fsS http://127.0.0.1:53090/api/health/ready >/dev/null 2>&1; then
 ln -s "$PWD" /opt/prisma/.current-51c8cbc
 mv -Tf /opt/prisma/.current-51c8cbc /opt/prisma/current
 echo READY
 break
 fi
 sleep 2
done
readlink /opt/prisma/current
for name in backend scheduler bot frontend database redis pgbackrest; do
docker inspect -f '{{.Name}} {{.State.Status}} {{.RestartCount}} {{if .State.Health}}{{.State.Health.Status}}{{end}} {{index .Config.Labels "com.docker.compose.project.working_dir"}}' "ttxvpn-$name"
done
sql <<'SQL'
select version_num from alembic_version;
select count(*) from users;
select count(*) from payments;
select count(*) from admin_bot_runtime_settings where id=1;
select count(*) from xatabchik_referral_wallets;
SQL
docker exec ttxvpn-backend python -c 'from app.version import APP_VERSION; print(APP_VERSION)'
docker exec ttxvpn-bot sh -c 'grep -q btn_web_cabinet /app/keyboards/inline.py && test -w /app/state && echo BOT_OK'
docker exec ttxvpn-scheduler sh -c 'test -w /app/backups && test -w /app/logs && test -f /run/backup-deployment/README.md && echo SCHEDULER_OK'
curl -fsS --max-time 5 http://127.0.0.1:53080/api/health/ready >/dev/null
curl -fsS --max-time 5 http://127.0.0.1:53090/api/health/ready >/dev/null
echo HEALTH_OK
