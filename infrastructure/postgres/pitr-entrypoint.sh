#!/bin/sh
set -eu

. /usr/local/bin/pitr-env.sh

case "${POSTGRES_PASSWORD:-}" in
    "" | "<"*">")
        echo "CONFIGURATION ERROR: POSTGRES_PASSWORD is missing or a placeholder; set it in .env" >&2
        exit 1
        ;;
esac

if pitr_is_enabled; then
    if pitr_load_config; then
        PITR_ARCHIVE_TIMEOUT="${PITR_ARCHIVE_TIMEOUT_SECONDS:-60}"
        echo "PITR: WAL archiving enabled; S3 settings are loaded from the backend"
        exec docker-entrypoint.sh "$@" \
            -c archive_mode=on \
            -c "archive_command=pgbackrest-archive-push.sh %p" \
            -c "archive_timeout=${PITR_ARCHIVE_TIMEOUT}"
    fi
    echo "CONFIGURATION ERROR: PITR or DB-backed S3 settings are incomplete; PostgreSQL starts WITHOUT WAL archiving" >&2
fi

exec docker-entrypoint.sh "$@"
