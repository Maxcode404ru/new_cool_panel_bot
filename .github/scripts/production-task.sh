#!/bin/bash
set -euo pipefail
umask 077
s=/opt/prisma/shared
[[ $(cat "$s/environment") == production && -f $s/managed-by-ci ]]
exec 9>/opt/prisma/deploy.lock
flock -n 9
sql() { docker exec -i ttxvpn-database sh -ec 'exec psql -XAtq -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'; }
docker logs --tail 500 ttxvpn-bot 2>&1 |python3 -c 'import re,sys
for l in sys.stdin:
 if re.search("Conflict|Unauthorized|CRITICAL|ERROR|Run polling",l):
  print(re.sub(r"(?i)(https?://[^ ]+|[a-zA-Z0-9_=-]{24,}|[0-9]{5,}|@[a-zA-Z0-9_]+)", "[redacted]",l)[:155])' |tail -12
docker logs --since 1m ttxvpn-bot 2>&1 |awk '/Conflict|Unauthorized|CRITICAL|ERROR/{m++} END{print "recent errors",m+0}'
docker inspect -f '{{.State.Status}} {{.RestartCount}}' ttxvpn-bot
sql <<'SQL'
select service, last_seen_at > now()-interval '90 seconds' from service_heartbeats;
SQL
