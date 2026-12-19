#!/usr/bin/env bash
set -euo pipefail
case "${1:?}" in
  backend|backup)
    cd services/backend
    compose=(docker compose --env-file /dev/null -p "prisma-ci-$1-$$" -f compose.performance.yml)
    args=(pytest -q)
    if [[ $1 == backup ]]; then
      compose+=(-f compose.backup-test.yml)
      args+=(tests/test_backup_clean_restore.py)
    fi
    trap '"${compose[@]}" down --volumes' EXIT
    "${compose[@]}" run --rm --build runner "${args[@]}"
    ;;
  bot)
    docker build --target test -t prisma-ci-bot services/bot
    docker run --rm --network none -v "$PWD/.env.example:/run/monorepo/.env.example:ro" -v "$PWD/docs:/run/monorepo/docs:ro" -e TTXVPN_ROOT=/run/monorepo prisma-ci-bot
    ;;
  frontend)
    docker build --target builder --build-arg NEXT_PUBLIC_SITE_URL=https://ci.test.invalid --build-arg NEXT_PUBLIC_BOT_USERNAME=CiTestBot -t prisma-ci-frontend services/frontend
    docker run --rm --network none -v "$PWD/.env.example:/run/monorepo/.env.example:ro" -e TTXVPN_ROOT=/run/monorepo prisma-ci-frontend sh -ec 'npm test && npx tsc --noEmit'
    ;;
  config)
    for file in .github/scripts/*.sh; do bash -n "$file"; done
    python3 .github/scripts/test-deploy.py
    python3 scripts/release/version.py --check
    python3 scripts/env/test_merge_root_env.py
    python3 -m compileall -q scripts/migrations services/backend/app services/bot
    docker compose --env-file .env.example config -q
    ;;
  *) exit 2 ;;
esac
