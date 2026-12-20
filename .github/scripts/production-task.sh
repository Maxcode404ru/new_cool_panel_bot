#!/bin/bash
set -euo pipefail
umask 077
s=/opt/prisma/shared
[[ $(cat "$s/environment") == production && -f $s/managed-by-ci ]]
exec 9>/opt/prisma/deploy.lock
flock -n 9
sql() { docker exec -i ttxvpn-database sh -ec 'exec psql -XAtq -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'; }
docker exec -i ttxvpn-database pg_restore -a -t application_secrets -f - < "$s/release-backups/51c8cbc51f9df187957dfbc918261278ef5be739.TrAwKnZm.ccFDgotD/db.dump" | docker exec -i ttxvpn-backend python -c 'import asyncio,httpx,uuid
from urllib.parse import quote
from sqlalchemy import text
from app.database import AsyncSessionFactory
from app.services import rollypay as rp
async def check():
 async with AsyncSessionFactory() as db:
  await db.execute(text("SET TRANSACTION READ ONLY"))
  cred=await rp.get_credentials(db)
  print("format", "live" if cred.api_key.startswith("rpk_live_") else "test" if cred.api_key.startswith("rpk_test_") else "other")
  import sys
  from app.services.secret_encryption import decrypt_secret,SecretCategory
  old={}
  for line in sys.stdin:
   if line.startswith("COPY "): cols=line.split("(")[1].split(")")[0].split(", ")
   if "\t" in line:
    row=dict(zip(cols,line.rstrip("\n").split("\t")))
    if row.get("name") in ("rollypay_api_key","rollypay_webhook_secret"):
     old[row["name"]]=decrypt_secret(row["ciphertext"],SecretCategory.PAYMENTS)
  key=old["rollypay_api_key"]
  print("previous_prefix",key.startswith("rpk_"),"same_key",cred.api_key==key,"same_secret",cred.signing_secret==old["rollypay_webhook_secret"])
  pid=await db.scalar(text("select external_id from payments where provider='\''rollypay'\'' and status='\''completed'\'' and external_id is not null order by created_at desc limit 1"))
  if pid:
   async with httpx.AsyncClient(timeout=10) as client:
    r=await client.get("https://rollypay.io/api/v1/payments/"+quote(pid,safe=""),headers={"X-API-Key":key,"X-Nonce":str(uuid.uuid4())})
    print("previous_key_payment_lookup",r.status_code)
try: asyncio.run(check())
except Exception as exc: print("check failed",type(exc).__name__)'
