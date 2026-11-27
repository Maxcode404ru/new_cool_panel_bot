#!/usr/bin/env bash
set -euo pipefail

if docker compose version >/dev/null 2>&1 && docker buildx version >/dev/null 2>&1 && command -v openssl >/dev/null; then
  docker info >/dev/null || { echo 'Docker is installed but daemon is unavailable to the deploy user.' >&2; exit 1; }
  exit 0
fi

. /etc/os-release
case "$ID" in ubuntu|debian) ;; *) echo "Automatic installation supports Debian and Ubuntu." >&2; exit 1 ;; esac
[[ "${VERSION_CODENAME:-}" =~ ^[a-z0-9]+$ ]]
admin=()
if (( EUID != 0 )); then admin=(sudo -n); fi
if command -v docker >/dev/null && ! dpkg-query -W -f='${Status}' docker-ce 2>/dev/null | grep -qx 'install ok installed'; then
  echo 'Existing Docker distribution detected. Add its Compose and Buildx plugins before deployment.' >&2
  exit 1
fi
"${admin[@]}" apt-get update
"${admin[@]}" env DEBIAN_FRONTEND=noninteractive apt-get install -y ca-certificates curl openssl util-linux
"${admin[@]}" install -m 0755 -d /etc/apt/keyrings
"${admin[@]}" curl --fail --silent --show-error --retry 3 -o /etc/apt/keyrings/docker.asc "https://download.docker.com/linux/$ID/gpg"
"${admin[@]}" chmod a+r /etc/apt/keyrings/docker.asc
printf 'deb [arch=%s signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/%s %s stable\n' \
  "$(dpkg --print-architecture)" "$ID" "$VERSION_CODENAME" | "${admin[@]}" tee /etc/apt/sources.list.d/prisma-docker.list >/dev/null
"${admin[@]}" apt-get update
"${admin[@]}" env DEBIAN_FRONTEND=noninteractive apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
"${admin[@]}" systemctl enable --now docker
docker compose version
docker buildx version
docker info >/dev/null
