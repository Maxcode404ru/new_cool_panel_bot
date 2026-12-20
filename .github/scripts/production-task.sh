#!/bin/bash
set -euo pipefail
umask 077
s=/opt/prisma/shared
[[ $(cat "$s/environment") == production && -f $s/managed-by-ci ]]
exec 9>/opt/prisma/deploy.lock
flock -n 9
sql() { docker exec -i ttxvpn-database sh -ec 'exec psql -XAtq -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'; }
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
