#!/bin/bash
set -euo pipefail
umask 077
s=/opt/prisma/shared
[[ $(cat "$s/environment") == production && -f $s/managed-by-ci ]]
exec 9>/opt/prisma/deploy.lock
true
sql() { docker exec -i ttxvpn-database sh -ec 'exec psql -XAtq -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'; }
uptime
free -m
df -h /opt/prisma
docker ps --filter name=ttxvpn --format '{{.Names}} {{.Status}}'
ps -eo comm,%cpu,%mem --sort=-%cpu|head
curl -sS --max-time 5 -o /dev/null -w '%{http_code}\n' http://127.0.0.1:53080/api/health/ready || :
curl -sS --max-time 5 -o /dev/null -w '%{http_code}\n' http://127.0.0.1:53090/api/health/ready || :
docker exec ttxvpn-backend python -c 'from app.services import rollypay; print("updated",hasattr(rollypay,"valid_api_key"))'
