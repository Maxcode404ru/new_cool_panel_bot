#!/bin/sh

. /usr/local/bin/pitr-runtime-config.sh

# ─── Switch ─────────────────────────────────────────────────────────────────

pitr_is_enabled() {
    case "$(printf '%s' "${PITR_ENABLED:-false}" | tr '[:upper:]' '[:lower:]')" in
        true | 1 | yes | on) return 0 ;;
        *) return 1 ;;
    esac
}

# ─── Validation ─────────────────────────────────────────────────────────────

pitr_fail() {
    PITR_CONFIG_ERROR="$1"
    return 1
}

pitr_require_value() {
    [ -n "$1" ] || pitr_fail "$2 is empty"
}

pitr_require_int() {
    case "$1" in
        '' | *[!0-9]*) pitr_fail "$4 must be an integer"; return 1 ;;
    esac
    if [ "$1" -lt "$2" ] || [ "$1" -gt "$3" ]; then
        pitr_fail "$4 must be between $2 and $3"
        return 1
    fi
}

# ─── Configuration ──────────────────────────────────────────────────────────

pitr_load_config() {
    PITR_CONFIG_ERROR=""
    pitr_load_runtime_config || true
    pitr_require_value "${PITR_CIPHER_PASS:-}" PITR_CIPHER_PASS || return 1
    pitr_require_value "${PITR_S3_URL:-}" S3_BACKUP_URL || return 1
    pitr_require_value "${PITR_S3_BUCKET:-}" S3_BACKUP_BUCKET || return 1
    pitr_require_value "${PITR_S3_ACCESS:-}" S3_BACKUP_ACCESS || return 1
    pitr_require_value "${PITR_S3_SECRET:-}" S3_BACKUP_SECRET || return 1
    pitr_require_value "${PITR_S3_REGION:-}" S3_BACKUP_REGION || return 1
    pitr_require_value "${POSTGRES_USER:-}" POSTGRES_USER || return 1
    pitr_require_value "${POSTGRES_DB:-}" POSTGRES_DB || return 1

    pitr_dir="${PITR_S3_DIR:-ttxvpn-pitr}"
    case "$pitr_dir" in
        '' | *[!A-Za-z0-9._-]*)
            pitr_fail "PITR_S3_DIR may contain only letters, digits, dots, underscores and hyphens"
            return 1
            ;;
    esac
    if [ -n "${S3_BACKUP_BUCKET_DIR:-}" ]; then
        case "$pitr_dir" in
            "${S3_BACKUP_BUCKET_DIR}"*)
                pitr_fail "PITR_S3_DIR must not start with S3_BACKUP_BUCKET_DIR"
                return 1
                ;;
        esac
    fi

    pitr_retention_days="${PITR_RETENTION_DAYS:-1}"
    pitr_require_int "$pitr_retention_days" 1 30 PITR_RETENTION_DAYS || return 1
    PITR_ARCHIVE_TIMEOUT="${PITR_ARCHIVE_TIMEOUT_SECONDS:-60}"
    pitr_require_int "$PITR_ARCHIVE_TIMEOUT" 30 3600 PITR_ARCHIVE_TIMEOUT_SECONDS || return 1
    pitr_queue_gb="${PITR_QUEUE_MAX_GB:-100}"
    pitr_require_int "$pitr_queue_gb" 1 10000 PITR_QUEUE_MAX_GB || return 1
    PITR_BACKUP_AT="${PITR_BACKUP_TIME:-02:00}"
    case "$PITR_BACKUP_AT" in
        [01][0-9]:[0-5][0-9] | 2[0-3]:[0-5][0-9]) ;;
        *) pitr_fail "PITR_BACKUP_TIME must be HH:MM in UTC"; return 1 ;;
    esac

    pitr_endpoint="${PITR_S3_URL#*://}"
    pitr_endpoint="${pitr_endpoint%%/*}"
    pitr_host="${pitr_endpoint%%:*}"
    pitr_port=443
    case "$pitr_endpoint" in
        *:*) pitr_port="${pitr_endpoint##*:}" ;;
    esac
    pitr_require_value "$pitr_host" "S3_BACKUP_URL host" || return 1
    pitr_require_int "$pitr_port" 1 65535 "S3_BACKUP_URL port" || return 1

    export PGBACKREST_STANZA=ttxvpn
    export PGBACKREST_PG1_PATH="${PGDATA:-/var/lib/postgresql/18/docker}"
    export PGBACKREST_PG1_SOCKET_PATH=/var/run/postgresql
    export PGBACKREST_PG1_USER="$POSTGRES_USER"
    export PGBACKREST_PG1_DATABASE="$POSTGRES_DB"
    export PGBACKREST_REPO1_TYPE=s3
    export PGBACKREST_REPO1_S3_ENDPOINT="$pitr_host"
    export PGBACKREST_REPO1_STORAGE_PORT="$pitr_port"
    export PGBACKREST_REPO1_S3_BUCKET="$PITR_S3_BUCKET"
    export PGBACKREST_REPO1_S3_REGION="$PITR_S3_REGION"
    export PGBACKREST_REPO1_S3_KEY="$PITR_S3_ACCESS"
    export PGBACKREST_REPO1_S3_KEY_SECRET="$PITR_S3_SECRET"
    export PGBACKREST_REPO1_S3_URI_STYLE=path
    export PGBACKREST_REPO1_PATH="/$pitr_dir"
    export PGBACKREST_REPO1_CIPHER_TYPE=aes-256-cbc
    export PGBACKREST_REPO1_CIPHER_PASS="$PITR_CIPHER_PASS"
    export PGBACKREST_REPO1_RETENTION_FULL_TYPE=time
    export PGBACKREST_REPO1_RETENTION_FULL="$pitr_retention_days"
    export PGBACKREST_ARCHIVE_PUSH_QUEUE_MAX="$((pitr_queue_gb * 1024 * 1024 * 1024))"
    export PGBACKREST_COMPRESS_TYPE=gz
    export PGBACKREST_LOG_LEVEL_CONSOLE=info
    export PGBACKREST_LOG_LEVEL_FILE=off
    export PGBACKREST_LOCK_PATH=/tmp/pgbackrest
    PITR_REPOSITORY="s3://${PITR_S3_BUCKET}/${pitr_dir}"
}
