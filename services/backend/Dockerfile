FROM python:3.14-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc libpq-dev curl gnupg ca-certificates 7zip && \
    curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc | gpg --dearmor -o /usr/share/keyrings/postgresql-keyring.gpg && \
    . /etc/os-release && \
    echo "deb [signed-by=/usr/share/keyrings/postgresql-keyring.gpg] http://apt.postgresql.org/pub/repos/apt ${VERSION_CODENAME}-pgdg main" > /etc/apt/sources.list.d/pgdg.list && \
    apt-get update && \
    apt-get install -y --no-install-recommends postgresql-client-18 && \
    apt-get install -y --no-install-recommends --only-upgrade login.defs passwd && \
    apt-get purge -y curl gnupg && apt-get autoremove -y && \
    rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && \
    python -m pip uninstall -y pip && \
    rm -f /usr/local/bin/pip /usr/local/bin/pip3

COPY . .

RUN groupadd --gid 1000 backend && \
    useradd --uid 1000 --gid backend --home-dir /app --shell /usr/sbin/nologin backend && \
    mkdir -p /app/backups /app/logs/archive && \
    chown -R backend:backend /app

USER backend

CMD ["sh", "/app/scripts/start.sh"]
