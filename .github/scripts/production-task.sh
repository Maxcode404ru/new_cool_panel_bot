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
SET LOCAL statement_timeout='5s';
SELECT 'campaign',c.created_at,count(*),count(*) filter(where merged_into_user_id is not null),count(*) filter(where subscription_status='active') FROM campaigns c JOIN campaign_attributions a ON a.campaign_id=c.id JOIN users u on u.id=a.user_id where lower(c.label)='bazashop' group by c.created_at;
SELECT 'payments',p.provider,p.payment_type,p.status,count(*),count(distinct p.user_id),sum(p.amount),min(p.created_at)::date,max(p.created_at)::date FROM campaigns c JOIN campaign_attributions a ON a.campaign_id=c.id JOIN payments p on p.user_id=a.user_id where lower(c.label)='bazashop' group by 2,3,4;
SELECT 'breakdown',u.subscription_status,coalesce(u.subscription_expires_at is not null,false),count(distinct u.id),count(p.id),count(distinct p.user_id) filter(where p.status='completed') from campaigns c JOIN campaign_attributions a ON a.campaign_id=c.id JOIN users u ON u.id=a.user_id left join payments p on p.user_id=u.id where lower(c.label)='bazashop' group by 2,3;
SELECT 'rewards',r.kind,r.status,count(*) from campaign_rewards r join campaigns c on c.id=r.campaign_id where lower(c.label)='bazashop' group by 2,3;
SELECT 'daily',a.created_at::date,count(*),count(*) filter(where exists(select from payments p where p.user_id=a.user_id and p.status='completed')) from campaigns c join campaign_attributions a on a.campaign_id=c.id where lower(c.label)='bazashop' group by 2 order by 2;
SELECT 'other registered payers',case when a.user_id is null then 'no campaign' else 'another' end, count(distinct u.id),count(distinct u.id) filter(where u.created_at >= '2026-12-19 02:56:40+00') from users u JOIN payments p ON p.user_id=u.id left join campaign_attributions a on a.user_id=u.id where u.created_at >= (select created_at from campaigns where lower(label)='bazashop') and p.status='completed' and p.payment_type='subscription' and p.amount>0 and (a.user_id is null or a.campaign_id<>(select id from campaigns where lower(label)='bazashop')) group by 2;
ROLLBACK;
SQL
