#!/bin/bash
set -euo pipefail
umask 077
s=/opt/prisma/shared
[[ $(cat "$s/environment") == production && -f $s/managed-by-ci ]]
exec 9>/opt/prisma/deploy.lock
flock -n 9
sql() { docker exec -i ttxvpn-database sh -ec 'exec psql -XAtq -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'; }
sql <<<'SELECT version_num FROM alembic_version'
for pair in backup:backup logs:log; do
 dest=$(docker volume inspect -f '{{.Mountpoint}}' "ttxvpn_${pair#*:}_data")
 echo "$dest"
 du -sh "$dest" "$s/${pair%:*}"
 find "$dest" -type f |wc -l
 find "$dest" -type d -maxdepth 2 |head -6
 diff -qr "$s/${pair%:*}/" "$dest/" |head -8 || true
done
docker ps --filter name=ttxvpn --format '{{.Names}} {{.Status}}'
