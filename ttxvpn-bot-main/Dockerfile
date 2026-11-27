FROM python:3.14-slim AS runtime

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Unprivileged user for running the application
RUN groupadd --gid 1000 bot && \
    useradd --uid 1000 --gid bot --home-dir /app --shell /usr/sbin/nologin bot && \
    chown -R bot:bot /app

USER bot

CMD ["python", "main.py"]


# ─── Test image — runtime plus dev-only test dependencies ────────────────────

FROM runtime AS test

USER root
RUN pip install --no-cache-dir -r requirements-dev.txt
USER bot

CMD ["python", "-m", "pytest"]
