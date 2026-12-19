#!/bin/bash
set -euo pipefail
umask 077
s=/opt/prisma/shared
[[ $(cat "$s/environment") == production && -f $s/managed-by-ci ]]
exec 9>/opt/prisma/deploy.lock
flock -n 9
sql() { docker exec -i ttxvpn-database sh -ec 'exec psql -XAtq -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'; }
readlink /opt/prisma/current
df -h /opt/prisma /var/lib/docker
docker ps --filter name=ttxvpn --format '{{.Names}} {{.Status}}'
du -shL "$s/backup" "$s/logs"
docker exec ttxvpn-bot sh -c 'test ! -e /app/state'
docker network inspect ttxvpn-frontend-main_cabinet ttxvpn-network >/dev/null
sql <<'SQL'
select version_num from alembic_version;
select count(*) from autopay_attempts where status in ('charging','charged_pending_provision','autopay_reconciliation_required');
select count(*) from users;
SQL
test "$(sql <<<'select version_num from alembic_version')" = 103
for name in backend scheduler frontend bot; do
 docker image tag "$(docker inspect -f '{{.Image}}' "ttxvpn-$name")" "prisma-recovery/$name:c549bbb"
done
for vol in ttxvpn_backup_data ttxvpn_log_data ttxvpn_bot_state; do
 docker volume create --label prisma.cutover=103 "$vol"
 test "$(docker volume inspect -f '{{index .Labels "prisma.cutover"}}' "$vol")" = 103
 path=$(docker volume inspect -f '{{.Mountpoint}}' "$vol")
 test -d "$path"
 case $vol in
 ttxvpn_backup_data) cp -a "$s/backup/." "$path/";;
 ttxvpn_log_data) cp -a "$s/logs/." "$path/";;
 esac
 chown -R 1000:1000 "$path"
 chmod 750 "$path"
 du -sh "$path"
done
mkdir -p "$s/release-backups"
r=$(mktemp -d "$s/release-backups/preflight.XXXXXXXX")
docker exec ttxvpn-database sh -ec 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$r/db.dump"
docker exec ttxvpn-database sh -ec 'createdb -U "$POSTGRES_USER" -T template0 prisma_test_restore_103'
docker exec -i ttxvpn-database sh -ec 'pg_restore -e -O -x -U "$POSTGRES_USER" -d prisma_test_restore_103' < "$r/db.dump"
docker exec ttxvpn-database sh -ec 'psql -XAt -U "$POSTGRES_USER" -d prisma_test_restore_103 -c "select version_num from alembic_version;select count(*) from users;"'
docker exec ttxvpn-database sh -ec 'dropdb -U "$POSTGRES_USER" prisma_test_restore_103'
echo RESTORE_OK
