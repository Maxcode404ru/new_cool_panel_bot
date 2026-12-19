#!/bin/bash
set -euo pipefail
umask 077
s=/opt/prisma/shared
[[ $(cat "$s/environment") == production && -f $s/managed-by-ci ]]
exec 9>/opt/prisma/deploy.lock
flock -n 9
sql() { docker exec -i ttxvpn-database sh -ec 'exec psql -XAtq -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'; }
test "$(sql <<<'select version_num from alembic_version')" = 103
docker exec ttxvpn-backend du -sh /app/backup /app/logs
docker exec ttxvpn-scheduler du -sh /app/backup /app/logs
for pair in backup:backup logs:log; do
 src=$(docker inspect -f "{{range .Mounts}}{{if eq .Destination \"/app/${pair%:*}\"}}{{.Source}}{{end}}{{end}}" ttxvpn-backend)
 [[ "$src" -ef "$s/${pair%:*}" ]]
 path=$(docker volume inspect -f '{{.Mountpoint}}' "ttxvpn_${pair#*:}_data")
 diff -qr "$src/" "$path/" >/dev/null
 echo "verified $pair"
done
test -s "$s/monorepo.env"
docker compose --env-file "$s/monorepo.env" config -q
docker compose --env-file "$s/monorepo.env" -p ttxvpn ps -q postgres | grep -q "^$(docker inspect -f '{{.Id}}' ttxvpn-database)$"
docker exec ttxvpn-bot sh -c 'test ! -e /app/state'
touch "$s/monorepo-ready"
echo READY
