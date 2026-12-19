#!/usr/bin/env python3
"""Check that the root template, Compose file and service allowlists agree.

Prints only variable names and counts, never values.

Checks:
- every template variable is used by Compose interpolation, delivered to at
  least one service, or listed as a documented legacy setting;
- service allowlists do not leak secrets across ownership boundaries;
- the template has no duplicate names.

Exit codes: 0 OK, 2 mismatch.
"""

from __future__ import annotations

import argparse
import re
import sys

import yaml

INTERPOLATION_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)")

# Consumed by the Compose CLI itself, not by a service or an interpolation.
COMPOSE_BUILTIN = {"COMPOSE_PROFILES"}

# Present in the live environment but read by no current runtime code.
LEGACY_NO_CONSUMER = {
    "LOG_ROTATION_TIME",
    "DATABASE_BACKUP_TIME",
    "LOG_BACKUP_DIR",
}

# Secret families with exactly one allowed owner set.
SECRET_FAMILIES = {
    "APP_ENCRYPTION_KEY_": {"backend", "scheduler"},
}

FORBIDDEN = {
    "frontend": {
        "POSTGRES_PASSWORD", "POSTGRES_USER", "PITR_CIPHER_PASS", "PITR_CONFIG_API_KEY",
        "BOT_TOKEN", "APP_ENCRYPTION_KEY_AUTH", "APP_ENCRYPTION_KEY_TELEGRAM",
        "APP_ENCRYPTION_KEY_PAYMENTS", "APP_ENCRYPTION_KEY_STORAGE",
        "APP_ENCRYPTION_KEY_INTEGRATIONS", "APP_ENCRYPTION_KEY_SESSION",
        "DATABASE_URL", "REDIS_PASSWORD",
    },
    "bot": {
        "POSTGRES_PASSWORD", "POSTGRES_USER", "PITR_CIPHER_PASS", "PITR_CONFIG_API_KEY",
        "JWT_SECRET", "APP_ENCRYPTION_KEY_AUTH", "APP_ENCRYPTION_KEY_TELEGRAM",
        "APP_ENCRYPTION_KEY_PAYMENTS", "APP_ENCRYPTION_KEY_STORAGE",
        "APP_ENCRYPTION_KEY_INTEGRATIONS", "APP_ENCRYPTION_KEY_SESSION",
        "DATABASE_URL", "REDIS_PASSWORD",
    },
    "postgres": {
        "JWT_SECRET", "INTERNAL_API_KEY", "BOT_TOKEN", "APP_ENCRYPTION_KEY_AUTH",
        "PITR_CONFIG_API_KEY", "REDIS_PASSWORD",
    },
    "redis": {
        "POSTGRES_PASSWORD", "JWT_SECRET", "INTERNAL_API_KEY", "BOT_TOKEN",
        "APP_ENCRYPTION_KEY_AUTH", "PITR_CIPHER_PASS", "PITR_CONFIG_API_KEY",
    },
    "pgbackrest": {
        "POSTGRES_PASSWORD", "JWT_SECRET", "INTERNAL_API_KEY", "BOT_TOKEN",
        "APP_ENCRYPTION_KEY_AUTH", "REDIS_PASSWORD",
    },
    "telegram-bot-api": {"POSTGRES_PASSWORD", "JWT_SECRET", "INTERNAL_API_KEY", "BOT_TOKEN"},
}


def template_names(path: str) -> list[str]:
    names: list[str] = []
    for line in open(path, encoding="utf-8"):
        match = re.match(r"^([A-Z][A-Z0-9_]*)=", line)
        if match:
            names.append(match.group(1))
    return names


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--template", default=".env.example")
    parser.add_argument("--compose", default="docker-compose.yml")
    args = parser.parse_args()

    names = template_names(args.template)
    duplicates = sorted({name for name in names if names.count(name) > 1})
    text = open(args.compose, encoding="utf-8").read()
    document = yaml.safe_load(text)
    services = document.get("services", {}) or {}
    delivered: dict[str, set[str]] = {}
    for service, config in services.items():
        environment = (config or {}).get("environment") or {}
        if isinstance(environment, list):
            environment = {str(item).split("=", 1)[0]: "" for item in environment}
        delivered[service] = {str(name) for name in environment}

    interpolated = set(INTERPOLATION_RE.findall(text))
    any_service = set().union(*delivered.values()) if delivered else set()
    uncovered = sorted(set(names) - interpolated - any_service - LEGACY_NO_CONSUMER - COMPOSE_BUILTIN)
    unknown_legacy = sorted(LEGACY_NO_CONSUMER - set(names))

    problems: list[str] = []
    if duplicates:
        problems.append(f"duplicate template variables: {', '.join(duplicates)}")
    if uncovered:
        problems.append(f"template variables with no consumer: {', '.join(uncovered)}")
    if unknown_legacy:
        problems.append(f"documented legacy variables missing from the template: {', '.join(unknown_legacy)}")
    for service, forbidden in FORBIDDEN.items():
        leaked = sorted(forbidden & delivered.get(service, set()))
        if leaked:
            problems.append(f"{service} receives out-of-boundary variables: {', '.join(leaked)}")
    for service, service_names in delivered.items():
        for prefix, allowed in SECRET_FAMILIES.items():
            if service in allowed:
                continue
            leaked = sorted(name for name in service_names if name.startswith(prefix))
            if leaked:
                problems.append(f"{service} receives secret-family variables: {', '.join(leaked)}")
    with_env_file = sorted(service for service, config in services.items() if (config or {}).get("env_file"))
    if with_env_file:
        problems.append(f"services still use env_file: {', '.join(with_env_file)}")

    print(f"template variables: {len(names)} unique {len(set(names))}")
    print(f"services: {len(services)}; interpolated names: {len(interpolated)}; delivered names: {len(any_service)}")
    for service in sorted(delivered):
        print(f"  {service}: {len(delivered[service])} env names")
    if problems:
        for problem in problems:
            print(f"MISMATCH: {problem}", file=sys.stderr)
        return 2
    print("OK: every template variable has a consumer or is documented legacy; no boundary leak")
    return 0


if __name__ == "__main__":
    sys.exit(main())
