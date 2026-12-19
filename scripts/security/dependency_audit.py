#!/usr/bin/env python3
"""Dependency audit gate with an exact, documented baseline.

Runs `pip-audit` for one requirements file and compares its findings with
`scripts/security/audit-baseline.json`. Only the exact
(requirements file, package, version, advisory id) tuples recorded at Stage 09
start are accepted; every new advisory blocks, and a stale baseline entry is
also an error because the baseline must stay exact. A scanner error is never
reported as PASS.

Usage:
  dependency_audit.py --requirements services/backend/requirements.txt \
      --baseline scripts/security/audit-baseline.json
  dependency_audit.py --requirements X --baseline Y --report saved.json

Exit codes: 0 no unaccepted findings, 2 findings/error.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

SCHEMA_VERSION = 1


def load_baseline(path: str | Path) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("unsupported audit baseline schema")
    entries = {}
    for entry in data.get("entries") or []:
        key = (
            entry["requirements"], entry["package"], entry["version"], entry["id"],
        )
        if key in entries:
            raise ValueError("duplicate audit baseline entry")
        if not entry.get("reason"):
            raise ValueError("audit baseline entry without a reason")
        entries[key] = entry
    return entries


def findings(report: dict, requirements: str) -> set[tuple[str, str, str, str]]:
    found = set()
    for dependency in report.get("dependencies") or []:
        for vulnerability in dependency.get("vulns") or []:
            found.add((
                requirements, dependency["name"], dependency["version"],
                vulnerability["id"],
            ))
    return found


def evaluate(
    report: dict, baseline: dict, requirements: str,
) -> tuple[list[tuple], list[tuple]]:
    """Return (new findings, stale baseline entries) without hiding either."""
    found = findings(report, requirements)
    accepted = {key for key in baseline if key[0] == requirements}
    new = sorted(found - accepted)
    stale = sorted(accepted - found)
    return new, stale


def run_audit(requirements: str) -> dict:
    result = subprocess.run(
        [sys.executable, "-m", "pip_audit", "-r", requirements, "-f", "json"],
        check=False, capture_output=True, text=True,
    )
    if result.returncode not in (0, 1):
        raise RuntimeError(f"pip-audit failed with exit {result.returncode}")
    try:
        report = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("pip-audit produced no valid JSON report") from exc
    if not isinstance(report, dict) or not isinstance(report.get("dependencies"), list):
        raise RuntimeError("pip-audit report has no dependencies list")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Dependency audit with exact baseline")
    parser.add_argument("--requirements", required=True)
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--report", help="saved pip-audit JSON instead of running it")
    args = parser.parse_args(argv)
    try:
        baseline = load_baseline(args.baseline)
        report = (
            json.loads(Path(args.report).read_text(encoding="utf-8"))
            if args.report else run_audit(args.requirements)
        )
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        print(f"audit error: {exc}", file=sys.stderr)
        return 2
    new, stale = evaluate(report, baseline, args.requirements)
    for key in new:
        print(f"NEW advisory: {key[1]} {key[2]} {key[3]} ({key[0]})")
    for key in stale:
        print(f"STALE baseline entry: {key[1]} {key[2]} {key[3]} ({key[0]})")
    if new or stale:
        return 2
    print(f"audit OK: no unaccepted advisories for {args.requirements}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
