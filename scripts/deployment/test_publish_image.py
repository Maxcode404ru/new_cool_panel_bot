#!/usr/bin/env python3
"""Tests for publish_image.py; no Docker or registry call is made.

Run with: python3 scripts/deployment/test_publish_image.py
"""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("publish_image", HERE / "publish_image.py")
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules["publish_image"] = MODULE
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)

COMMIT = "a" * 64
BACKEND = "ghcr.io/mxlxtxff/ttxvpn-backend"
FRONTEND = "ghcr.io/mxlxtxff/ttxvpn-frontend"


def fake_run(returncode: int, output: str = ""):
    calls = []

    def run(argv, **_kwargs):
        calls.append(argv)
        return SimpleNamespace(returncode=returncode, stdout=output, stderr=output)

    return run, calls


class PublishTests(unittest.TestCase):
    def test_accepts_backend_immutable_tag(self) -> None:
        MODULE.validate(BACKEND, f"git-{COMMIT}")

    def test_accepts_frontend_dev_flavor_and_attempt(self) -> None:
        MODULE.validate(FRONTEND, f"git-{COMMIT}-dev-r2")

    def test_rejects_foreign_repository(self) -> None:
        with self.assertRaises(MODULE.PublishError):
            MODULE.validate("ghcr.io/attacker/backend", f"git-{COMMIT}")

    def test_rejects_mutable_tag(self) -> None:
        for tag in ("latest", "v1.0.0", f"git-{COMMIT[:40]}", "git-" + "A" * 64):
            with self.assertRaises(MODULE.PublishError):
                MODULE.validate(BACKEND, tag)

    def test_rejects_dev_suffix_on_backend(self) -> None:
        with self.assertRaises(MODULE.PublishError):
            MODULE.validate(BACKEND, f"git-{COMMIT}-dev")

    def test_rejects_missing_dev_suffix_on_frontend(self) -> None:
        with self.assertRaises(MODULE.PublishError):
            MODULE.validate(FRONTEND, f"git-{COMMIT}")

    def test_existing_remote_tag_is_refused(self) -> None:
        run, _calls = fake_run(0)
        self.assertFalse(MODULE.remote_tag_absent(BACKEND, f"git-{COMMIT}", run=run))

    def test_absent_remote_tag_is_allowed(self) -> None:
        run, _calls = fake_run(1, "ERROR: not found")
        self.assertTrue(MODULE.remote_tag_absent(BACKEND, f"git-{COMMIT}", run=run))

    def test_push_progress_never_reaches_stdout(self) -> None:
        calls = []

        def runner(argv, **kwargs):
            calls.append((argv, kwargs))
            if "imagetools" in argv:
                return SimpleNamespace(returncode=1, stdout="", stderr="not found")
            if "inspect" in argv:
                return SimpleNamespace(
                    returncode=0, stdout=f"{BACKEND}@{'sha256:' + 'b' * 64}\n", stderr=""
                )
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        digest = MODULE.publish(f"{BACKEND}:candidate", BACKEND, f"git-{COMMIT}", runner=runner)
        self.assertEqual(digest, "sha256:" + "b" * 64)
        push = [kwargs for argv, kwargs in calls if argv[1] == "push"][0]
        self.assertEqual(push["stdout"], sys.stderr)
        self.assertEqual(push["stderr"], sys.stderr)

    def test_network_error_is_not_treated_as_absent(self) -> None:
        run, _calls = fake_run(1, "dial tcp: i/o timeout")
        with self.assertRaises(MODULE.PublishError):
            MODULE.remote_tag_absent(BACKEND, f"git-{COMMIT}", run=run)


if __name__ == "__main__":
    unittest.main()
