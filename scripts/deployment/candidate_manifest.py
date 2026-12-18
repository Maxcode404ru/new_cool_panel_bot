#!/usr/bin/env python3
"""Strict schema for the DEV deploy candidate manifest.

The manifest is the only bridge between a successful GitHub Actions run and a
pull-based deployment: it is produced by the final trusted job from the exact
immutable image digests that passed smoke, and the DEV deploy validator refuses
anything malformed, stale, foreign or inconsistent.

Usage:
  candidate_manifest.py create --commit <64hex> --run-id N --run-attempt N \
      --migrations-sha256 <64hex> --image backend=<ref>@sha256:<64hex> ... \
      --redis-digest sha256:<64hex> --site-url URL --bot-username NAME \
      --output candidate.json
  candidate_manifest.py verify --manifest candidate.json [--commit <64hex>] \
      [--run-id N] [--run-attempt N] [--max-age-days 30]

Exit codes: 0 valid, 2 invalid.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timedelta, timezone

SCHEMA_VERSION = 1
REPOSITORY_ID = 1498528414
REPOSITORY_NAME = "MXLXTXFF/ttxvpn"
REPOSITORY_URL = "https://github.com/MXLXTXFF/ttxvpn.git"
REGISTRY_PREFIX = "ghcr.io/mxlxtxff/ttxvpn-"
WORKFLOW_FILE = ".github/workflows/ci.yml"
VERSION = "1.0.0"
DB_SCHEMA_HEAD = "128"
ARCHITECTURE = "amd64"
REDIS_REF = "valkey/valkey:9-alpine"

# service -> image basename. `scheduler` reuses the backend image: both
# Compose services are built from the same Dockerfile/context and differ only
# in their Compose command, which is applied at runtime.
SERVICE_IMAGES = {
    "backend": "backend",
    "scheduler": "backend",
    "bot": "bot",
    "frontend": "frontend",
    "postgres": "database",
    "pgbackrest": "pgbackrest",
}
PUBLIC_FLAVORS = {"dev", "prod"}
DEV_PUBLIC_CONFIG = {
    "flavor": "dev",
    "site_url": "https://vpn-dev.twentur.net",
    "bot_username": "TTXVPNDEVbot",
    "telemetry_disabled": "1",
    "disable_csp": "false",
}

SHA256_RE = re.compile(r"^[0-9a-f]{64}\Z")
DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}\Z")
BOT_USERNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{4,31}\Z")
SITE_URL_RE = re.compile(r"^https://[a-z0-9.-]+(?::[0-9]{1,5})?\Z")

TOP_KEYS = {
    "schema_version", "repository", "source", "workflow", "build",
    "images", "infrastructure", "checks", "created_at",
}
REPOSITORY_KEYS = {"id", "name", "url"}
SOURCE_KEYS = {
    "commit", "branch", "version", "db_schema_head", "migrations_sha256",
}
WORKFLOW_KEYS = {"file", "run_id", "run_attempt"}
BUILD_KEYS = {"architecture", "public_config"}
PUBLIC_KEYS = {
    "flavor", "site_url", "bot_username", "telemetry_disabled",
    "disable_csp", "fingerprint",
}
IMAGE_KEYS = {"ref", "digest"}
INFRA_KEYS = {"redis"}
REDIS_KEYS = {"ref", "digest", "status"}
CHECK_KEYS = {"tests", "smoke", "provenance"}


class InvalidManifest(ValueError):
    pass


def public_config_fingerprint(config: dict) -> str:
    material = {
        key: config[key]
        for key in ("flavor", "site_url", "bot_username", "telemetry_disabled", "disable_csp")
    }
    canonical = json.dumps(material, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def dev_public_config() -> dict:
    config = dict(DEV_PUBLIC_CONFIG)
    config["fingerprint"] = public_config_fingerprint(config)
    return config


def validate_dev_public_config(manifest: dict) -> None:
    """Require the exact owner-confirmed DEV public build fingerprint."""
    public = (manifest.get("build") or {}).get("public_config")
    if not isinstance(public, dict):
        raise InvalidManifest("build.public_config must be an object")
    if public != dev_public_config():
        raise InvalidManifest("public config is not the confirmed DEV flavor fingerprint")


def _exact_keys(value: dict, expected: set[str], where: str) -> None:
    if not isinstance(value, dict):
        raise InvalidManifest(f"{where} must be an object")
    actual = set(value)
    if actual != expected:
        raise InvalidManifest(
            f"{where} keys differ: missing {sorted(expected - actual)}, "
            f"extra {sorted(actual - expected)}"
        )


def _sha256(value: object, where: str) -> str:
    if not isinstance(value, str) or not SHA256_RE.match(value):
        raise InvalidManifest(f"{where} must be 64 lowercase hex characters")
    return value


def _digest(value: object, where: str) -> str:
    if not isinstance(value, str) or not DIGEST_RE.match(value):
        raise InvalidManifest(f"{where} must be sha256:<64 lowercase hex>")
    return value


def _parse_created_at(value: object) -> datetime:
    if not isinstance(value, str):
        raise InvalidManifest("created_at must be a string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise InvalidManifest("created_at is not RFC 3339") from exc
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise InvalidManifest("created_at must be UTC")
    return parsed


def validate_manifest(
    data: object,
    *,
    commit: str | None = None,
    run_id: int | None = None,
    run_attempt: int | None = None,
    workflow_file: str | None = None,
    site_url: str | None = None,
    max_age_days: int = 30,
    now: datetime | None = None,
) -> dict:
    """Validate the complete manifest; raise InvalidManifest on any deviation."""
    _exact_keys(data, TOP_KEYS, "manifest")
    assert isinstance(data, dict)

    if data["schema_version"] != SCHEMA_VERSION:
        raise InvalidManifest("unsupported schema_version")

    repository = data["repository"]
    _exact_keys(repository, REPOSITORY_KEYS, "repository")
    if repository != {"id": REPOSITORY_ID, "name": REPOSITORY_NAME, "url": REPOSITORY_URL}:
        raise InvalidManifest("repository identity is not the canonical project")

    source = data["source"]
    _exact_keys(source, SOURCE_KEYS, "source")
    _sha256(source["commit"], "source.commit")
    if commit is not None and source["commit"] != commit:
        raise InvalidManifest("source.commit differs from the expected commit")
    if source["branch"] != "main":
        raise InvalidManifest("source.branch must be main")
    if source["version"] != VERSION:
        raise InvalidManifest("source.version differs from VERSION")
    if source["db_schema_head"] != DB_SCHEMA_HEAD:
        raise InvalidManifest("source.db_schema_head must be 128")
    _sha256(source["migrations_sha256"], "source.migrations_sha256")

    workflow = data["workflow"]
    _exact_keys(workflow, WORKFLOW_KEYS, "workflow")
    if workflow["file"] != (workflow_file or WORKFLOW_FILE):
        raise InvalidManifest("workflow.file is not the trusted workflow")
    for key, expected in (("run_id", run_id), ("run_attempt", run_attempt)):
        value = workflow[key]
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            raise InvalidManifest(f"workflow.{key} must be a positive integer")
        if expected is not None and value != expected:
            raise InvalidManifest(f"workflow.{key} differs from the expected run")

    build = data["build"]
    _exact_keys(build, BUILD_KEYS, "build")
    if build["architecture"] != ARCHITECTURE:
        raise InvalidManifest("build.architecture must be amd64")

    public = build["public_config"]
    _exact_keys(public, PUBLIC_KEYS, "build.public_config")
    if public["flavor"] not in PUBLIC_FLAVORS:
        raise InvalidManifest("unknown public config flavor")
    if not isinstance(public["site_url"], str) or not SITE_URL_RE.match(public["site_url"]):
        raise InvalidManifest("site_url must be a plain https origin")
    if site_url is not None and public["site_url"] != site_url:
        raise InvalidManifest("site_url differs from the DEV origin")
    if not isinstance(public["bot_username"], str) or not BOT_USERNAME_RE.match(public["bot_username"]):
        raise InvalidManifest("bot_username is not a Telegram username")
    if public["telemetry_disabled"] not in {"0", "1"}:
        raise InvalidManifest("telemetry_disabled must be 0 or 1")
    if public["disable_csp"] not in {"true", "false"}:
        raise InvalidManifest("disable_csp must be true or false")
    if public["flavor"] == "prod" and public["disable_csp"] != "false":
        raise InvalidManifest("a prod flavor cannot disable CSP")
    if public["fingerprint"] != public_config_fingerprint(public):
        raise InvalidManifest("public config fingerprint mismatch")

    images = data["images"]
    _exact_keys(images, set(SERVICE_IMAGES), "images")
    for service, basename in SERVICE_IMAGES.items():
        entry = images[service]
        _exact_keys(entry, IMAGE_KEYS, f"images.{service}")
        if entry["ref"] != REGISTRY_PREFIX + basename:
            raise InvalidManifest(f"images.{service}.ref is not the allowlisted repository")
        _digest(entry["digest"], f"images.{service}.digest")
    if images["scheduler"] != images["backend"]:
        raise InvalidManifest("scheduler must reuse the verified backend digest")
    frontend = images["frontend"]
    if public["flavor"] == "dev" and not frontend["ref"].endswith("ttxvpn-frontend"):
        raise InvalidManifest("frontend repository mismatch")

    infrastructure = data["infrastructure"]
    _exact_keys(infrastructure, INFRA_KEYS, "infrastructure")
    redis = infrastructure["redis"]
    _exact_keys(redis, REDIS_KEYS, "infrastructure.redis")
    if redis["ref"] != REDIS_REF:
        raise InvalidManifest("redis must stay on the observed Valkey image")
    _digest(redis["digest"], "infrastructure.redis.digest")
    if redis["status"] != "observed":
        raise InvalidManifest("redis status must be observed, never auto-updated")

    checks = data["checks"]
    _exact_keys(checks, CHECK_KEYS, "checks")
    if checks != {"tests": True, "smoke": True, "provenance": "github-actions-run-metadata"}:
        raise InvalidManifest("required tests/smoke/provenance checks are not satisfied")

    created = _parse_created_at(data["created_at"])
    reference = now or datetime.now(timezone.utc)
    if created > reference + timedelta(minutes=5):
        raise InvalidManifest("created_at is in the future")
    if created < reference - timedelta(days=max_age_days):
        raise InvalidManifest("manifest is older than the retention window")
    return data


def build_manifest(
    *,
    commit: str,
    run_id: int,
    run_attempt: int,
    migrations_sha256: str,
    images: dict[str, str],
    redis_digest: str,
    site_url: str,
    bot_username: str,
    telemetry_disabled: str = "1",
    disable_csp: str = "false",
    flavor: str = "dev",
    created_at: str | None = None,
) -> dict:
    parsed: dict[str, dict[str, str]] = {}
    for item in images:
        service, _, reference = item.partition("=")
        ref, _, digest = reference.rpartition("@")
        parsed[service] = {"ref": ref, "digest": digest}
    public = {
        "flavor": flavor,
        "site_url": site_url,
        "bot_username": bot_username,
        "telemetry_disabled": telemetry_disabled,
        "disable_csp": disable_csp,
    }
    public["fingerprint"] = public_config_fingerprint(public)
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "repository": {"id": REPOSITORY_ID, "name": REPOSITORY_NAME, "url": REPOSITORY_URL},
        "source": {
            "commit": commit,
            "branch": "main",
            "version": VERSION,
            "db_schema_head": DB_SCHEMA_HEAD,
            "migrations_sha256": migrations_sha256,
        },
        "workflow": {"file": WORKFLOW_FILE, "run_id": run_id, "run_attempt": run_attempt},
        "build": {"architecture": ARCHITECTURE, "public_config": public},
        "images": parsed,
        "infrastructure": {"redis": {"ref": REDIS_REF, "digest": redis_digest, "status": "observed"}},
        "checks": {"tests": True, "smoke": True, "provenance": "github-actions-run-metadata"},
        "created_at": created_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    return validate_manifest(manifest, commit=commit, run_id=run_id, run_attempt=run_attempt)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Candidate manifest schema")
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create")
    create.add_argument("--commit", required=True)
    create.add_argument("--run-id", type=int, required=True)
    create.add_argument("--run-attempt", type=int, required=True)
    create.add_argument("--migrations-sha256", required=True)
    create.add_argument("--image", dest="images", action="append", required=True,
                        help="service=registry/repository@sha256:digest")
    create.add_argument("--redis-digest", required=True)
    create.add_argument("--site-url", required=True)
    create.add_argument("--bot-username", required=True)
    create.add_argument("--telemetry-disabled", default="1")
    create.add_argument("--disable-csp", default="false")
    create.add_argument("--flavor", default="dev")
    create.add_argument("--created-at")
    create.add_argument("--output", required=True)
    verify = sub.add_parser("verify")
    verify.add_argument("--manifest", required=True)
    verify.add_argument("--commit")
    verify.add_argument("--run-id", type=int)
    verify.add_argument("--run-attempt", type=int)
    verify.add_argument("--workflow-file")
    verify.add_argument("--site-url")
    verify.add_argument("--max-age-days", type=int, default=30)
    args = parser.parse_args(argv)
    try:
        if args.command == "create":
            manifest = build_manifest(**{key: value for key, value in vars(args).items()
                                         if key not in {"command", "output"}})
            payload = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
            with open(args.output, "w", encoding="utf-8") as handle:
                handle.write(payload)
            print(f"created {args.output} ({len(payload)} bytes)")
            return 0
        with open(args.manifest, encoding="utf-8") as handle:
            data = json.load(handle)
        validate_manifest(
            data, commit=args.commit, run_id=args.run_id, run_attempt=args.run_attempt,
            workflow_file=args.workflow_file, site_url=args.site_url,
            max_age_days=args.max_age_days,
        )
        print("manifest OK")
        return 0
    except (InvalidManifest, json.JSONDecodeError, OSError) as exc:
        print(f"manifest invalid: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
