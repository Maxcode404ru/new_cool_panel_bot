#!/usr/bin/env bash
set -euo pipefail
umask 077
exec 9>/opt/prisma/deploy.lock
flock -n 9
s=/opt/prisma/shared
[[ $(cat "$s/environment") == production && -f $s/managed-by-ci ]]
[[ ! -e $s/monorepo-ready ]]
for name in backend frontend bot; do
  test -s "$s/$name.env"
  active=$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' "ttxvpn-$name")
  test "$active/.env" -ef "$s/$name.env"
done
echo 'Production sources verified'
python3 scripts/env/prisma.py "$s"/{backend,frontend,bot}.env --output candidate.env
sed -i 's|^DATABASE_BACKUP_DIR=.*|DATABASE_BACKUP_DIR=/app/backups/database|;s|^LOG_BACKUP_DIR=.*|LOG_BACKUP_DIR=/app/logs/archive|' candidate.env
python3 - <<'PY'
import json,subprocess,sys
def read(*cmd):
    p=subprocess.run(cmd,capture_output=True)
    if p.returncode:
        sys.exit("Failed validation: "+cmd[1])
    return json.loads(p.stdout)
config=read("docker","compose","--env-file","candidate.env","config","--format","json")
for service,container,keys in [
    ('postgres','database','POSTGRES_USER POSTGRES_PASSWORD POSTGRES_DB'),
    ('backend','backend','DATABASE_URL INTERNAL_API_KEY JWT_SECRET BOT_TOKEN OWNER_ID ALLOWED_ORIGINS'),
    ('bot','bot','BOT_TOKEN INTERNAL_API_KEY'),
    ('frontend','frontend','NEXT_PUBLIC_SITE_URL JWT_SECRET INTERNAL_API_KEY')]:
    current=dict(x.split('=',1) for x in read('docker','inspect','ttxvpn-'+container)[0]['Config']['Env'])
    new=config['services'][service]['environment']
    match=keys.split()+[k for k in new if k.startswith('APP_ENCRYPTION_KEY_')]
    bad=[k for k in match if not new.get(k) or current.get(k)!=new[k]]
    if bad:
        sys.exit('Mismatch '+service+' '+','.join(bad))
    print(service,'matched',len(match))
PY
chmod 600 candidate.env
if [[ -e "$s/monorepo.env" ]]; then
  [[ ! -L "$s/monorepo.env" ]] && cmp -s candidate.env "$s/monorepo.env" || { echo 'Existing file differs, preserved'; exit 1; }
else
  ln -T candidate.env "$s/monorepo.env"
fi
stat -c 'Prepared %n mode=%a' "$s/monorepo.env"
