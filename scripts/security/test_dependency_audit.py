#!/usr/bin/env python3
"""Tests for dependency_audit.py with synthetic reports.

Run with: python3 scripts/security/test_dependency_audit.py
"""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("dependency_audit", HERE / "dependency_audit.py")
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules["dependency_audit"] = MODULE
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)

REQUIREMENTS = "services/backend/requirements.txt"


def report(*vulns: tuple[str, str, str]) -> dict:
    dependencies = {}
    for package, version, vuln_id in vulns:
        dependencies.setdefault((package, version), []).append({"id": vuln_id})
    return {
        "dependencies": [
            {"name": package, "version": version, "vulns": items}
            for (package, version), items in dependencies.items()
        ]
    }


def baseline(*vulns: tuple[str, str, str]) -> dict:
    return {
        (REQUIREMENTS, package, version, vuln_id): {
            "requirements": REQUIREMENTS,
            "package": package,
            "version": version,
            "id": vuln_id,
            "reason": "synthetic",
        }
        for package, version, vuln_id in vulns
    }


class AuditTests(unittest.TestCase):
    def test_accepts_exact_baseline(self) -> None:
        entries = baseline(("aiohttp", "3.14.2", "PYSEC-1"))
        new, stale = MODULE.evaluate(
            report(("aiohttp", "3.14.2", "PYSEC-1")), entries, REQUIREMENTS
        )
        self.assertEqual((new, stale), ([], []))

    def test_new_advisory_fails(self) -> None:
        entries = baseline(("aiohttp", "3.14.2", "PYSEC-1"))
        new, _stale = MODULE.evaluate(
            report(("aiohttp", "3.14.2", "PYSEC-1"), ("aiohttp", "3.14.2", "PYSEC-2")),
            entries, REQUIREMENTS,
        )
        self.assertEqual([key[3] for key in new], ["PYSEC-2"])

    def test_new_version_of_baselined_package_fails(self) -> None:
        entries = baseline(("aiohttp", "3.14.2", "PYSEC-1"))
        new, stale = MODULE.evaluate(
            report(("aiohttp", "3.14.4", "PYSEC-1")), entries, REQUIREMENTS
        )
        self.assertEqual(len(new), 1)
        self.assertEqual(len(stale), 1)

    def test_stale_baseline_fails(self) -> None:
        entries = baseline(("aiohttp", "3.14.2", "PYSEC-1"))
        new, stale = MODULE.evaluate(report(), entries, REQUIREMENTS)
        self.assertEqual(new, [])
        self.assertEqual(len(stale), 1)

    def test_other_requirements_file_is_isolated(self) -> None:
        entries = baseline(("aiohttp", "3.14.2", "PYSEC-1"))
        new, stale = MODULE.evaluate(
            report(("aiohttp", "3.14.2", "PYSEC-1")), entries,
            "services/bot/requirements.txt",
        )
        self.assertEqual(len(new), 1)
        self.assertEqual(stale, [])

    def test_baseline_requires_reason_and_unique_entries(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "baseline.json"
            path.write_text(json.dumps({
                "schema_version": 1,
                "entries": [{
                    "requirements": REQUIREMENTS, "package": "x", "version": "1",
                    "id": "Y", "reason": "",
                }],
            }), encoding="utf-8")
            with self.assertRaises(ValueError):
                MODULE.load_baseline(path)

    def test_scanner_crash_without_json_is_an_error(self) -> None:
        with mock.patch.object(
            MODULE.subprocess, "run",
            return_value=SimpleNamespace(returncode=1, stdout="", stderr="boom"),
        ):
            with self.assertRaises(RuntimeError):
                MODULE.run_audit(REQUIREMENTS)

    def test_cli_scanner_error_is_not_pass(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            baseline_path = Path(directory) / "baseline.json"
            baseline_path.write_text(
                json.dumps({"schema_version": 1, "entries": []}), encoding="utf-8"
            )
            self.assertEqual(
                MODULE.main([
                    "--requirements", REQUIREMENTS, "--baseline", str(baseline_path),
                    "--report", str(Path(directory) / "missing.json"),
                ]),
                2,
            )


if __name__ == "__main__":
    unittest.main()
