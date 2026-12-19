#!/usr/bin/env python3
"""Tests for merge-root-env.py using synthetic values only.

Run with: python3 scripts/env/test_merge_root_env.py
"""

from __future__ import annotations

import importlib.util
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

SCRIPT = Path(__file__).resolve().with_name("merge-root-env.py")
SPEC = importlib.util.spec_from_file_location("merge_root_env", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)

TEMPLATE = """### TEST ###
PLAIN=default-plain
QUOTED=default-quoted
EMPTY=
REQUIRED=<REQUIRED>
"""


class MergeRootEnvTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.template = self.root / "template.env"
        self.template.write_text(TEMPLATE, encoding="utf-8")

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def run_merge(self, sources: list[str], output: Path, *extra: str) -> subprocess.CompletedProcess:
        arguments = [sys.executable, str(SCRIPT), "--template", str(self.template), "--output", str(output)]
        for source in sources:
            arguments.extend(["--source", source])
        arguments.extend(extra)
        return subprocess.run(arguments, capture_output=True, text=True)

    def write_source(self, name: str, content: str) -> str:
        path = self.root / name
        path.write_text(content, encoding="utf-8")
        return str(path)

    def test_preserves_raw_values_and_fills_defaults(self):
        source = self.write_source(
            "a.env",
            "# comment\nPLAIN=value with spaces\nQUOTED=\"dollar $ escaped $$ hash # stays\"\nEMPTY=\nREQUIRED=synthetic-required\n",
        )
        output = self.root / ".env"
        result = self.run_merge([source], output)
        self.assertEqual(result.returncode, 0, result.stderr)
        text = output.read_text(encoding="utf-8")
        self.assertIn("PLAIN=value with spaces\n", text)
        self.assertIn('QUOTED="dollar $ escaped $$ hash # stays"\n', text)
        self.assertIn("EMPTY=\n", text)
        self.assertEqual(stat.S_IMODE(os.stat(output).st_mode), 0o600)
        self.assertNotIn("synthetic-required", result.stdout + result.stderr)

    def test_conflicting_shared_values_fail_without_values(self):
        first = self.write_source("a.env", "PLAIN=one\nREQUIRED=x\n")
        second = self.write_source("b.env", "PLAIN=two\n")
        output = self.root / ".env"
        result = self.run_merge([first, second], output)
        self.assertEqual(result.returncode, 2)
        self.assertIn("PLAIN", result.stderr)
        self.assertNotIn("one", result.stderr)
        self.assertNotIn("two", result.stderr)
        self.assertFalse(output.exists())

    def test_unknown_source_name_fails(self):
        source = self.write_source("a.env", "NOT_IN_TEMPLATE=value\n")
        result = self.run_merge([source], self.root / ".env")
        self.assertEqual(result.returncode, 2)
        self.assertIn("NOT_IN_TEMPLATE", result.stderr)

    def test_missing_required_value_fails(self):
        source = self.write_source("a.env", "PLAIN=value\n")
        result = self.run_merge([source], self.root / ".env")
        self.assertEqual(result.returncode, 2)
        self.assertIn("REQUIRED", result.stderr)

    def test_empty_required_value_fails(self):
        source = self.write_source("a.env", "REQUIRED=\n")
        result = self.run_merge([source], self.root / ".env")
        self.assertEqual(result.returncode, 2)
        self.assertIn("REQUIRED", result.stderr)
        self.assertFalse((self.root / ".env").exists())

    def test_force_backups_do_not_collide_within_one_second(self):
        class FixedDateTime:
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 1, 1, tzinfo=timezone.utc)

        class FixedDt:
            datetime = FixedDateTime
            timezone = timezone

        source = self.write_source("a.env", "REQUIRED=x\n")
        output = self.root / ".env"
        output.write_text("OLD=value\n", encoding="utf-8")
        original = MODULE.dt
        MODULE.dt = FixedDt
        try:
            self.assertEqual(MODULE.main(["--template", str(self.template), "--source", source, "--output", str(output), "--force"]), 0)
            self.assertEqual(MODULE.main(["--template", str(self.template), "--source", source, "--output", str(output), "--force"]), 0)
        finally:
            MODULE.dt = original
        backups = sorted(self.root.glob(".env.backup-*"))
        self.assertEqual(len(backups), 2)
        self.assertEqual({backup.read_text(encoding="utf-8") for backup in backups}, {"OLD=value\n", "### TEST ###\nPLAIN=default-plain\nQUOTED=default-quoted\nEMPTY=\nREQUIRED=x\n"})

    def test_duplicate_in_source_fails(self):
        source = self.write_source("a.env", "PLAIN=one\nPLAIN=two\nREQUIRED=x\n")
        result = self.run_merge([source], self.root / ".env")
        self.assertEqual(result.returncode, 2)
        self.assertIn("duplicate variable PLAIN", result.stderr)

    def test_existing_output_is_not_overwritten_without_force(self):
        source = self.write_source("a.env", "REQUIRED=x\n")
        output = self.root / ".env"
        output.write_text("KEEP=me\n", encoding="utf-8")
        result = self.run_merge([source], output)
        self.assertEqual(result.returncode, 3)
        self.assertEqual(output.read_text(encoding="utf-8"), "KEEP=me\n")

    def test_force_creates_protected_backup(self):
        source = self.write_source("a.env", "REQUIRED=x\n")
        output = self.root / ".env"
        output.write_text("OLD=value\n", encoding="utf-8")
        os.chmod(output, 0o600)
        result = self.run_merge([source], output, "--force")
        self.assertEqual(result.returncode, 0, result.stderr)
        backups = list(self.root.glob(".env.backup-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), "OLD=value\n")
        self.assertEqual(stat.S_IMODE(os.stat(backups[0]).st_mode), 0o600)

    def test_check_mode_compares_without_writing(self):
        source = self.write_source("a.env", "REQUIRED=x\n")
        output = self.root / ".env"
        self.assertEqual(self.run_merge([source], output).returncode, 0)
        before = output.read_text(encoding="utf-8")
        result = self.run_merge([source], output, "--check")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("CHECK OK", result.stdout)
        self.assertEqual(output.read_text(encoding="utf-8"), before)


if __name__ == "__main__":
    unittest.main()
