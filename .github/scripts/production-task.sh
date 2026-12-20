#!/bin/bash
set -euo pipefail
umask 077
s=/opt/prisma/shared
[[ $(cat "$s/environment") == production && -f $s/managed-by-ci ]]

sql() { docker exec -i ttxvpn-database sh -ec 'exec psql -XAtq -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'; }
uptime
free -m
ps -eo comm,%cpu,%mem --sort=-%cpu|head -15
timeout 8 docker ps --filter name=ttxvpn --format '{{.Names}} {{.Status}}' || :
timeout 5 df -h /opt/prisma || :
flock -n /opt/prisma/deploy.lock echo unlocked || echo locked
cd /opt/prisma/current
sha256sum services/backend/app/api/v1/admin_payment_providers.py services/backend/app/services/rollypay.py services/frontend/src/lib/admin-rollypay.ts services/frontend/src/locales/en.json services/frontend/src/locales/ru.json
timeout 8 docker images --format '{{.Repository}} {{.CreatedSince}}' |grep ttxvpn || :
