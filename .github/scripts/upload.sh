#!/usr/bin/env bash
set -euo pipefail
umask 077
for name in SSH_KEY SSH_KNOWN_HOSTS; do
  if [[ -z "${!name:-}" ]]; then
    echo "::error::Missing $name in GitHub Environment ${TARGET:-unknown}"
    exit 1
  fi
done

case "${TARGET:?}" in
  dev) host=45.15.127.111; user=root; branch=dev ;;
  production) host=${PROD_HOST:?Set SSH_HOST}; user=${PROD_USER:?Set SSH_USER}; branch=main ;;
  *) exit 2 ;;
esac

[[ "$GITHUB_REF" == "refs/heads/$branch" && "$GITHUB_SHA" =~ ^[0-9a-f]{40}$ ]]
[[ "$host" =~ ^[a-zA-Z0-9.-]+$ && "$user" =~ ^[a-z_][a-z0-9_-]*$ ]]
if [[ "$TARGET" == production && "$host" == 45.15.127.111 ]]; then
  echo "Production must use a separate host." >&2
  exit 1
fi

port=${SSH_PORT:-22}
[[ "$port" =~ ^[1-9][0-9]{0,4}$ ]] && (( port <= 65535 )) || exit 2

tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
printf '%s\n' "${SSH_KEY:?Set SSH_KEY}" > "$tmp/key"
printf '%s\n' "${SSH_KNOWN_HOSTS:?Set SSH_KNOWN_HOSTS}" > "$tmp/known_hosts"
ssh_args=(-p "$port" -i "$tmp/key" -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes -o "UserKnownHostsFile=$tmp/known_hosts" -o BatchMode=yes -o ConnectTimeout=15 -o ServerAliveInterval=15)
remote="$user@$host"

release=$(ssh "${ssh_args[@]}" "$remote" "mkdir -p /opt/prisma/releases && mktemp -d /opt/prisma/releases/$GITHUB_SHA.XXXXXXXX")
[[ "$release" =~ ^/opt/prisma/releases/[0-9a-f]{40}\.[[:alnum:]]{8}$ ]]
git archive "$GITHUB_SHA" .github/scripts ttxvpn-backend-main ttxvpn-bot-main ttxvpn-frontend-main |
  ssh "${ssh_args[@]}" "$remote" "tar -x -C '$release'"
printf -v bootstrap_args '%q ' "${SITE_DOMAIN:-}" "${BOT_USERNAME:-}" "${OWNER_ID:-}"
printf '%s\n' "${APP_BOT_TOKEN:-}" |
  ssh "${ssh_args[@]}" "$remote" "bash '$release/.github/scripts/deploy.sh' '$release' '$TARGET' $bootstrap_args"
