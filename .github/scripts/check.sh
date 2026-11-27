#!/usr/bin/env bash
set -euo pipefail

cd "ttxvpn-${1:?component required}-main"
case "$1" in
  backend)
    compose=(docker compose --env-file /dev/null -p prisma-ci -f compose.performance.yml)
    trap '"${compose[@]}" down --volumes' EXIT
    "${compose[@]}" run --rm --build runner pytest -q
    ;;
  bot)
    docker build --target test -t prisma-ci-bot .
    docker run --rm --network none prisma-ci-bot
    ;;
  frontend)
    docker build --target builder --build-arg NEXT_PUBLIC_SITE_URL=http://127.0.0.1:3000 -t prisma-ci-frontend .
    docker run --rm --network none prisma-ci-frontend npm run test
    ;;
  *) exit 2 ;;
esac
