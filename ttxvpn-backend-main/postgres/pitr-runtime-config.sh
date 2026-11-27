#!/bin/sh

PITR_CONFIG_FILE="${PITR_CONFIG_FILE:-/var/run/pitr/pitr.env}"

pitr_refresh_runtime_config() {
    [ -n "${BACKEND_URL:-}" ] || return 1
    [ -n "${PITR_CONFIG_API_KEY:-}" ] || return 1

    response="$(curl -fsS --connect-timeout 5 --max-time 15 \
        -H "X-PITR-Config-Key: ${PITR_CONFIG_API_KEY}" \
        "${BACKEND_URL%/}/api/system/pitr-config" 2>/dev/null)" || return 1
    if ! printf '%s' "$response" | jq -e '.configured == true' >/dev/null 2>&1; then
        rm -f "$PITR_CONFIG_FILE"
        return 1
    fi

    config_dir="${PITR_CONFIG_FILE%/*}"
    mkdir -p "$config_dir"
    tmp_file="${PITR_CONFIG_FILE}.tmp.$$"
    printf '%s' "$response" | jq -r '
        "PITR_S3_URL=" + (.s3_url | @sh),
        "PITR_S3_BUCKET=" + (.s3_bucket | @sh),
        "PITR_S3_ACCESS=" + (.s3_access | @sh),
        "PITR_S3_SECRET=" + (.s3_secret | @sh),
        "PITR_S3_REGION=" + (.s3_region | @sh)
    ' > "$tmp_file" || {
        rm -f "$tmp_file"
        return 1
    }
    chmod 600 "$tmp_file"
    mv -f "$tmp_file" "$PITR_CONFIG_FILE"
}

pitr_load_runtime_config() {
    [ -r "$PITR_CONFIG_FILE" ] || return 1
    . "$PITR_CONFIG_FILE"
}
