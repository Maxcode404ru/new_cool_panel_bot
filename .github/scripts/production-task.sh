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
test "$(sql <<<'SELECT version_num FROM alembic_version')" = 128
dc() { docker compose -p ttxvpn "$@"; }
file=services/backend/app/services/campaign_statistics.py
old=$(docker inspect -f '{{.Image}}' ttxvpn-backend)
docker image tag "$old" prisma-recovery/backend:before-0509623
test "$(sha1sum "$file" |cut -d' ' -f1)" = 00e9d456a7d67ec90eebe7ee2f14952e7768bc01
cp "$file" "$src/original.py"
verify() {
 "$@" <<'PY'
import asyncio
from sqlalchemy import text
from app.database import AsyncSessionFactory
from app.services.campaign_statistics import campaign_statistics,campaign_users
async def check():
    async with AsyncSessionFactory() as db:
        await db.execute(text("SET TRANSACTION READ ONLY"))
        cid=(await db.execute(text("SELECT id FROM campaigns WHERE lower(label)='bazashop'"))).scalar_one()
        stats=await campaign_statistics(db,cid,range_name='all',start_date_text=None,end_date_text=None,time_zone_name="UTC")
        users=await campaign_users(db,cid,page=1,page_size=100)
        print("REPORT",stats["registration_count"],stats["plan_payers_count"],stats["revenue_rub"],stats["conversion_percent"],"LIST",users["total"],"CHART",sum(x["registration_count"] for x in stats["chart"]["points"]))
        assert users["total"]==stats["registration_count"]>=24 and stats["plan_payers_count"]>=5
        assert sum(x["registration_count"] for x in stats["chart"]["points"])==stats["registration_count"]
        assert await db.scalar(text("select count(*) from campaign_attributions where campaign_id=:cid"),{"cid":cid}) >= 15
asyncio.run(check())
PY
}
rollback() {
 trap - ERR
 install -m 644 "$src/original.py" "$file"
 docker image tag "$old" ttxvpn-backend:latest
 dc up -d --no-deps --no-build backend
 exit 1
}
trap rollback ERR
install -m 644 "$src/$file" "$file"
dc build backend 2>&1 | tail -4
verify dc run --rm --no-deps -T backend python -
dc up -d --no-deps --no-build backend
for i in {1..90}; do
 if curl -fsS --max-time 3 http://127.0.0.1:53080/api/health/ready >/dev/null 2>&1; then
   verify docker exec -i ttxvpn-backend python -
   trap - ERR
   echo REPORT_READY
   exit 0
 fi
 sleep 2
done
rollback
