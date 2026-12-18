#!/usr/bin/env python3
"""Tests for test-stack.py using synthetic manifests only.

Run with: python3 scripts/env/test_test_stack.py
"""

from __future__ import annotations

import copy
import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().with_name("test-stack.py")
SPEC = importlib.util.spec_from_file_location("test_stack", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)

PROJECT = "ttxvpn-test-unit"
ROOT = MODULE.ROOT


def valid_manifest() -> dict:
    services = {}
    for name in ("postgres", "backend", "scheduler", "redis", "pgbackrest", "bot"):
        services[name] = {
            "container_name": f"{PROJECT}-{name}",
            "networks": {"ttxvpn-network": None},
        }
    services["frontend"] = {
        "container_name": f"{PROJECT}-frontend",
        "networks": {"cabinet": None, "ttxvpn-network": {"aliases": ["frontend"]}},
    }
    services["backend"]["ports"] = [
        {"target": 8080, "published": "0", "host_ip": "127.0.0.1", "protocol": "tcp"},
    ]
    services["backend"]["volumes"] = [
        {"type": "volume", "source": "backup_data", "target": "/app/backups"},
        {"type": "bind", "source": str(ROOT / "README.md"), "target": "/run/probe", "read_only": True},
        {"type": "tmpfs", "target": "/run/tmp"},
    ]
    return {
        "name": PROJECT,
        "services": services,
        "networks": {
            "ttxvpn-network": {
                "name": f"{PROJECT}-network", "external": False, "internal": True,
            },
            "cabinet": {"name": f"{PROJECT}-cabinet", "external": False, "internal": True},
        },
        "volumes": {"backup_data": {"name": f"{PROJECT}_backup_data", "external": False}},
    }


class ProjectNameTests(unittest.TestCase):
    def test_accepts_isolated_names(self) -> None:
        for name in ("ttxvpn-test-a", "ttxvpn-check", "ttxvpn-stage09-ci-1"):
            self.assertEqual(MODULE.validate_project(name), name)

    def test_rejects_live_and_foreign_names(self) -> None:
        for name in ("ttxvpn", "", "other", "ttxvpn-production", "TTXVPN-test"):
            with self.assertRaises(MODULE.InvalidStack):
                MODULE.validate_project(name)


class ManifestTests(unittest.TestCase):
    def assertRefused(self, manifest: dict) -> None:
        with self.assertRaises(MODULE.InvalidStack):
            MODULE.validate_manifest(manifest, PROJECT, ROOT)

    def test_accepts_the_isolated_fixture(self) -> None:
        MODULE.validate_manifest(valid_manifest(), PROJECT, ROOT)

    def test_rejects_foreign_project_name(self) -> None:
        manifest = valid_manifest()
        manifest["name"] = "ttxvpn"
        self.assertRefused(manifest)

    def test_rejects_external_network(self) -> None:
        manifest = valid_manifest()
        manifest["networks"]["ttxvpn-network"]["external"] = True
        self.assertRefused(manifest)

    def test_rejects_non_internal_network(self) -> None:
        manifest = valid_manifest()
        manifest["networks"]["cabinet"]["internal"] = False
        self.assertRefused(manifest)

    def test_rejects_live_network_name(self) -> None:
        manifest = valid_manifest()
        manifest["networks"]["ttxvpn-network"]["name"] = "ttxvpn-network"
        self.assertRefused(manifest)

    def test_rejects_host_network(self) -> None:
        manifest = valid_manifest()
        manifest["services"]["bot"]["network_mode"] = "host"
        self.assertRefused(manifest)

    def test_rejects_docker_socket_bind(self) -> None:
        manifest = valid_manifest()
        manifest["services"]["backend"]["volumes"].append(
            {"type": "bind", "source": "/var/run/docker.sock", "target": "/var/run/docker.sock"}
        )
        self.assertRefused(manifest)

    def test_rejects_bind_outside_the_checkout(self) -> None:
        manifest = valid_manifest()
        manifest["services"]["backend"]["volumes"].append(
            {"type": "bind", "source": "/srv/other-project", "target": "/run/other"}
        )
        self.assertRefused(manifest)

    def test_rejects_live_volume(self) -> None:
        manifest = valid_manifest()
        manifest["volumes"]["backup_data"]["name"] = "ttxvpn_backup_data"
        self.assertRefused(manifest)

    def test_rejects_foreign_container_name(self) -> None:
        manifest = valid_manifest()
        manifest["services"]["bot"]["container_name"] = "ttxvpn-bot"
        self.assertRefused(manifest)

    def test_rejects_fixed_published_port(self) -> None:
        manifest = valid_manifest()
        manifest["services"]["backend"]["ports"][0]["published"] = "53080"
        self.assertRefused(manifest)

    def test_rejects_non_loopback_port(self) -> None:
        manifest = valid_manifest()
        manifest["services"]["backend"]["ports"][0]["host_ip"] = "0.0.0.0"
        self.assertRefused(manifest)

    def test_rejects_privileged_or_host_namespace(self) -> None:
        for field, value in (
            ("privileged", True), ("cap_add", ["SYS_ADMIN"]), ("devices", ["/dev/kvm"]),
            ("security_opt", ["seccomp:unconfined"]), ("pid", "host"), ("ipc", "host"),
        ):
            manifest = valid_manifest()
            manifest["services"]["backend"][field] = value
            with self.subTest(field=field):
                self.assertRefused(manifest)

    def test_rejects_host_volume_driver(self) -> None:
        manifest = valid_manifest()
        manifest["volumes"]["backup_data"]["driver_opts"] = {"type": "none", "device": "/"}
        self.assertRefused(manifest)

    def test_rejects_missing_service(self) -> None:
        manifest = valid_manifest()
        del manifest["services"]["bot"]
        self.assertRefused(manifest)

    def test_rejects_extra_service(self) -> None:
        manifest = valid_manifest()
        manifest["services"]["telegram-bot-api"] = copy.deepcopy(manifest["services"]["bot"])
        self.assertRefused(manifest)


if __name__ == "__main__":
    unittest.main()
