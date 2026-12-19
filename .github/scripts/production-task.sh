#!/bin/bash
set -euo pipefail
umask 077
s=/opt/prisma/shared
[[ $(cat "$s/environment") == production && -f $s/managed-by-ci ]]
exec 9>/opt/prisma/deploy.lock
flock -n 9
sql() { docker exec -i ttxvpn-database sh -ec 'exec psql -XAtq -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'; }
cd /opt/prisma/releases/39280bef0e28f24e0132d79b6b948156234bfae6.pRxWiPxC
echo 'Checking current database'
test "$(sql <<<'SELECT version_num FROM alembic_version')" = 103
docker exec ttxvpn-database sh -ec 'createdb -U "$POSTGRES_USER" -T template0 prisma_test_upgrade_103'
trap 'docker exec ttxvpn-database sh -ec '\''dropdb -U "$POSTGRES_USER" prisma_test_upgrade_103'\''' EXIT
docker exec -i ttxvpn-database sh -ec 'pg_restore -e -O -x -U "$POSTGRES_USER" -d prisma_test_upgrade_103' < "$s/release-backups/$(basename "$PWD").Q50hcouX/db.dump"
docker compose -p ttxvpn run --rm --no-deps -T backend sh -ec 'export DATABASE_URL="${DATABASE_URL%/*}/prisma_test_upgrade_103"; exec python -I -' < scripts/migrations/prisma103.py
docker exec ttxvpn-database sh -ec 'psql -XAt -U "$POSTGRES_USER" -d prisma_test_upgrade_103 -c "select version_num from alembic_version;select count(*) from users;"'
test "$(sql <<<'SELECT version_num FROM alembic_version')" = 103
echo TEST_UPGRADE_OK
