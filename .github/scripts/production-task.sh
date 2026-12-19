#!/bin/bash
set -euo pipefail
umask 077
s=/opt/prisma/shared
[[ $(cat "$s/environment") == production && -f $s/managed-by-ci ]]
exec 9>/opt/prisma/deploy.lock
flock -n 9
sql() { docker exec -i ttxvpn-database sh -ec 'exec psql -XAtq -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'; }
cd /opt/prisma/current
test "$(basename "$(readlink -f .)")" = "$(basename /opt/prisma/releases/51c8cbc51f9df187957dfbc918261278ef5be739.TrAwKnZm)"
docker ps --filter name=ttxvpn --format '{{.Names}} {{.Status}}'
sql <<'SQL'
select version_num from alembic_version;
select service, last_seen_at > now()-interval '2 minutes' as recent from service_heartbeats;
SQL
docker logs --tail 300 ttxvpn-bot 2>&1 | awk '/Run polling for bot/{n++} /Conflict|Unauthorized|CRITICAL/{m++} END{print "polling",n+0,"conflict or auth errors",m+0}'
curl -fsS http://127.0.0.1:53080/api/health/dependencies | python3 -c 'import json,sys; print(json.load(sys.stdin).get("remnawave"))'
docker exec ttxvpn-frontend node -e "require('http').get('http://127.0.0.1:3000/api/health/ready', r=>console.log(r.statusCode))"
cmp "$s/release-backups/$(basename "$(readlink -f .)").ccFDgotD/before.txt" "$s/release-backups/$(basename "$(readlink -f .)").ccFDgotD/after.txt"
echo TOTALS_MATCH
