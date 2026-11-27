#!/bin/sh
set -eu

DEFAULT_TRUSTED_PROXY_NETWORKS="127.0.0.0/8,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,::1/128,fc00::/7"

python -m scripts.preflight

if [ "${CLOUDFLARE_PROXY_ENABLED:-false}" = "true" ]; then
    CLOUDFLARE_PROXY_NETWORKS="$(python -m app.services.cloudflare_ips)"
    export CLOUDFLARE_PROXY_NETWORKS
    TRUSTED_PROXY_NETWORKS="${TRUSTED_PROXY_NETWORKS-$DEFAULT_TRUSTED_PROXY_NETWORKS},${CLOUDFLARE_PROXY_NETWORKS}"
else
    CLOUDFLARE_PROXY_NETWORKS=""
    TRUSTED_PROXY_NETWORKS="${TRUSTED_PROXY_NETWORKS-$DEFAULT_TRUSTED_PROXY_NETWORKS}"
fi
export TRUSTED_PROXY_NETWORKS

alembic upgrade head
exec uvicorn app.main:app \
    --host 0.0.0.0 \
    --port 8080 \
    --workers "${BACKEND_WORKERS:-1}" \
    --timeout-keep-alive "${BACKEND_KEEP_ALIVE_TIMEOUT_SECONDS:-75}" \
    --timeout-graceful-shutdown "${SHUTDOWN_GRACEFUL_TIMEOUT:-60}" \
    --no-proxy-headers
