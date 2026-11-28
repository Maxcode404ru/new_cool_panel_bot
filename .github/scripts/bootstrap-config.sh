#!/usr/bin/env bash
set -euo pipefail
umask 077

release=$1
target=$2
domain=${3#https://}
domain=${domain%/}
username=${4#@}
owner=$5
token=
IFS= read -r token || true

invalid=()
[[ "$domain" =~ ^[a-zA-Z0-9-]+(\.[a-zA-Z0-9-]+)+$ ]] || invalid+=(SITE_DOMAIN)
[[ "$username" =~ ^[a-zA-Z][a-zA-Z0-9_]{4,31}$ ]] || invalid+=(BOT_USERNAME)
[[ "$owner" =~ ^[0-9]+$ ]] || invalid+=(OWNER_ID)
[[ "$token" =~ ^[0-9]+:[a-zA-Z0-9_-]+$ ]] || invalid+=(APP_BOT_TOKEN)
if (( ${#invalid[@]} )); then
  printf '::error::Invalid or missing configuration in GitHub Environment %s: %s\n' "$target" "${invalid[*]}" >&2
  exit 1
fi

tmp=$(mktemp -d /opt/prisma/.shared.XXXXXXXX)
trap 'rm -rf -- "$tmp"' EXIT
for component in backend bot frontend; do
  awk '!/^[A-Z0-9_]+=[<]REQUIRED[>][[:space:]]*$/ && !/^(BOT_TOKEN|OWNER_ID|NEXT_PUBLIC_BOT_USERNAME|INTERNAL_API_KEY)=/' \
    "$release/ttxvpn-$component-main/.env.example" > "$tmp/$component.env"
done
internal=$(openssl rand -hex 32)
jwt=$(openssl rand -hex 32)
printf 'POSTGRES_PASSWORD=%s\nINTERNAL_API_KEY=%s\nJWT_SECRET=%s\nALLOWED_ORIGINS=https://%s\nBOT_TOKEN=%s\nOWNER_ID=%s\n' \
  "$(openssl rand -hex 32)" "$internal" "$jwt" "$domain" "$token" "$owner" >> "$tmp/backend.env"
for purpose in AUTH TELEGRAM PAYMENTS STORAGE INTEGRATIONS SESSION; do
  printf 'APP_ENCRYPTION_KEY_%s=%s\n' "$purpose" "$(openssl rand -base64 32)" >> "$tmp/backend.env"
done
printf 'BOT_TOKEN=%s\nBOT_USERNAME=%s\nINTERNAL_API_KEY=%s\nWEB_APP_URL=https://%s\n' "$token" "$username" "$internal" "$domain" >> "$tmp/bot.env"
printf 'NEXT_PUBLIC_SITE_URL=https://%s\nNEXT_PUBLIC_BOT_USERNAME=%s\nINTERNAL_API_KEY=%s\nJWT_SECRET=%s\nTELEGRAM_LOGIN_CODE_ONLY=true\n' \
  "$domain" "$username" "$internal" "$jwt" >> "$tmp/frontend.env"
printf '%s\n' "$target" > "$tmp/environment"
mkdir "$tmp/backup" "$tmp/logs"
if (( EUID == 0 )); then chown 1000:1000 "$tmp/backup" "$tmp/logs"; else sudo -n chown 1000:1000 "$tmp/backup" "$tmp/logs"; fi
mv -T "$tmp" /opt/prisma/shared
