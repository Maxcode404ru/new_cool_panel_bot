#!/usr/bin/env python3
"""Tests for image_scan.py with synthetic Trivy reports.

Run with: python3 scripts/security/test_image_scan.py
"""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("image_scan", HERE / "image_scan.py")
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules["image_scan"] = MODULE
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)


def report(*items: tuple[str, str, str], service: str = "backend") -> dict:
    return {
        "SchemaVersion": 2,
        "ArtifactName": f"ghcr.io/mxlxtxff/ttxvpn-{service}:candidate",
        "Results": [{
            "Vulnerabilities": [
                {"PkgName": package, "InstalledVersion": version, "VulnerabilityID": vuln}
                for package, version, vuln in items
            ],
        }],
    }


def baseline(*items: tuple[str, str, str, str]) -> dict:
    return {
        key: {"service": key[0], "package": key[1], "version": key[2], "id": key[3],
              "reason": "synthetic"}
        for key in items
    }


class ImageScanTests(unittest.TestCase):
    def test_accepts_exact_baseline(self) -> None:
        new, stale = MODULE.evaluate(
            {"backend": report(("pillow", "12.3.0", "CVE-1"))},
            baseline(("backend", "pillow", "12.3.0", "CVE-1")),
        )
        self.assertEqual((new, stale), ([], []))

    def test_new_finding_fails(self) -> None:
        new, _stale = MODULE.evaluate(
            {"backend": report(("pillow", "12.3.0", "CVE-1"), ("pillow", "12.3.0", "CVE-2"))},
            baseline(("backend", "pillow", "12.3.0", "CVE-1")),
        )
        self.assertEqual([key[3] for key in new], ["CVE-2"])

    def test_new_version_fails(self) -> None:
        new, stale = MODULE.evaluate(
            {"backend": report(("pillow", "13.0.0", "CVE-1"))},
            baseline(("backend", "pillow", "12.3.0", "CVE-1")),
        )
        self.assertEqual((len(new), len(stale)), (1, 1))

    def test_service_substitution_fails(self) -> None:
        new, stale = MODULE.evaluate(
            {"bot": report(("pillow", "12.3.0", "CVE-1"), service="bot")},
            baseline(("backend", "pillow", "12.3.0", "CVE-1")),
        )
        # The backend entry is not in scope, so only the bot finding is new.
        self.assertEqual([key[0] for key in new], ["bot"])
        self.assertEqual(stale, [])

    def test_malformed_report_is_an_error(self) -> None:
        with self.assertRaises(MODULE.ScanError):
            MODULE.findings({"Results": "not-a-list"}, "backend")

    def test_wrong_image_report_is_an_error(self) -> None:
        with self.assertRaises(MODULE.ScanError):
            MODULE.findings(report(("x", "1", "CVE-1"), service="bot"), "backend")

    def test_unsupported_schema_is_an_error(self) -> None:
        data = report()
        data["SchemaVersion"] = 1
        with self.assertRaises(MODULE.ScanError):
            MODULE.findings(data, "backend")

    def test_cli_passes_with_only_stale_entries_and_reports_counts(self) -> None:
        import contextlib
        import io
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            baseline_path = Path(directory) / "baseline.json"
            baseline_path.write_text(json.dumps({
                "schema_version": 1,
                "entries": [{
                    "service": "backend", "package": "pillow", "version": "12.3.0",
                    "id": "CVE-1", "reason": "synthetic",
                }],
            }), encoding="utf-8")
            report_path = Path(directory) / "report.json"
            report_path.write_text(json.dumps(report()), encoding="utf-8")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                rc = MODULE.main([
                    "--baseline", str(baseline_path), "--report", f"backend={report_path}",
                ])
            self.assertEqual(rc, 0)
            text = output.getvalue()
            self.assertIn("0 matched baseline findings, 1 stale baseline entries, 0 new findings", text)
            self.assertNotIn("1 accepted findings", text)

    def test_cli_reports_matched_and_stale_counts_separately(self) -> None:
        import contextlib
        import io
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            baseline_path = Path(directory) / "baseline.json"
            baseline_path.write_text(json.dumps({
                "schema_version": 1,
                "entries": [
                    {"service": "backend", "package": "pillow", "version": "12.3.0",
                     "id": "CVE-1", "reason": "synthetic"},
                    {"service": "backend", "package": "pillow", "version": "12.3.0",
                     "id": "CVE-OLD", "reason": "synthetic"},
                ],
            }), encoding="utf-8")
            report_path = Path(directory) / "report.json"
            report_path.write_text(
                json.dumps(report(("pillow", "12.3.0", "CVE-1"))), encoding="utf-8"
            )
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                rc = MODULE.main([
                    "--baseline", str(baseline_path), "--report", f"backend={report_path}",
                ])
            self.assertEqual(rc, 0)
            self.assertIn(
                "1 matched baseline findings, 1 stale baseline entries, 0 new findings",
                output.getvalue(),
            )

    def test_cli_malformed_report_returns_2_without_traceback(self) -> None:
        import contextlib
        import io
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            baseline_path = Path(directory) / "baseline.json"
            baseline_path.write_text(
                json.dumps({"schema_version": 1, "entries": []}), encoding="utf-8"
            )
            report_path = Path(directory) / "report.json"
            report_path.write_text(json.dumps({
                "SchemaVersion": 2,
                "ArtifactName": "ghcr.io/mxlxtxff/ttxvpn-backend:candidate",
                "Results": "not-a-list",
            }), encoding="utf-8")
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                rc = MODULE.main([
                    "--baseline", str(baseline_path), "--report", f"backend={report_path}",
                ])
            self.assertEqual(rc, 2)
            self.assertIn("malformed Trivy report", stderr.getvalue())

    def test_cli_rejects_malformed_nested_results_and_vulnerabilities(self) -> None:
        import contextlib
        import io
        import json
        import tempfile
        bad_reports = [
            {"SchemaVersion": 2, "ArtifactName": "ghcr.io/mxlxtxff/ttxvpn-backend:candidate",
             "Results": ["bad"]},
            {"SchemaVersion": 2, "ArtifactName": "ghcr.io/mxlxtxff/ttxvpn-backend:candidate",
             "Results": [{"Vulnerabilities": "bad"}]},
            {"SchemaVersion": 2, "ArtifactName": "ghcr.io/mxlxtxff/ttxvpn-backend:candidate",
             "Results": [{"Vulnerabilities": ["bad"]}]},
            {"SchemaVersion": 2, "ArtifactName": "ghcr.io/mxlxtxff/ttxvpn-backend:candidate",
             "Results": [{"Vulnerabilities": [{"PkgName": "x"}]}]},
        ]
        with tempfile.TemporaryDirectory() as directory:
            baseline_path = Path(directory) / "baseline.json"
            baseline_path.write_text(
                json.dumps({"schema_version": 1, "entries": []}), encoding="utf-8"
            )
            for index, bad in enumerate(bad_reports):
                report_path = Path(directory) / f"report-{index}.json"
                report_path.write_text(json.dumps(bad), encoding="utf-8")
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr):
                    rc = MODULE.main([
                        "--baseline", str(baseline_path),
                        "--report", f"backend={report_path}",
                    ])
                self.assertEqual(rc, 2)
                self.assertIn("image scan error", stderr.getvalue())

    def test_cli_rejects_falsey_non_list_vulnerabilities(self) -> None:
        import contextlib
        import io
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            baseline_path = Path(directory) / "baseline.json"
            baseline_path.write_text(
                json.dumps({"schema_version": 1, "entries": []}), encoding="utf-8"
            )
            for index, value in enumerate(({}, "", 0, False)):
                report_path = Path(directory) / f"report-{index}.json"
                report_path.write_text(json.dumps({
                    "SchemaVersion": 2,
                    "ArtifactName": "ghcr.io/mxlxtxff/ttxvpn-backend:candidate",
                    "Results": [{"Vulnerabilities": value}],
                }), encoding="utf-8")
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr):
                    rc = MODULE.main([
                        "--baseline", str(baseline_path),
                        "--report", f"backend={report_path}",
                    ])
                self.assertEqual(rc, 2)
                self.assertIn("malformed Trivy vulnerabilities list", stderr.getvalue())

    def test_cli_rejects_malformed_baseline_json_shape(self) -> None:
        import contextlib
        import io
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            report_path = Path(directory) / "report.json"
            report_path.write_text(json.dumps(report()), encoding="utf-8")
            for index, payload in enumerate(([], "text", 5, {"schema_version": 1, "entries": {}})):
                baseline_path = Path(directory) / f"baseline-{index}.json"
                baseline_path.write_text(json.dumps(payload), encoding="utf-8")
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr):
                    rc = MODULE.main([
                        "--baseline", str(baseline_path),
                        "--report", f"backend={report_path}",
                    ])
                self.assertEqual(rc, 2)
                self.assertIn("image scan error", stderr.getvalue())

    def test_cli_fails_on_a_new_entry(self) -> None:
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            baseline_path = Path(directory) / "baseline.json"
            baseline_path.write_text(json.dumps({
                "schema_version": 1, "entries": [],
            }), encoding="utf-8")
            report_path = Path(directory) / "report.json"
            report_path.write_text(
                json.dumps(report(("pillow", "12.3.0", "CVE-1"))), encoding="utf-8"
            )
            self.assertEqual(MODULE.main([
                "--baseline", str(baseline_path), "--report", f"backend={report_path}",
            ]), 2)

    def test_baseline_requires_reason(self) -> None:
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "baseline.json"
            path.write_text(json.dumps({
                "schema_version": 1,
                "entries": [{
                    "service": "backend", "package": "x", "version": "1",
                    "id": "Y", "reason": "",
                }],
            }), encoding="utf-8")
            with self.assertRaises(MODULE.ScanError):
                MODULE.load_baseline(path)


if __name__ == "__main__":
    unittest.main()
