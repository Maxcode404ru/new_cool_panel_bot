#!/bin/bash
set -euo pipefail
umask 077
s=/opt/prisma/shared
[[ $(cat "$s/environment") == production && -f $s/managed-by-ci ]]
exec 9>/opt/prisma/deploy.lock
flock -n 9
sql() { docker exec -i ttxvpn-database sh -ec 'exec psql -XAtq -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'; }
src=$PWD/services/bot
cd /opt/prisma/current
test "$(docker inspect -f '{{.State.Running}}' ttxvpn-bot)" = true
docker image tag "$(docker inspect -f '{{.Image}}' ttxvpn-bot)" prisma-recovery/bot:before-hide-f344a81
for f in keyboards/inline.py locales/ru.json locales/en.json tests/test_callback_routing.py; do
 install -m 644 "$src/$f" "services/bot/$f"
done
dc() { docker compose -p ttxvpn "$@"; }
dc build bot 2>&1 |tail -4
check='import json
from keyboards.inline import profile_keyboard
for lang in ("ru","en"):
 t=json.load(open("locales/"+lang+".json"))
 for active in (False,True):
  rows=profile_keyboard(t,active).inline_keyboard
  assert all(b.web_app is None and b.url is None for r in rows for b in r)
  print(lang, active, [b.callback_data for r in rows for b in r])'
dc run --no-deps --rm -T bot python -c "$check"
dc up -d --no-deps --no-build bot
for i in {1..35}; do
 if dc logs --no-color --since 2m bot |grep -F 'Run polling for bot' >/dev/null; then
 docker exec ttxvpn-bot python -c "$check"
 echo POLLING_OK
 exit 0
 fi
 sleep 2
done
exit 1
