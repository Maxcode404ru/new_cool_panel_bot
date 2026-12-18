#!/usr/bin/env python3
"""Synchronize and verify project version mirrors from the root VERSION file.

VERSION is the single authoritative version source. Every other version
field is a derived mirror updated only by this tool:

    services/backend/app/version.py            APP_VERSION
    services/frontend/package.json             version
    services/frontend/package-lock.json        version and packages[""].version
    services/bot/version.py                   __version__

Usage:
    python3 scripts/release/version.py            # same as --check
    python3 scripts/release/version.py --check    # verify, never writes
    python3 scripts/release/version.py --write    # synchronize mirrors
    python3 scripts/release/version.py --print    # print the current version

Exit codes: 0 success, 1 drift or invalid content, 2 usage error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path

VERSION_FILE = "VERSION"
_VERSION_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")

BACKEND_VERSION_PATH = "services/backend/app/version.py"
FRONTEND_PACKAGE_PATH = "services/frontend/package.json"
FRONTEND_LOCK_PATH = "services/frontend/package-lock.json"
BOT_VERSION_PATH = "services/bot/version.py"

_BACKEND_VERSION_TEMPLATE = (
    '"""Generated project version mirror. Edit root VERSION, then run\n'
    "python3 scripts/release/version.py --write.\"\"\"\n\n"
    'APP_VERSION = "{version}"\n'
)
_BOT_VERSION_TEMPLATE = (
    '"""Generated project version mirror. Edit root VERSION, then run\n'
    "python3 scripts/release/version.py --write.\"\"\"\n\n"
    '__version__ = "{version}"\n'
)
_APP_VERSION_RE = re.compile(r'^APP_VERSION = "([^"]*)"$', re.MULTILINE)
_BOT_VERSION_RE = re.compile(r'^__version__ = "([^"]*)"$', re.MULTILINE)


class VersionError(Exception):
    """Invalid VERSION or mirror content."""


def default_root() -> Path:
    return Path(__file__).resolve().parents[2]


def read_version(root: Path) -> str:
    path = root / VERSION_FILE
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise VersionError(f"{VERSION_FILE}: cannot read: {exc.strerror or exc}") from exc
    version = raw.rstrip("\n")
    if raw != version + "\n":
        raise VersionError(f"{VERSION_FILE}: expected exactly one line with a final LF")
    if not _VERSION_RE.fullmatch(version):
        raise VersionError(
            f"{VERSION_FILE}: invalid version {version!r}; expected MAJOR.MINOR.PATCH without a prefix"
        )
    return version


def _read_text(root: Path, relative: str) -> str:
    try:
        return (root / relative).read_text(encoding="utf-8")
    except OSError as exc:
        raise VersionError(f"{relative}: cannot read: {exc.strerror or exc}") from exc


def _single_match(pattern: re.Pattern[str], text: str, relative: str) -> str:
    matches = pattern.findall(text)
    if len(matches) != 1:
        raise VersionError(f"{relative}: expected exactly one version field, found {len(matches)}")
    return matches[0]


def _load_json(text: str, relative: str) -> dict:
    try:
        value = json.loads(text)
    except ValueError as exc:
        raise VersionError(f"{relative}: invalid JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise VersionError(f"{relative}: expected a JSON object")
    return value


def _replace_json_version_field(text: str, field: str, old: str, new: str, relative: str) -> str:
    """Replace one exact JSON string value while preserving all other bytes."""
    needle = f'"{field}": {json.dumps(old)}'
    replacement = f'"{field}": {json.dumps(new)}'
    if text.count(needle) < 1:
        raise VersionError(f"{relative}: cannot locate {field} value {old!r}")
    return text.replace(needle, replacement, 1)


def frontend_package_text(root: Path, version: str) -> str:
    relative = FRONTEND_PACKAGE_PATH
    text = _read_text(root, relative)
    data = _load_json(text, relative)
    current = data.get("version")
    if not isinstance(current, str):
        raise VersionError(f"{relative}: missing string version")
    updated = _replace_json_version_field(text, "version", current, version, relative)
    expected = dict(data)
    expected["version"] = version
    if _load_json(updated, relative) != expected:
        raise VersionError(f"{relative}: refusing unsafe edit; only the top-level version may change")
    return updated


def frontend_lock_text(root: Path, version: str) -> str:
    relative = FRONTEND_LOCK_PATH
    text = _read_text(root, relative)
    data = _load_json(text, relative)
    top = data.get("version")
    packages = data.get("packages")
    package_version = packages.get("", {}).get("version") if isinstance(packages, dict) else None
    if not isinstance(top, str) or not isinstance(package_version, str):
        raise VersionError(f"{relative}: missing project version fields")

    updated = text
    first = updated.find(f'"version": {json.dumps(top)}')
    if first < 0:
        raise VersionError(f"{relative}: cannot locate top-level version")
    updated = updated[:first] + f'"version": {json.dumps(version)}' + updated[first + len(f'"version": {json.dumps(top)}'):]
    second = updated.find(f'"version": {json.dumps(package_version)}', first + 1)
    if second < 0:
        raise VersionError(f"{relative}: cannot locate packages[''].version")
    updated = updated[:second] + f'"version": {json.dumps(version)}' + updated[second + len(f'"version": {json.dumps(package_version)}'):]

    expected = json.loads(text)
    expected["version"] = version
    expected["packages"][""]["version"] = version
    if _load_json(updated, relative) != expected:
        raise VersionError(f"{relative}: refusing unsafe edit; only the two project version fields may change")
    return updated


def planned_contents(root: Path, version: str) -> dict[str, str]:
    backend = _read_text(root, BACKEND_VERSION_PATH)
    _single_match(_APP_VERSION_RE, backend, BACKEND_VERSION_PATH)
    bot = _read_text(root, BOT_VERSION_PATH)
    _single_match(_BOT_VERSION_RE, bot, BOT_VERSION_PATH)
    return {
        BACKEND_VERSION_PATH: _APP_VERSION_RE.sub(
            lambda _match: f'APP_VERSION = "{version}"', backend, count=1
        ),
        FRONTEND_PACKAGE_PATH: frontend_package_text(root, version),
        FRONTEND_LOCK_PATH: frontend_lock_text(root, version),
        BOT_VERSION_PATH: _BOT_VERSION_RE.sub(lambda _match: f'__version__ = "{version}"', bot, count=1),
    }


def current_mirror_versions(root: Path) -> dict[str, str]:
    versions: dict[str, str] = {}
    versions["backend"] = _single_match(
        _APP_VERSION_RE, _read_text(root, BACKEND_VERSION_PATH), BACKEND_VERSION_PATH
    )
    package = _load_json(_read_text(root, FRONTEND_PACKAGE_PATH), FRONTEND_PACKAGE_PATH)
    versions["frontend-package"] = str(package.get("version"))
    lock = _load_json(_read_text(root, FRONTEND_LOCK_PATH), FRONTEND_LOCK_PATH)
    versions["frontend-lock"] = str(lock.get("version"))
    versions["frontend-lock-package"] = str(lock.get("packages", {}).get("", {}).get("version"))
    versions["bot"] = _single_match(_BOT_VERSION_RE, _read_text(root, BOT_VERSION_PATH), BOT_VERSION_PATH)
    return versions


def check(root: Path) -> list[str]:
    version = read_version(root)
    problems = []
    for name, mirror in current_mirror_versions(root).items():
        if mirror != version:
            problems.append(f"{name}: {mirror} != {version}")
    return problems


def write(root: Path, version: str | None = None) -> bool:
    version = version or read_version(root)
    planned = planned_contents(root, version)
    changed = {relative: content for relative, content in planned.items() if _read_text(root, relative) != content}
    if not changed:
        return False

    originals = {relative: _read_text(root, relative) for relative in changed}
    temporary: dict[str, str] = {}
    replaced: list[str] = []
    try:
        for relative, content in changed.items():
            path = root / relative
            fd, temp_path = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
                    handle.write(content)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.chmod(temp_path, path.stat().st_mode & 0o777)
            except BaseException:
                os.unlink(temp_path)
                raise
            temporary[relative] = temp_path
        for relative, temp_path in temporary.items():
            os.replace(temp_path, root / relative)
            replaced.append(relative)
    except BaseException:
        for relative in replaced:
            path = root / relative
            path.write_text(originals[relative], encoding="utf-8", newline="")
        for relative, temp_path in temporary.items():
            if relative not in replaced and os.path.exists(temp_path):
                os.unlink(temp_path)
        raise
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="verify mirrors (default)")
    mode.add_argument("--write", action="store_true", help="synchronize mirrors from VERSION")
    mode.add_argument("--print", action="store_true", help="print the current version")
    parser.add_argument("--root", default=None, help="repository root (defaults to this checkout)")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve() if args.root else default_root()

    try:
        if args.print:
            print(read_version(root))
            return 0
        if args.write:
            version = read_version(root)
            changed = write(root, version)
            print(f"{'updated' if changed else 'unchanged'}: version {version}")
            problems = check(root) if changed else []
            for name in problems:
                print(f"error: {name}", file=sys.stderr)
            return 1 if problems else 0
        problems = check(root)
    except VersionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if problems:
        for problem in problems:
            print(f"error: {problem}", file=sys.stderr)
        print("run: python3 scripts/release/version.py --write", file=sys.stderr)
        return 1
    print(f"ok: {read_version(root)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
