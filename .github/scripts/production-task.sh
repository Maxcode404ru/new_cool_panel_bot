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
WITH cohort AS (
 SELECT u.id, u.campaign_id=c.id as card, a.campaign_id=c.id as original, u.telegram_id=1318654918 as example
 FROM campaigns c CROSS JOIN users u LEFT JOIN campaign_attributions a ON a.user_id=u.id
 WHERE lower(c.label)='bazashop' AND u.merged_into_user_id IS NULL AND (u.campaign_id=c.id OR a.campaign_id=c.id)
), groups AS (
 SELECT id,example,'card' as source FROM cohort WHERE card UNION ALL
 SELECT id,example,'report' FROM cohort WHERE original UNION ALL
 SELECT id,example,'only_card' FROM cohort WHERE card AND original IS NOT TRUE UNION ALL
 SELECT id,example,'only_report' FROM cohort WHERE original AND card IS NOT TRUE
), stats AS (
 SELECT g.*,p.amount,p.payment_type,p.provider,p.provider IN ('heleket','platega','moxin','2328pay','cispay','anore','rollypay','telegram_stars') AS external_provider
 FROM groups g LEFT JOIN payments p ON p.user_id=g.id AND p.status='completed'
)
SELECT source,count(distinct id),count(distinct id) FILTER(WHERE amount>0 AND payment_type='subscription' AND (external_provider OR provider='balance')),sum(amount) FILTER(WHERE external_provider AND payment_type IN ('balance','subscription','gift')),bool_or(example) FROM stats GROUP BY source;
ROLLBACK;
SQL
