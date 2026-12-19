"""Unit tests for scripts/release/version.py (stdlib unittest)."""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).with_name("version.py")
spec = importlib.util.spec_from_file_location("release_version", SCRIPT)
version_tool = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(version_tool)


def _write_tree(root: Path, version: str = "1.0.0", bot: str = "1.0.0", package: str = "1.0.0") -> None:
    (root / "VERSION").write_text(f"{version}\n", encoding="utf-8")
    (root / "services/backend/app").mkdir(parents=True, exist_ok=True)
    (root / "services/backend/app/version.py").write_text(
        f'"""mirror"""\n\nAPP_VERSION = "{version}"\n', encoding="utf-8"
    )
    (root / "services/frontend").mkdir(parents=True, exist_ok=True)
    (root / "services/frontend/package.json").write_text(
        json.dumps({"name": "web", "version": package, "private": True, "dependencies": {"a": "^1.0.0"}}, indent=2) + "\n",
        encoding="utf-8",
    )
    lock = {
        "name": "web",
        "version": package,
        "lockfileVersion": 3,
        "requires": True,
        "packages": {
            "": {"name": "web", "version": package, "dependencies": {"a": "^1.0.0"}},
            "node_modules/a": {"version": "9.9.9", "resolved": "https://example.invalid/a.tgz", "integrity": "sha512-x"},
            "node_modules/legacy": {"version": "1.0.0"},
        },
    }
    (root / "services/frontend/package-lock.json").write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8")
    (root / "services/bot").mkdir(parents=True, exist_ok=True)
    (root / "services/bot/version.py").write_text(f'"""mirror"""\n\n__version__ = "{bot}"\n', encoding="utf-8")


class VersionToolTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        _write_tree(self.root)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_check_accepts_synchronized_tree(self) -> None:
        self.assertEqual(version_tool.check(self.root), [])

    def test_missing_mirror_is_reported(self) -> None:
        (self.root / "services/bot/version.py").unlink()
        with self.assertRaises(version_tool.VersionError):
            version_tool.check(self.root)

    def test_check_reports_drift_without_writing(self) -> None:
        _write_tree(self.root, bot="2.3.3")
        before = (self.root / "services/bot/version.py").read_text(encoding="utf-8")
        problems = version_tool.check(self.root)
        self.assertTrue(any("bot" in problem for problem in problems))
        self.assertEqual((self.root / "services/bot/version.py").read_text(encoding="utf-8"), before)

    def test_write_only_changes_version_fields(self) -> None:
        _write_tree(self.root, version="1.0.1", bot="2.3.3", package="2.5.0")
        lock_before = json.loads((self.root / "services/frontend/package-lock.json").read_text())
        self.assertTrue(version_tool.write(self.root))
        lock_after = json.loads((self.root / "services/frontend/package-lock.json").read_text())
        expected = json.loads(json.dumps(lock_before))
        expected["version"] = "1.0.1"
        expected["packages"][""]["version"] = "1.0.1"
        self.assertEqual(lock_after, expected)
        self.assertEqual(lock_after["packages"]["node_modules/legacy"]["version"], "1.0.0")
        self.assertEqual(version_tool.check(self.root), [])

    def test_write_is_idempotent(self) -> None:
        self.assertFalse(version_tool.write(self.root))
        snapshot = {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}
        self.assertFalse(version_tool.write(self.root))
        self.assertEqual(snapshot, {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()})

    def test_invalid_version_is_rejected(self) -> None:
        for invalid in ("v1.0.0\n", "1.0\n", "1.0.0-rc.1\n", "1.0.0\n1.0.1\n", "1.0.0"):
            (self.root / "VERSION").write_text(invalid, encoding="utf-8")
            with self.assertRaises(version_tool.VersionError):
                version_tool.read_version(self.root)

    def test_partial_write_failure_restores_originals(self) -> None:
        _write_tree(self.root, version="2.0.0", bot="2.3.3", package="2.5.0")
        originals = {
            relative: (self.root / relative).read_bytes()
            for relative in (
                "services/backend/app/version.py",
                "services/frontend/package.json",
                "services/frontend/package-lock.json",
                "services/bot/version.py",
            )
        }
        real_replace = version_tool.os.replace
        calls = {"count": 0}

        def failing_replace(src, dst):
            calls["count"] += 1
            if calls["count"] == 2:
                raise OSError("synthetic disk failure")
            return real_replace(src, dst)

        with mock.patch.object(version_tool.os, "replace", side_effect=failing_replace):
            with self.assertRaises(OSError):
                version_tool.write(self.root)
        for relative, content in originals.items():
            self.assertEqual((self.root / relative).read_bytes(), content, relative)
        leftovers = [path.name for path in self.root.rglob(".*") if path.is_file()]
        self.assertEqual(leftovers, [])

    def test_lockfile_with_conflicting_package_version_is_safe(self) -> None:
        _write_tree(self.root, version="1.0.1", package="2.5.0")
        lock_path = self.root / "services/frontend/package-lock.json"
        lock = json.loads(lock_path.read_text())
        lock["packages"]["node_modules/other"] = {"version": "2.5.0"}
        lock_path.write_text(json.dumps(lock, indent=2) + "\n")
        version_tool.write(self.root)
        updated = json.loads(lock_path.read_text())
        self.assertEqual(updated["version"], "1.0.1")
        self.assertEqual(updated["packages"][""]["version"], "1.0.1")
        self.assertEqual(updated["packages"]["node_modules/other"]["version"], "2.5.0")

    def test_cli_check_and_print(self) -> None:
        self.assertEqual(version_tool.main(["--root", str(self.root), "--check"]), 0)
        self.assertEqual(version_tool.main(["--root", str(self.root), "--print"]), 0)
        _write_tree(self.root, bot="0.0.1")
        self.assertEqual(version_tool.main(["--root", str(self.root), "--check"]), 1)


if __name__ == "__main__":
    unittest.main()
