#!/bin/sh

. /usr/local/bin/pitr-runtime-config.sh
. /usr/local/bin/pitr-env.sh

pitr_load_config || exit 1

wal_path="$1"
output="$(pgbackrest archive-push "$wal_path" 2>&1)"
code=$?
if [ -n "$output" ]; then
    printf '%s\n' "$output" >&2
fi

dropped="$(printf '%s\n' "$output" | grep -o "dropped WAL file '[^']*'" | tail -n 1)"
if [ -n "$dropped" ]; then
    psql -h /var/run/postgresql -U "$PGBACKREST_PG1_USER" -d "$PGBACKREST_PG1_DATABASE" -X -q \
        -v message="$dropped" >/dev/null 2>&1 <<'SQL' || true
INSERT INTO pitr_status (kind, ok, started_at, finished_at, message, details, updated_at)
VALUES ('queue_drop', false, now(), now(), left(:'message', 2000), '{}'::jsonb, now())
ON CONFLICT (kind) DO UPDATE SET
    ok = false,
    finished_at = EXCLUDED.finished_at,
    message = EXCLUDED.message,
    updated_at = EXCLUDED.updated_at;
SQL
fi

exit "$code"
