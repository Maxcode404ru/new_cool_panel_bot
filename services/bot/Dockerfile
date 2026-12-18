FROM python:3.14-slim AS runtime

WORKDIR /app

RUN apt-get update && \
    apt-get install -y --no-install-recommends --only-upgrade login.defs passwd && \
    rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && \
    python -m pip uninstall -y pip && \
    rm -f /usr/local/bin/pip /usr/local/bin/pip3

COPY . .

# Unprivileged user for running the application. /app/state is the durable
# Stars receipt spool mount point: an empty named volume inherits this
# directory's ownership on first use.
RUN groupadd --gid 1000 bot && \
    useradd --uid 1000 --gid bot --home-dir /app --shell /usr/sbin/nologin bot && \
    mkdir -p /app/state && chmod 0750 /app/state && \
    chown -R bot:bot /app

USER bot

CMD ["python", "main.py"]


# ─── Test image — runtime plus dev-only test dependencies ────────────────────

FROM runtime AS test

USER root
RUN python -m ensurepip --upgrade && \
    python -m pip install --no-cache-dir -r requirements-dev.txt && \
    python -m pip uninstall -y pip && \
    rm -f /usr/local/bin/pip /usr/local/bin/pip3
USER bot

CMD ["python", "-m", "pytest"]
