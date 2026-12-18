#!/usr/bin/env python3
"""Tests for candidate_manifest.py with synthetic digests only.

Run with: python3 scripts/deployment/test_candidate_manifest.py
"""

from __future__ import annotations

import copy
import importlib.util
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPT = Path(__file__).resolve().with_name("candidate_manifest.py")
SPEC = importlib.util.spec_from_file_location("candidate_manifest", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)

COMMIT = "a" * 64
MIGRATIONS = "b" * 64
DIGEST = "sha256:" + "c" * 64
NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)


def valid_manifest() -> dict:
    manifest = MODULE.build_manifest(
        commit=COMMIT,
        run_id=42,
        run_attempt=1,
        migrations_sha256=MIGRATIONS,
        images=[
            f"backend=ghcr.io/mxlxtxff/ttxvpn-backend@{DIGEST}",
            f"scheduler=ghcr.io/mxlxtxff/ttxvpn-backend@{DIGEST}",
            f"bot=ghcr.io/mxlxtxff/ttxvpn-bot@{DIGEST}",
            f"frontend=ghcr.io/mxlxtxff/ttxvpn-frontend@{DIGEST}",
            f"postgres=ghcr.io/mxlxtxff/ttxvpn-database@{DIGEST}",
            f"pgbackrest=ghcr.io/mxlxtxff/ttxvpn-pgbackrest@{DIGEST}",
        ],
        redis_digest=DIGEST,
        site_url="https://vpn-dev.twentur.net",
        bot_username="TTXVPNDEVbot",
        created_at=NOW.strftime("%Y-%m-%dT%H:%M:%SZ"),
    )
    return manifest


class ManifestTests(unittest.TestCase):
    def assertInvalid(self, manifest: dict, **kwargs) -> None:
        with self.assertRaises(MODULE.InvalidManifest):
            MODULE.validate_manifest(manifest, now=NOW, **kwargs)

    def test_valid_manifest(self) -> None:
        manifest = valid_manifest()
        MODULE.validate_manifest(
            manifest, commit=COMMIT, run_id=42, run_attempt=1,
            site_url="https://vpn-dev.twentur.net", now=NOW,
        )

    def test_rejects_uppercase_commit(self) -> None:
        manifest = valid_manifest()
        manifest["source"]["commit"] = COMMIT.upper()
        self.assertInvalid(manifest)

    def test_rejects_short_commit(self) -> None:
        manifest = valid_manifest()
        manifest["source"]["commit"] = COMMIT[:40]
        self.assertInvalid(manifest)

    def test_rejects_foreign_repository(self) -> None:
        manifest = valid_manifest()
        manifest["repository"]["id"] = 1
        self.assertInvalid(manifest)

    def test_rejects_extra_key(self) -> None:
        manifest = valid_manifest()
        manifest["command"] = "docker compose up"
        self.assertInvalid(manifest)

    def test_rejects_missing_service(self) -> None:
        manifest = valid_manifest()
        del manifest["images"]["bot"]
        self.assertInvalid(manifest)

    def test_rejects_scheduler_diverging_from_backend(self) -> None:
        manifest = valid_manifest()
        manifest["images"]["scheduler"]["digest"] = "sha256:" + "d" * 64
        self.assertInvalid(manifest)

    def test_rejects_foreign_registry(self) -> None:
        manifest = valid_manifest()
        manifest["images"]["backend"]["ref"] = "docker.io/attacker/backend"
        manifest["images"]["scheduler"]["ref"] = "docker.io/attacker/backend"
        self.assertInvalid(manifest)

    def test_rejects_invalid_digest(self) -> None:
        manifest = valid_manifest()
        manifest["images"]["bot"]["digest"] = "sha256:xyz"
        self.assertInvalid(manifest)

    def test_rejects_digest_or_commit_with_trailing_newline(self) -> None:
        manifest = valid_manifest()
        manifest["images"]["bot"]["digest"] += "\n"
        self.assertInvalid(manifest)
        manifest = valid_manifest()
        manifest["source"]["commit"] += "\n"
        self.assertInvalid(manifest)

    def test_rejects_fingerprint_mismatch(self) -> None:
        manifest = valid_manifest()
        manifest["build"]["public_config"]["site_url"] = "https://prod.example.invalid"
        self.assertInvalid(manifest)

    def test_rejects_prod_flavor_without_csp(self) -> None:
        manifest = valid_manifest()
        public = manifest["build"]["public_config"]
        public["flavor"] = "prod"
        public["disable_csp"] = "true"
        public["fingerprint"] = MODULE.public_config_fingerprint(public)
        self.assertInvalid(manifest)

    def test_dev_public_config_requires_confirmed_username_and_flavor(self) -> None:
        manifest = valid_manifest()
        MODULE.validate_dev_public_config(manifest)
        for field, value in (
            ("flavor", "prod"),
            ("bot_username", "TTXVPNbot"),
            ("site_url", "https://vpn.twentur.net"),
            ("telemetry_disabled", "0"),
            ("disable_csp", "true"),
        ):
            changed = copy.deepcopy(manifest)
            public = changed["build"]["public_config"]
            public[field] = value
            public["fingerprint"] = MODULE.public_config_fingerprint(public)
            with self.assertRaises(MODULE.InvalidManifest):
                MODULE.validate_dev_public_config(changed)

    def test_dev_public_config_rejects_foreign_fingerprint(self) -> None:
        manifest = valid_manifest()
        manifest["build"]["public_config"]["bot_username"] = "TTXVPNDEVbot2"
        with self.assertRaises(MODULE.InvalidManifest):
            MODULE.validate_dev_public_config(manifest)

    def test_rejects_stale_manifest(self) -> None:
        manifest = valid_manifest()
        manifest["created_at"] = (NOW - timedelta(days=31)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertInvalid(manifest)

    def test_rejects_future_manifest(self) -> None:
        manifest = valid_manifest()
        manifest["created_at"] = (NOW + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertInvalid(manifest)

    def test_rejects_failed_checks(self) -> None:
        manifest = valid_manifest()
        manifest["checks"]["smoke"] = False
        self.assertInvalid(manifest)

    def test_rejects_changed_infrastructure(self) -> None:
        manifest = valid_manifest()
        manifest["infrastructure"]["redis"]["ref"] = "valkey/valkey:9"
        self.assertInvalid(manifest)

    def test_rejects_wrong_run(self) -> None:
        manifest = valid_manifest()
        self.assertInvalid(manifest, run_id=43)

    def test_rejects_other_workflow(self) -> None:
        manifest = valid_manifest()
        self.assertInvalid(manifest, workflow_file=".github/workflows/other.yml")

    def test_rejects_wrong_site(self) -> None:
        manifest = valid_manifest()
        self.assertInvalid(manifest, site_url="https://vpn.twentur.net")

    def test_cli_rejects_malformed_json(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            path.write_text("{not json", encoding="utf-8")
            self.assertEqual(
                MODULE.main(["verify", "--manifest", str(path)]),
                2,
            )

    def test_cli_create_round_trip(self) -> None:
        images = [
            f"backend=ghcr.io/mxlxtxff/ttxvpn-backend@{DIGEST}",
            f"scheduler=ghcr.io/mxlxtxff/ttxvpn-backend@{DIGEST}",
            f"bot=ghcr.io/mxlxtxff/ttxvpn-bot@{DIGEST}",
            f"frontend=ghcr.io/mxlxtxff/ttxvpn-frontend@{DIGEST}",
            f"postgres=ghcr.io/mxlxtxff/ttxvpn-database@{DIGEST}",
            f"pgbackrest=ghcr.io/mxlxtxff/ttxvpn-pgbackrest@{DIGEST}",
        ]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "candidate.json"
            argv = [
                "create", "--commit", COMMIT, "--run-id", "42", "--run-attempt", "1",
                "--migrations-sha256", MIGRATIONS, "--redis-digest", DIGEST,
                "--site-url", "https://vpn-dev.twentur.net",
                "--bot-username", "TTXVPNDEVbot", "--output", str(output),
                "--created-at", NOW.strftime("%Y-%m-%dT%H:%M:%SZ"),
            ]
            for image in images:
                argv.extend(["--image", image])
            self.assertEqual(MODULE.main(argv), 0)
            data = json.loads(output.read_text(encoding="utf-8"))
            MODULE.validate_manifest(
                data, commit=COMMIT, run_id=42, run_attempt=1,
                site_url="https://vpn-dev.twentur.net", now=NOW,
            )

    def test_cli_accepts_valid_file(self) -> None:
        manifest = valid_manifest()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            path.write_text(json.dumps(manifest), encoding="utf-8")
            self.assertEqual(
                MODULE.main([
                    "verify", "--manifest", str(path), "--commit", COMMIT,
                    "--run-id", "42", "--run-attempt", "1",
                ]),
                0,
            )


if __name__ == "__main__":
    unittest.main()
