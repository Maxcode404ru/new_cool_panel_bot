#!/usr/bin/env python3
"""Tests for smoke.py argument and manifest handling; no Docker is started.

Run with: python3 scripts/deployment/test_smoke.py
"""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("smoke", HERE / "smoke.py")
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules["smoke"] = MODULE
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)

DIGEST = "sha256:" + "a" * 64


class SmokeTests(unittest.TestCase):
    def test_accepts_allowlisted_digests(self) -> None:
        images = {"backend": f"ghcr.io/mxlxtxff/ttxvpn-backend@{DIGEST}"}
        self.assertEqual(MODULE.validate_images(images), images)

    def test_rejects_mutable_tag(self) -> None:
        with self.assertRaises(MODULE.SmokeError):
            MODULE.validate_images({"backend": "ghcr.io/mxlxtxff/ttxvpn-backend:latest"})

    def test_rejects_foreign_registry(self) -> None:
        with self.assertRaises(MODULE.SmokeError):
            MODULE.validate_images({"backend": f"docker.io/attacker/backend@{DIGEST}"})

    def test_rejects_infrastructure_override(self) -> None:
        with self.assertRaises(MODULE.SmokeError):
            MODULE.validate_images({"redis": f"ghcr.io/mxlxtxff/ttxvpn-redis@{DIGEST}"})

    def test_override_is_image_only(self) -> None:
        text = MODULE.render_override({"backend": f"ghcr.io/mxlxtxff/ttxvpn-backend@{DIGEST}"})
        self.assertIn("services:", text)
        self.assertIn("@sha256:", text)
        self.assertNotIn("environment", text)
        self.assertNotIn("volumes", text)

    def test_override_pins_redis_by_digest(self) -> None:
        digest = "sha256:" + "b" * 64
        text = MODULE.render_override(
            {"backend": f"ghcr.io/mxlxtxff/ttxvpn-backend@{DIGEST}"}, redis_digest=digest
        )
        self.assertIn(f"valkey/valkey:9-alpine@{digest}", text)

    def test_override_rejects_malformed_redis_digest(self) -> None:
        with self.assertRaises(MODULE.SmokeError):
            MODULE.render_override(
                {"backend": f"ghcr.io/mxlxtxff/ttxvpn-backend@{DIGEST}"},
                redis_digest="sha256:xyz",
            )

    def test_compose_requires_isolated_project(self) -> None:
        override = Path("/tmp/override.yml")
        with self.assertRaises(MODULE.SmokeError):
            MODULE.compose_argv("ttxvpn", Path("/tmp/env"), override, "up")
        argv = MODULE.compose_argv("ttxvpn-ci-smoke-1-2", Path("/tmp/env"), override, "up")
        self.assertIn("--project-name", argv)
        self.assertIn("compose.test.yml", argv)


if __name__ == "__main__":
    unittest.main()
