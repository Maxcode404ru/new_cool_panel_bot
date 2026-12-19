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
SELECT 'legacy campaign field',count(*),count(*) filter(where a.user_id is null),count(*) filter(where exists(select from payments p where p.user_id=u.id and p.status='completed')) from users u join campaigns c on c.id=u.campaign_id left join campaign_attributions a on a.user_id=u.id where lower(c.label)='bazashop';
select 'bonus',bonus_snapshot,count(*) from campaign_attributions a join campaigns c on a.campaign_id=c.id where lower(c.label)='bazashop' group by 2;
select 'unassigned',u.created_at::date,u.registration_method,u.campaign_id is not null,u.referred_by_id is not null,u.trial_used,exists(select from campaign_rewards r where r.user_id=u.id),p.provider,p.payment_type,p.status,count(distinct u.id),sum(p.amount),min(p.created_at)::date,max(p.created_at)::date from users u join payments p on p.user_id=u.id left join campaign_attributions a on a.user_id=u.id where a.user_id is null and u.created_at>=(select created_at from campaigns where lower(label)='bazashop') and exists(select from payments t where t.user_id=u.id and t.status='completed' and t.payment_type='subscription' and t.amount>0) group by 2,3,4,5,6,7,8,9,10 order by 2;
select 'referral link to campaign',count(distinct u.id) from users u join users ref on u.referred_by_id=ref.id join campaign_attributions a on a.user_id=ref.id join campaigns c on c.id=a.campaign_id join payments p on p.user_id=u.id where lower(c.label)='bazashop' and p.payment_type='subscription' and p.status='completed';
select 'campaigns created',count(*) from campaigns;
select 'attribution drift',count(*) from campaign_attributions a join campaigns c on c.id=a.campaign_id join users u on u.id=a.user_id where lower(c.label)='bazashop' and u.campaign_id is distinct from c.id;
ROLLBACK;
SQL
