#!/usr/bin/env python3
"""Build the protected root .env from the existing service .env files.

Values are copied verbatim (the raw right-hand side), so Compose parses the
result exactly like the sources. The script never prints a value: only names,
counts, paths and validation results.

Usage:
  merge-root-env.py --template .env.example \
      --source /path/backend.env --source /path/frontend.env --source /path/bot.env \
      --output .env [--dry-run] [--force]

Exit codes:
  0 success
  2 configuration error (format, duplicate, conflict, missing required value)
  3 output exists and --force was not given
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

NAME_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", re.DOTALL)
SECTION_RE = re.compile(r"^### [A-Z0-9 &/-]+ ###$")
PLACEHOLDER_RE = re.compile(r"^<[A-Z0-9_]+>$")


class ConfigError(Exception):
    pass


def _is_effectively_empty(raw: str) -> bool:
    value = raw.strip()
    return value in {"", "''", '""'}


def parse_template(path: Path) -> list[tuple[str, str | None]]:
    """Return ordered ('section'|'var', name) entries; validate the strict format."""
    entries: list[tuple[str, str | None]] = []
    seen: set[str] = set()
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line:
            continue
        if SECTION_RE.fullmatch(line):
            entries.append(("section", line))
            continue
        match = NAME_RE.fullmatch(line)
        if not match:
            raise ConfigError(f"template line {lineno}: not a section header or NAME=value")
        name = match.group(1)
        if name in seen:
            raise ConfigError(f"template line {lineno}: duplicate variable {name}")
        seen.add(name)
        entries.append(("var", name))
    if not entries:
        raise ConfigError("template is empty")
    return entries


def parse_source(path: Path) -> dict[str, str]:
    """Return NAME -> raw right-hand side. Comments and blank lines are ignored."""
    values: dict[str, str] = {}
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = NAME_RE.fullmatch(line)
        if not match:
            raise ConfigError(f"{path.name} line {lineno}: not NAME=value")
        name, raw = match.group(1), match.group(2)
        if name in values:
            raise ConfigError(f"{path.name} line {lineno}: duplicate variable {name}")
        values[name] = raw
    return values


def render(template_path: Path, merged: dict[str, str]) -> str:
    lines: list[str] = []
    for line in template_path.read_text(encoding="utf-8").splitlines():
        if not line:
            lines.append("")
            continue
        if SECTION_RE.fullmatch(line):
            lines.append(line)
            continue
        name = line.split("=", 1)[0]
        lines.append(f"{name}={merged[name]}")
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--template", type=Path, required=True)
    parser.add_argument("--source", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--check", action="store_true", help="compare the existing output instead of writing")
    args = parser.parse_args(argv)

    try:
        template = parse_template(args.template)
        sources = [(f"source[{index}]", parse_source(path)) for index, path in enumerate(args.source, 1)]
        defaults: dict[str, str] = {}
        for line in args.template.read_text(encoding="utf-8").splitlines():
            match = NAME_RE.fullmatch(line)
            if match:
                defaults[match.group(1)] = match.group(2)

        merged: dict[str, str] = {}
        origin: dict[str, str] = {}
        template_names = {name for kind, name in template if kind == "var"}
        for source_name, values in sources:
            for name, raw in values.items():
                if name not in template_names:
                    raise ConfigError(f"source variable {name} is missing from the template")
                if name in merged and merged[name] != raw:
                    raise ConfigError(
                        f"conflicting values for {name} between {origin[name]} and {source_name}; "
                        "resolve it explicitly before merging"
                    )
                merged.setdefault(name, raw)
                origin.setdefault(name, source_name)
        missing: list[str] = []
        empty_required: list[str] = []
        for kind, name in template:
            if kind != "var":
                continue
            if name not in merged:
                default = defaults[name]
                if PLACEHOLDER_RE.fullmatch(default):
                    missing.append(name)
                    continue
                merged[name] = default
            if PLACEHOLDER_RE.fullmatch(defaults[name]) and _is_effectively_empty(merged[name]):
                empty_required.append(name)
        if missing:
            raise ConfigError(f"required variables have no source value: {', '.join(missing)}")
        if empty_required:
            raise ConfigError(f"required variables have an empty source value: {', '.join(empty_required)}")

        content = render(args.template, merged)

        if args.check:
            if not args.output.is_file():
                raise ConfigError("output does not exist for --check")
            actual = parse_source(args.output)
            differing = sorted(name for name in set(actual) | set(merged) if actual.get(name) != merged.get(name))
            if differing:
                print(f"CHECK FAILED: {len(differing)} differing variables: {', '.join(differing)}")
                return 2
            print(f"CHECK OK: {len(merged)} variables match")
            return 0

        if args.dry_run:
            print(
                f"DRY RUN: would write {len(merged)} variables to {args.output} "
                f"({'overwrite with backup' if args.output.exists() else 'new file'})"
            )
            return 0

        if args.output.exists() and not args.force:
            print(f"REFUSED: {args.output} exists; use --force to overwrite with a backup", file=sys.stderr)
            return 3

        args.output.parent.mkdir(parents=True, exist_ok=True)
        backup: Path | None = None
        if args.output.exists():
            stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            for attempt in range(1000):
                suffix = f"-{attempt}" if attempt else ""
                candidate = args.output.with_name(f"{args.output.name}.backup-{stamp}{suffix}")
                try:
                    with open(candidate, "xb"):
                        pass
                except FileExistsError:
                    continue
                shutil.copy2(args.output, candidate)
                os.chmod(candidate, 0o600)
                backup = candidate
                break
            else:
                raise ConfigError("could not create a unique backup path")

        old_umask = os.umask(0o077)
        try:
            descriptor, temporary = tempfile.mkstemp(dir=args.output.parent, prefix=f".{args.output.name}.")
            try:
                with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                    handle.write(content)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.chmod(temporary, 0o600)
                os.replace(temporary, args.output)
            except BaseException:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass
                raise
            directory = os.open(args.output.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            os.umask(old_umask)

        mode = args.output.stat().st_mode & 0o777
        print(f"WROTE: {args.output} mode {mode:04o} variables {len(merged)}")
        if backup is not None:
            print(f"BACKUP: {backup} mode 0600")
        return 0
    except ConfigError as exc:
        print(f"CONFIGURATION ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
