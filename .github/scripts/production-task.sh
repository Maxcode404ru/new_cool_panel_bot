#!/bin/bash
set -euo pipefail
umask 077
s=/opt/prisma/shared
[[ $(cat "$s/environment") == production && -f $s/managed-by-ci ]]
exec 9>/opt/prisma/deploy.lock
flock -n 9
sql() { docker exec -i ttxvpn-database sh -ec 'exec psql -XAtq -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'; }
test "$(sql <<<'select version_num from alembic_version')" = 103
test -d "$s/logs" && test ! -L "$s/logs/archive"
dest=$(docker volume inspect -f '{{.Mountpoint}}' ttxvpn_log_data)
test -d "$dest/archive"
test -z "$(find "$dest/archive" -mindepth 1 -print -quit)"
mkdir -p "$s/logs/archive"
chown --reference="$s/logs" "$s/logs/archive"
chmod --reference="$s/logs" "$s/logs/archive"
diff -qr "$s/logs/" "$dest/" >/dev/null
diff -qr "$s/backup/" "$(docker volume inspect -f '{{.Mountpoint}}' ttxvpn_backup_data)/" >/dev/null
echo 'Both trees match including the archive directory'
