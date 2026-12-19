#!/usr/bin/env python3
"""Compare Trivy image reports with an exact, documented baseline.

Trivy runs with `--severity CRITICAL,HIGH --ignore-unfixed` and writes JSON.
Only (service, package, installed version, vulnerability ID) tuples recorded in
`scripts/security/image-scan-baseline.json` are accepted. Any new tuple blocks
publication. A stale baseline entry is reported separately and does not block
publication, but the summary distinguishes matched, stale and new counts so the
baseline must be refreshed in a reviewed change. A malformed report is an
error, never a pass.

Usage:
  image_scan.py --baseline scripts/security/image-scan-baseline.json \
      --report backend=trivy-backend.json --report bot=trivy-bot.json ...

Exit codes: 0 no unaccepted findings, 2 findings/error.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCHEMA_VERSION = 1
SERVICE_REPOSITORIES = {
    "backend": "ttxvpn-backend",
    "bot": "ttxvpn-bot",
    "frontend": "ttxvpn-frontend",
    "database": "ttxvpn-database",
    "pgbackrest": "ttxvpn-pgbackrest",
}
SERVICES = set(SERVICE_REPOSITORIES)


class ScanError(RuntimeError):
    pass


def load_baseline(path: str | Path) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ScanError("image scan baseline must be a JSON object")
    if data.get("schema_version") != SCHEMA_VERSION:
        raise ScanError("unsupported image scan baseline schema")
    raw_entries = data.get("entries")
    if raw_entries is None:
        raw_entries = []
    if not isinstance(raw_entries, list):
        raise ScanError("image scan baseline entries must be a list")
    entries = {}
    for entry in raw_entries:
        if not isinstance(entry, dict):
            raise ScanError("image scan baseline entry must be an object")
        key = (entry["service"], entry["package"], entry["version"], entry["id"])
        if key in entries:
            raise ScanError("duplicate image scan baseline entry")
        if not entry.get("reason"):
            raise ScanError("image scan baseline entry without a reason")
        entries[key] = entry
    return entries


def findings(report: dict, service: str) -> set[tuple[str, str, str, str]]:
    if not isinstance(report, dict) or not isinstance(report.get("Results"), list):
        raise ScanError(f"malformed Trivy report for {service}")
    if report.get("SchemaVersion") != 2:
        raise ScanError(f"unsupported Trivy schema for {service}")
    artifact = str(report.get("ArtifactName") or "")
    expected = f"ghcr.io/mxlxtxff/{SERVICE_REPOSITORIES[service]}"
    if not artifact.startswith(expected) or artifact[len(expected):][:1] not in {":", "@"}:
        raise ScanError(f"Trivy report for {service} is about a different image")
    found = set()
    for result in report["Results"]:
        if not isinstance(result, dict):
            raise ScanError(f"malformed Trivy result entry for {service}")
        vulnerabilities = result.get("Vulnerabilities")
        if vulnerabilities is None:
            vulnerabilities = []
        elif not isinstance(vulnerabilities, list):
            raise ScanError(f"malformed Trivy vulnerabilities list for {service}")
        for vulnerability in vulnerabilities:
            if not isinstance(vulnerability, dict):
                raise ScanError(f"malformed Trivy vulnerability entry for {service}")
            fields = []
            for field in ("PkgName", "InstalledVersion", "VulnerabilityID"):
                value = vulnerability.get(field)
                if not isinstance(value, str) or not value:
                    raise ScanError(f"malformed Trivy vulnerability field {field} for {service}")
                fields.append(value)
            found.add((service, *fields))
    return found


def evaluate(
    reports: dict[str, dict], baseline: dict,
) -> tuple[list[tuple], list[tuple]]:
    found: set[tuple[str, str, str, str]] = set()
    for service, report in reports.items():
        found |= findings(report, service)
    accepted = {key for key in baseline if key[0] in reports}
    return sorted(found - accepted), sorted(accepted - found)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Image scan baseline gate")
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--report", action="append", required=True,
                        help="service=path to a Trivy JSON report")
    args = parser.parse_args(argv)
    try:
        reports = {}
        baseline = load_baseline(args.baseline)
        for item in args.report:
            service, _, path = item.partition("=")
            if service not in SERVICES:
                raise ScanError(f"unknown image service {service}")
            reports[service] = json.loads(Path(path).read_text(encoding="utf-8"))
        new, stale = evaluate(reports, baseline)
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError, ScanError) as exc:
        print(f"image scan error: {exc}", file=sys.stderr)
        return 2
    for key in new:
        print(f"NEW image finding: {key[0]} {key[1]} {key[2]} {key[3]}")
    for key in stale:
        print(f"STALE image baseline entry: {key[0]} {key[1]} {key[2]} {key[3]}")
    in_scope = {key for key in baseline if key[0] in reports}
    matched = len(in_scope) - len(stale)
    summary = (
        f"{matched} matched baseline findings, {len(stale)} stale baseline entries, "
        f"{len(new)} new findings"
    )
    if stale:
        # A fixed advisory is not a security failure; the baseline must be
        # refreshed in a reviewed change, but publication is not blocked by
        # base-image drift alone.
        print(f"WARNING: {len(stale)} baseline entries are stale; refresh the baseline")
    if new:
        print(f"image scan FAILED: {summary}")
        return 2
    print(f"image scan OK: {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
