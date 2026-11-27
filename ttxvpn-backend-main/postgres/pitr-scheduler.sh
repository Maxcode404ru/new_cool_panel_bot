#!/bin/sh
set -u

. /usr/local/bin/pitr-env.sh

SOCKET_DIR=/var/run/postgresql
HEARTBEAT_INTERVAL_SECONDS=600
LOOP_SLEEP_SECONDS=20
INIT_RETRY_SECONDS=300

# ─── Status recording ───────────────────────────────────────────────────────

record() {
    kind="$1"
    ok="$2"
    started_at="$3"
    message="$4"
    details="${5:-}"
    if ! psql -h "$SOCKET_DIR" -U "$POSTGRES_USER" -d "$POSTGRES_DB" -X -q -v ON_ERROR_STOP=1 \
        -v kind="$kind" -v ok="$ok" -v started_at="$started_at" \
        -v message="$message" -v details="$details" >/dev/null 2>&1 <<'SQL'
INSERT INTO pitr_status (kind, ok, started_at, finished_at, message, details, updated_at)
VALUES (
    :'kind',
    :'ok'::boolean,
    NULLIF(:'started_at', '')::timestamptz,
    now(),
    left(:'message', 2000),
    COALESCE(NULLIF(:'details', ''), '{}')::jsonb,
    now()
)
ON CONFLICT (kind) DO UPDATE SET
    ok = EXCLUDED.ok,
    started_at = EXCLUDED.started_at,
    finished_at = EXCLUDED.finished_at,
    message = EXCLUDED.message,
    details = EXCLUDED.details,
    updated_at = EXCLUDED.updated_at;
SQL
    then
        echo "PITR: could not record ${kind} status (pitr_status table unavailable)" >&2
    fi
}

run_step() {
    kind="$1"
    shift
    started_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    output="$("$@" 2>&1)"
    code=$?
    printf '%s\n' "$output"
    if [ "$code" -eq 0 ]; then
        record "$kind" true "$started_at" "ok"
    else
        record "$kind" false "$started_at" "$(printf '%s' "$output" | tail -n 15)"
    fi
    return "$code"
}

has_backup() {
    pgbackrest info --output=json 2>/dev/null | grep -q '"label"'
}

needs_recovery_backup() {
    psql -h "$SOCKET_DIR" -U "$POSTGRES_USER" -d "$POSTGRES_DB" -X -tAc \
        "SELECT EXISTS (SELECT 1 FROM pitr_status dropped WHERE dropped.kind = 'queue_drop' AND NOT EXISTS (SELECT 1 FROM pitr_status backup WHERE backup.kind = 'backup' AND backup.ok AND backup.started_at > dropped.finished_at))" \
        2>/dev/null | grep -q t
}

wait_for_status_table() {
    until pg_isready -h "$SOCKET_DIR" -U "$POSTGRES_USER" -d "$POSTGRES_DB" -q \
        && psql -h "$SOCKET_DIR" -U "$POSTGRES_USER" -d "$POSTGRES_DB" -X -tAc \
            "SELECT to_regclass('public.pitr_status') IS NOT NULL" 2>/dev/null | grep -q t; do
        sleep 5
    done
}

# ─── Disabled ───────────────────────────────────────────────────────────────

if ! pitr_is_enabled; then
    echo "PITR: disabled; the scheduler only reports a heartbeat"
    wait_for_status_table
    while :; do
        record heartbeat true "" "disabled" '{"enabled": false}'
        sleep "$HEARTBEAT_INTERVAL_SECONDS"
    done
fi

# ─── Enabled ────────────────────────────────────────────────────────────────

wait_for_status_table

last_backup_date=""
last_heartbeat=0
initialized=0
next_init_attempt=0
while :; do
    pitr_refresh_runtime_config || true
    if ! pitr_load_config; then
        now="$(date -u +%s)"
        if [ $((now - last_heartbeat)) -ge "$HEARTBEAT_INTERVAL_SECONDS" ]; then
            record heartbeat false "" "Ожидание корректных S3-настроек из backend" '{"enabled": true}'
            last_heartbeat="$now"
        fi
        sleep "$LOOP_SLEEP_SECONDS"
        continue
    fi

    now="$(date -u +%s)"
    if [ "$initialized" -eq 0 ] && [ "$now" -ge "$next_init_attempt" ]; then
        echo "PITR: repository ${PITR_REPOSITORY}, daily full backup at ${PITR_BACKUP_AT} UTC"
        record heartbeat true "" "started" '{"enabled": true}'
        run_step stanza pgbackrest stanza-create || true
        if run_step check pgbackrest check; then
            if ! has_backup || needs_recovery_backup; then
                run_step backup pgbackrest backup --type=full || true
            fi
            initialized=1
        else
            echo "PITR: archive check failed; PostgreSQL must run with WAL archiving enabled; retrying in ${INIT_RETRY_SECONDS}s" >&2
            next_init_attempt=$((now + INIT_RETRY_SECONDS))
        fi
    fi

    now="$(date -u +%s)"
    if [ $((now - last_heartbeat)) -ge "$HEARTBEAT_INTERVAL_SECONDS" ]; then
        record heartbeat true "" "alive" '{"enabled": true}'
        last_heartbeat="$now"
        if needs_recovery_backup; then
            echo "PITR: WAL was dropped after the last full backup; taking a recovery backup"
            if run_step check pgbackrest check; then
                run_step backup pgbackrest backup --type=full || true
            fi
        fi
    fi
    today="$(date -u +%Y-%m-%d)"
    if [ "$(date -u +%H:%M)" = "$PITR_BACKUP_AT" ] && [ "$last_backup_date" != "$today" ]; then
        last_backup_date="$today"
        run_step backup pgbackrest backup --type=full || true
        run_step check pgbackrest check || true
        run_step verify pgbackrest verify || true
    fi
    sleep "$LOOP_SLEEP_SECONDS"
done
