#!/bin/bash
set -euo pipefail
umask 077
s=/opt/prisma/shared
[[ $(cat "$s/environment") == production && -f $s/managed-by-ci ]]
exec 9>/opt/prisma/deploy.lock
flock -n 9
sql() { docker exec -i ttxvpn-database sh -ec 'exec psql -XAtq -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'; }
src=$PWD
cd /opt/prisma/current
dc() { docker compose -p ttxvpn "$@"; }
sha256sum -c <<'HASH'
74a3d0b4fc244129274715548883e72b5f9ea3fc892f5e08d3b736a57d56b944  services/backend/app/api/v1/admin_payment_providers.py
1401e1693f06e3d0bca26c5daca4211cd1955ef68f5c30a3deae556534dbd4f4  services/backend/app/services/rollypay.py
f11d741615d9b42fada450279854cffad7730745fe226d1dd55eea5205b030f8  services/frontend/src/lib/admin-rollypay.ts
703f133f55d702c652b1015fd99ecb1fcf9b56631ee8df442fbfc03eaf395156  services/frontend/src/locales/en.json
7788c4257862a1fb30177d4cdf7406872cd2c718a0074937022db327fb32afcf  services/frontend/src/locales/ru.json
HASH
files=(services/backend/app/api/v1/admin_payment_providers.py services/backend/app/services/rollypay.py services/frontend/src/lib/admin-rollypay.ts services/frontend/src/locales/en.json services/frontend/src/locales/ru.json)
for svc in backend frontend; do
 docker tag "$(docker inspect -f '{{.Image}}' ttxvpn-$svc)" prisma-recovery/$svc:before-de1fb8c
done
tar cf "$src/before.tar" "${files[@]}"
rollback(){
 trap - ERR
 tar xf "$src/before.tar"
 for svc in backend frontend; do docker tag prisma-recovery/$svc:before-de1fb8c ttxvpn-$svc:latest; done
 dc up -d --no-deps --no-build backend frontend
 exit 1
}
set -E
trap rollback ERR
for f in "${files[@]}"; do install -m644 "$src/$f" "$f"; done
dc build backend frontend 2>&1 | tail -8
dc run --rm --no-deps -T backend python -c 'from app.services.rollypay import RollyPayCredentials; assert RollyPayCredentials("opaque_key","test").headers("n")["X-API-Key"]=="opaque_key"'
dc up -d --no-deps --no-build backend frontend
for i in {1..90}; do
 if curl -fsS --max-time 3 http://127.0.0.1:53080/api/health/ready >/dev/null 2>&1 && [[ $(docker inspect -f '{{.State.Health.Status}}' ttxvpn-frontend) == healthy ]]; then break; fi
 sleep 2
done
curl -fsS http://127.0.0.1:53080/api/health/ready >/dev/null
test "$(docker inspect -f '{{.State.Health.Status}}' ttxvpn-frontend)" = healthy
for svc in backend frontend; do test "$(docker inspect -f '{{.Image}}' ttxvpn-$svc)" = "$(docker image inspect -f '{{.Id}}' ttxvpn-$svc:latest)"; done
docker exec ttxvpn-backend python -c 'from app.services.rollypay import valid_api_key; assert valid_api_key("opaque_key")'
trap - ERR
echo DEPLOYED_de1fb8c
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

sql <<'SQL'
BEGIN READ ONLY;
select 'provider',enabled,webhook_path='/api/rollypay' from payment_provider_settings where provider='rollypay';
select 'method',provider,method_key,enabled,scope,min_amount_rub from payment_methods where provider='rollypay' or method_key='sbp';
select name,ciphertext is not null,updated_at from application_secrets where name in ('rollypay_api_key','rollypay_webhook_secret');
select 'status',status,count(*),max(created_at)::date from payments where provider='rollypay' group by status;
rollback;
SQL
docker exec -i ttxvpn-backend python - <<'PY'
import asyncio,httpx,uuid
from urllib.parse import quote
from sqlalchemy import text
from app.database import AsyncSessionFactory
from app.services import rollypay as rp
async def check():
 async with AsyncSessionFactory() as db:
  await db.execute(text("SET TRANSACTION READ ONLY"))
  cred=await rp.get_credentials(db)
  print("format", "live" if cred.api_key.startswith("rpk_live_") else "test" if cred.api_key.startswith("rpk_test_") else "other")
  pid=await db.scalar(text("select external_id from payments where provider='rollypay' and status='completed' and external_id is not null order by created_at desc limit 1"))
  if pid:
   async with httpx.AsyncClient(timeout=10) as client:
    r=await client.get("https://rollypay.io/api/v1/payments/"+quote(pid,safe=""),headers=cred.headers(str(uuid.uuid4())))
    print("configured_key_payment_lookup",r.status_code)
try: asyncio.run(check())
except Exception as exc: print("check failed",type(exc).__name__)
PY
