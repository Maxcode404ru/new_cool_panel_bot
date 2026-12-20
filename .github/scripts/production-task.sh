#!/bin/bash
set -euo pipefail
umask 077
s=/opt/prisma/shared
[[ $(cat "$s/environment") == production && -f $s/managed-by-ci ]]
exec 9>/opt/prisma/deploy.lock
flock -n 9
sql() { docker exec -i ttxvpn-database sh -ec 'exec psql -XAtq -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'; }
docker exec -i ttxvpn-bot python - <<'PY'
import asyncio,logging
logging.disable(logging.CRITICAL)
async def check():
 from services import api
 from services.payment_methods import flat_methods
 try:
  items=flat_methods(await api.get_payment_methods(),"ru")
  print("catalog_size",len(items))
  for m in items:
   if m["kind"]=="rollypay": print(m["method_key"],ascii(m["name"])[:90],m["min_amount_rub"])
 finally: await api.close_session()
try: asyncio.run(check())
except Exception as exc: print(type(exc).__name__)
PY
