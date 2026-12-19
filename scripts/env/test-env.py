#!/usr/bin/env python3
"""Print a synthetic environment for an isolated run of the root Compose.

Reads the tracked template, replaces every <REQUIRED> placeholder with a
synthetic (non-secret) fixture value and applies test-only overrides. The
output is written to a temporary file outside the repository; never use it
with live volumes or networks.

Usage: python3 scripts/env/test-env.py > /tmp/opencode/ttxvpn-test.env
"""

from __future__ import annotations

import base64
import hashlib
import re
import sys
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parents[2] / ".env.example"

REQUIRED = {
    "POSTGRES_PASSWORD": "stage05-test-postgres-password",
    "INTERNAL_API_KEY": "stage05-test-internal-api-key-0000000000",
    "ALLOWED_ORIGINS": "https://stage05.test.invalid",
    "BOT_TOKEN": "123456789:" + "A" * 35,
    "OWNER_ID": "100000001",
    "JWT_SECRET": "stage05-test-jwt-secret-" + "j" * 40,
    "NEXT_PUBLIC_SITE_URL": "https://stage05.test.invalid",
    "BOT_USERNAME": "Stage05TestBot",
}

OVERRIDES = {
    "POSTGRES_USER": "ttxvpn_test",
    "POSTGRES_DB": "ttxvpn_test",
    "REDIS_ENABLED": "true",
    "REDIS_URL": "redis://redis:6379/0",
    "NEXT_PUBLIC_BOT_USERNAME": "Stage05TestBot",
    "EXCHANGE_RATE_SYNC_ENABLED": "false",
    "ABUSE_CHECK_ENABLED": "false",
    "REMNAWAVE_NODE_SYNC_ENABLED": "false",
    "REMNAWAVE_SESSION_SYNC_ENABLED": "false",
    "BOT_BLOCKED_CHECK_ENABLED": "false",
    "DATABASE_BACKUP_ENABLED": "false",
    "PITR_ENABLED": "false",
    "PLAN_SYNC_INTERVAL_SECONDS": "3600",
}

NAME_RE = re.compile(r"^([A-Z][A-Z0-9_]*)=(.*)$")


def synthetic_key(name: str) -> str:
    digest = hashlib.sha256(("stage05-test:" + name).encode()).digest()
    return base64.b64encode(digest).decode()


def main() -> int:
    lines = ["# Synthetic Stage 05 isolated test environment. No real values."]
    unresolved: list[str] = []
    for line in TEMPLATE.read_text(encoding="utf-8").splitlines():
        if not line:
            lines.append("")
            continue
        match = NAME_RE.match(line)
        if not match:
            lines.append(line)
            continue
        name, value = match.group(1), match.group(2)
        if name in OVERRIDES:
            value = OVERRIDES[name]
        elif value == "<REQUIRED>":
            if name.startswith("APP_ENCRYPTION_KEY_"):
                value = synthetic_key(name)
            elif name in REQUIRED:
                value = REQUIRED[name]
            else:
                unresolved.append(name)
                value = "UNRESOLVED"
        lines.append(f"{name}={value}")
    if unresolved:
        print(f"missing synthetic fixtures for: {', '.join(unresolved)}", file=sys.stderr)
        return 2
    sys.stdout.write("\n".join(lines).rstrip("\n") + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
