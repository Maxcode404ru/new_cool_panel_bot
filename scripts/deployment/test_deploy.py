#!/usr/bin/env python3
"""Tests for deploy.py with fake adapters; no Docker, GitHub or network call.

Run with: python3 scripts/deployment/test_deploy.py
"""

from __future__ import annotations

import copy
import importlib.util
import io
import json
import os
import sys
import tempfile
import types
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
SPEC = importlib.util.spec_from_file_location("deploy", HERE / "deploy.py")
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules["deploy"] = MODULE
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)
MANIFEST = MODULE.manifest_schema

COMMIT = "a" * 64
OTHER_COMMIT = "b" * 64
DIGEST = "sha256:" + "c" * 64
OTHER_DIGEST = "sha256:" + "d" * 64
WORKFLOW_ID = 458104443


def stat_mode(path: Path) -> int:
    import stat
    return stat.S_IMODE(path.stat().st_mode)


def manifest() -> dict:
    return MANIFEST.build_manifest(
        commit=COMMIT, run_id=42, run_attempt=1, migrations_sha256="e" * 64,
        images=[
            f"backend=ghcr.io/mxlxtxff/ttxvpn-backend@{DIGEST}",
            f"scheduler=ghcr.io/mxlxtxff/ttxvpn-backend@{DIGEST}",
            f"bot=ghcr.io/mxlxtxff/ttxvpn-bot@{DIGEST}",
            f"frontend=ghcr.io/mxlxtxff/ttxvpn-frontend@{DIGEST}",
            f"postgres=ghcr.io/mxlxtxff/ttxvpn-database@{DIGEST}",
            f"pgbackrest=ghcr.io/mxlxtxff/ttxvpn-pgbackrest@{DIGEST}",
        ],
        redis_digest=DIGEST, site_url="https://vpn-dev.twentur.net",
        bot_username="TTXVPNDEVbot",
    )


def artifact_payload(candidate: dict) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("candidate.json", json.dumps(candidate))
    return buffer.getvalue()


def run(head_sha: str = COMMIT, **overrides) -> dict:
    base = {
        "id": 42, "run_number": 7, "run_attempt": 1, "event": "push",
        "head_branch": "main", "head_sha": head_sha, "status": "completed",
        "conclusion": "success", "path": ".github/workflows/ci.yml",
        "workflow_id": WORKFLOW_ID,
        "head_repository": {"id": MANIFEST.REPOSITORY_ID},
        "repository": {"id": MANIFEST.REPOSITORY_ID},
    }
    base.update(overrides)
    return base


def artifact(run_id: int = 42, attempt: int = 1, **overrides) -> dict:
    base = {
        "id": 555,
        "name": f"ttxvpn-candidate-{COMMIT}-{run_id}-{attempt}",
        "expired": False,
        "expires_at": "2099-01-01T00:00:00Z",
        "digest": "sha256:" + "f" * 64,
        "workflow_run": {
            "id": run_id,
            "head_sha": COMMIT,
            "head_branch": "main",
            "repository_id": MANIFEST.REPOSITORY_ID,
            "head_repository_id": MANIFEST.REPOSITORY_ID,
        },
    }
    base.update(overrides)
    return base


class RunSelectionTests(unittest.TestCase):
    def test_selects_current_main_success(self) -> None:
        selected = MODULE.select_run([run()], COMMIT, MANIFEST.REPOSITORY_ID,
                                     MANIFEST.WORKFLOW_FILE)
        self.assertEqual(selected["id"], 42)

    def test_rejects_failed_skipped_cancelled(self) -> None:
        for conclusion in ("failure", "cancelled", "skipped", "neutral"):
            with self.assertRaises(MODULE.DeployError):
                MODULE.select_run([run(conclusion=conclusion)], COMMIT,
                                  MANIFEST.REPOSITORY_ID, MANIFEST.WORKFLOW_FILE)

    def test_rejects_unfinished(self) -> None:
        with self.assertRaises(MODULE.DeployError):
            MODULE.select_run([run(status="in_progress", conclusion=None)], COMMIT,
                              MANIFEST.REPOSITORY_ID, MANIFEST.WORKFLOW_FILE)

    def test_rejects_foreign_repository(self) -> None:
        with self.assertRaises(MODULE.DeployError):
            MODULE.select_run([run(repository={"id": 1})], COMMIT,
                              MANIFEST.REPOSITORY_ID, MANIFEST.WORKFLOW_FILE)

    def test_rejects_fork(self) -> None:
        with self.assertRaises(MODULE.DeployError):
            MODULE.select_run([run(head_repository={"id": 1})], COMMIT,
                              MANIFEST.REPOSITORY_ID, MANIFEST.WORKFLOW_FILE)

    def test_rejects_wrong_branch(self) -> None:
        with self.assertRaises(MODULE.DeployError):
            MODULE.select_run([run(head_branch="feature")], COMMIT,
                              MANIFEST.REPOSITORY_ID, MANIFEST.WORKFLOW_FILE)

    def test_rejects_pull_request_event(self) -> None:
        with self.assertRaises(MODULE.DeployError):
            MODULE.select_run([run(event="pull_request")], COMMIT,
                              MANIFEST.REPOSITORY_ID, MANIFEST.WORKFLOW_FILE)

    def test_rejects_older_success_when_main_moved(self) -> None:
        # A successful run for an older SHA must never be deployed after a push.
        with self.assertRaises(MODULE.DeployError):
            MODULE.select_run([run(head_sha=OTHER_COMMIT)], COMMIT,
                              MANIFEST.REPOSITORY_ID, MANIFEST.WORKFLOW_FILE)

    def test_rejects_incomplete_sha(self) -> None:
        with self.assertRaises(MODULE.DeployError):
            MODULE.select_run([run(head_sha=COMMIT[:40])], COMMIT,
                              MANIFEST.REPOSITORY_ID, MANIFEST.WORKFLOW_FILE)

    def test_prefers_latest_attempt(self) -> None:
        selected = MODULE.select_run(
            [run(), run(id=101, run_number=8, run_attempt=2)], COMMIT,
            MANIFEST.REPOSITORY_ID, MANIFEST.WORKFLOW_FILE,
        )
        self.assertEqual(selected["id"], 101)

    def test_select_run_checks_workflow_id_matches(self) -> None:
        with self.assertRaises(MODULE.DeployError):
            MODULE.select_run(
                [run(workflow_id=999)], COMMIT, MANIFEST.REPOSITORY_ID,
                MANIFEST.WORKFLOW_FILE, workflow_id=WORKFLOW_ID,
            )
        selected = MODULE.select_run(
            [run()], COMMIT, MANIFEST.REPOSITORY_ID,
            MANIFEST.WORKFLOW_FILE, workflow_id=WORKFLOW_ID,
        )
        self.assertEqual(selected["id"], 42)


class ArtifactTests(unittest.TestCase):
    def test_selects_exact_artifact(self) -> None:
        selected = MODULE.select_artifact([artifact()], run(), COMMIT)
        self.assertEqual(selected["id"], 555)

    def test_rejects_expired(self) -> None:
        with self.assertRaises(MODULE.DeployError):
            MODULE.select_artifact([artifact(expired=True)], run(), COMMIT)

    def test_rejects_other_run(self) -> None:
        with self.assertRaises(MODULE.DeployError):
            MODULE.select_artifact([artifact(run_id=99)], run(), COMMIT)

    def test_rejects_duplicates(self) -> None:
        with self.assertRaises(MODULE.DeployError):
            MODULE.select_artifact([artifact(), artifact(id=556)], run(), COMMIT)

    def test_rejects_malformed_digest(self) -> None:
        with self.assertRaises(MODULE.DeployError):
            MODULE.select_artifact([artifact(digest="sha256:xyz")], run(), COMMIT)

    def test_rejects_path_traversal_zip(self) -> None:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("../candidate.json", "{}")
        with self.assertRaises(MODULE.DeployError):
            MODULE.safe_extract_candidate(buffer.getvalue())

    def test_rejects_extra_zip_member(self) -> None:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("candidate.json", "{}")
            archive.writestr("run.sh", "echo unsafe")
        with self.assertRaises(MODULE.DeployError):
            MODULE.safe_extract_candidate(buffer.getvalue())

    def test_rejects_invalid_json(self) -> None:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("candidate.json", "{not json")
        with self.assertRaises(MODULE.DeployError):
            MODULE.safe_extract_candidate(buffer.getvalue())


class MigrationTests(unittest.TestCase):
    def test_checksum_is_order_independent_of_input_dict(self) -> None:
        files = {"128_x.py": b"revision = '128'", "127_y.py": b"revision = '127'"}
        reversed_files = dict(reversed(list(files.items())))
        self.assertEqual(MODULE.migrations_checksum(files),
                         MODULE.migrations_checksum(reversed_files))

    def test_checksum_changes_with_any_byte(self) -> None:
        base = {"128_x.py": b"revision = '128'"}
        changed = {"128_x.py": b"revision = '128' "}
        self.assertNotEqual(MODULE.migrations_checksum(base),
                            MODULE.migrations_checksum(changed))

    def test_single_head(self) -> None:
        files = {
            "1.py": b"revision = '1'\ndown_revision = None",
            "2.py": b"revision = '2'\ndown_revision = '1'",
        }
        self.assertEqual(MODULE.single_head(files), "2")

    def test_unexpected_migration_file_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            versions = Path(directory) / "services/backend/alembic/versions"
            versions.mkdir(parents=True)
            (versions / "128_x.py").write_text("revision = '128'", encoding="utf-8")
            (versions / "helper.py").write_text("x = 1", encoding="utf-8")
            with self.assertRaises(MODULE.DeployError):
                MODULE.read_migrations(directory)

    def test_two_heads_rejected(self) -> None:
        files = {
            "1.py": b"revision = '1'\ndown_revision = None",
            "2.py": b"revision = '2'\ndown_revision = '1'",
            "3.py": b"revision = '3'\ndown_revision = '1'",
        }
        with self.assertRaises(MODULE.DeployError):
            MODULE.single_head(files)


class OverrideTests(unittest.TestCase):
    def test_renders_only_digest_pinned_app_images(self) -> None:
        text = MODULE.render_image_override({
            "backend": f"ghcr.io/mxlxtxff/ttxvpn-backend@{DIGEST}",
            "bot": f"ghcr.io/mxlxtxff/ttxvpn-bot@{DIGEST}",
        })
        self.assertIn("image: ghcr.io/mxlxtxff/ttxvpn-backend@sha256:", text)
        self.assertNotIn("postgres", text)
        self.assertNotIn("environment", text)

    def test_rejects_mutable_tag(self) -> None:
        with self.assertRaises(MODULE.DeployError):
            MODULE.render_image_override({"backend": "ghcr.io/mxlxtxff/ttxvpn-backend:latest"})

    def test_rejects_infrastructure_service(self) -> None:
        with self.assertRaises(MODULE.DeployError):
            MODULE.render_image_override({"postgres": f"ghcr.io/x@{DIGEST}"})


class ImageValidationTests(unittest.TestCase):
    def inspected(self, **overrides) -> dict:
        base = {
            "Architecture": "amd64",
            "Config": {"Labels": {
                "org.opencontainers.image.revision": COMMIT,
                "org.opencontainers.image.version": "v1.0.0",
                "org.opencontainers.image.source": "https://github.com/MXLXTXFF/ttxvpn",
            }},
            "RepoDigests": [f"ghcr.io/mxlxtxff/ttxvpn-backend@{DIGEST}"],
        }
        base.update(overrides)
        return base

    def test_accepts_matching_image(self) -> None:
        MODULE.validate_pulled_image("backend", self.inspected(), manifest())

    def test_rejects_wrong_revision(self) -> None:
        data = self.inspected()
        data["Config"]["Labels"]["org.opencontainers.image.revision"] = OTHER_COMMIT
        with self.assertRaises(MODULE.DeployError):
            MODULE.validate_pulled_image("backend", data, manifest())

    def test_rejects_wrong_architecture(self) -> None:
        with self.assertRaises(MODULE.DeployError):
            MODULE.validate_pulled_image("backend", self.inspected(Architecture="arm64"), manifest())

    def test_rejects_digest_substitution(self) -> None:
        data = self.inspected(RepoDigests=[f"ghcr.io/mxlxtxff/ttxvpn-backend@{OTHER_DIGEST}"])
        with self.assertRaises(MODULE.DeployError):
            MODULE.validate_pulled_image("backend", data, manifest())


def runtime_snapshot(manifest_data: dict, root: Path | None = None) -> dict:
    containers = {}
    for service, name in MODULE.EXPECTED_CONTAINERS.items():
        digest = manifest_data["images"].get(service, {}).get("digest", DIGEST)
        containers[service] = {
            "name": name, "id": f"id-{service}", "image_id": f"img-{service}",
            "image_ref": f"local-{service}:latest", "state": "running",
            "restart_count": 0, "repo_digests": digest, "mounts": [],
        }
    if root is not None:
        def bind(source: Path, destination: str) -> dict:
            return {"type": "bind", "source": str(source), "destination": destination}
        containers["scheduler"]["mounts"] = [
            bind(root / "infrastructure/postgres", "/run/backup-deployment/postgres"),
            bind(root / "docs", "/run/backup-deployment/docs"),
            bind(root / "docker-compose.yml", "/run/backup-deployment/docker-compose.yml"),
            bind(root / "README.md", "/run/backup-deployment/README.md"),
            {"type": "volume", "source": "backup_data", "destination": "/app/backups"},
            {"type": "tmpfs", "source": None, "destination": "/run/backup-tmp"},
        ]
        containers["backend"]["mounts"] = [
            bind(root / "README.md", "/run/backend-installation-probe"),
        ]
    return {
        "hostname": os.uname().nodename, "project": "ttxvpn",
        "origin_url": MANIFEST.REPOSITORY_URL,
        "origin_fetch_url": MODULE.APPROVED_SSH_FETCH_URL,
        "head_sha": manifest_data["source"]["commit"],
        "branch": "main", "dirty": False,
        "containers": containers, "db_revision": "128",
        "env_keys": [f"K{index}" for index in range(130)],
        "env_template_keys": [f"K{index}" for index in range(130)],
        "pending": {"payments": 0, "autopay_due": 0, "provisioning": 0, "cleanup_jobs": 0},
        "redis": {"maxmemory": "536870912", "policy": "volatile-lfu"},
        "pgbackrest": {"pitr_enabled": "false"},
        "aggregates": {"users": ("6", "abc"), "payments": ("2", "def"), "alembic": ("1", "128")},
        "bot_state": "hash",
    }


def config(tmp: Path) -> dict:
    env_line = "".join(f"K{index}=synthetic\n" for index in range(128)) + (
        "NEXT_PUBLIC_SITE_URL=https://vpn-dev.twentur.net\n"
        "NEXT_PUBLIC_BOT_USERNAME=TTXVPNDEVbot\n"
    )
    (tmp / ".env").write_text(env_line, encoding="utf-8")
    (tmp / ".env.example").write_text(env_line, encoding="utf-8")
    return {
        "schema_version": 1, "project_dir": str(tmp),
        "repository_id": MANIFEST.REPOSITORY_ID, "repository_name": MANIFEST.REPOSITORY_NAME,
        "origin_url": MANIFEST.REPOSITORY_URL, "workflow_file": MANIFEST.WORKFLOW_FILE,
        "hostname": os.uname().nodename, "dev_origin": "https://vpn-dev.twentur.net",
        "state_dir": str(tmp / "state"),
        "compose_project": "ttxvpn", "backend_port": 53080, "frontend_port": 53090,
        "max_manifest_age_days": 30, "health_timeout_seconds": 30, "observe_seconds": 0,
    }


class ConfigTests(unittest.TestCase):
    def test_example_config_has_exactly_the_supported_keys(self) -> None:
        example = json.loads(
            (HERE / "config.example.json").read_text(encoding="utf-8")
        )
        self.assertEqual(set(example), MODULE.CONFIG_KEYS)
        self.assertEqual(example["repository_id"], MODULE.manifest_schema.REPOSITORY_ID)
        self.assertEqual(example["compose_project"], "ttxvpn")

    def test_rejects_foreign_project(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            example = json.loads(
                (HERE / "config.example.json").read_text(encoding="utf-8")
            )
            example["compose_project"] = "other"
            path = Path(directory) / "config.json"
            path.write_text(json.dumps(example), encoding="utf-8")
            with self.assertRaises(MODULE.DeployError):
                MODULE.load_config(path)


class RuntimeValidationTests(unittest.TestCase):
    def test_accepts_dev_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            conf = config(Path(directory))
            MODULE.validate_runtime(runtime_snapshot(manifest(), Path(directory)), conf)

    def test_rejects_prod_host(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            conf = config(Path(directory))
            conf["hostname"] = "prod.example.invalid"
            with self.assertRaises(MODULE.DeployError):
                MODULE.validate_runtime(runtime_snapshot(manifest(), Path(directory)), conf)

    def test_rejects_foreign_project(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            conf = config(Path(directory))
            snapshot = runtime_snapshot(manifest())
            snapshot["project"] = "other"
            with self.assertRaises(MODULE.DeployError):
                MODULE.validate_runtime(snapshot, conf)

    def test_rejects_missing_container(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            conf = config(Path(directory))
            snapshot = runtime_snapshot(manifest())
            del snapshot["containers"]["frontend"]
            with self.assertRaises(MODULE.DeployError):
                MODULE.validate_runtime(snapshot, conf)

    def test_rejects_db_head_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            conf = config(Path(directory))
            snapshot = runtime_snapshot(manifest())
            snapshot["db_revision"] = "127"
            with self.assertRaises(MODULE.DeployError):
                MODULE.validate_runtime(snapshot, conf)

    def test_rejects_pending_payment(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            conf = config(Path(directory))
            snapshot = runtime_snapshot(manifest())
            snapshot["pending"]["payments"] = 1
            with self.assertRaises(MODULE.DeployError):
                MODULE.validate_runtime(snapshot, conf)

    def test_rejects_env_key_drift(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            conf = config(Path(directory))
            snapshot = runtime_snapshot(manifest())
            snapshot["env_keys"] = snapshot["env_keys"][:-1]
            with self.assertRaises(MODULE.DeployError):
                MODULE.validate_runtime(snapshot, conf)

    def test_rejects_redis_policy_change(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            conf = config(Path(directory))
            snapshot = runtime_snapshot(manifest())
            snapshot["redis"]["policy"] = "allkeys-lru"
            with self.assertRaises(MODULE.DeployError):
                MODULE.validate_runtime(snapshot, conf)

    def test_rejects_backup_mount_from_another_checkout(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            conf = config(Path(directory))
            snapshot = runtime_snapshot(manifest(), Path(directory))
            snapshot["containers"]["scheduler"]["mounts"][0]["source"] = "/srv/other/infrastructure/postgres"
            with self.assertRaises(MODULE.DeployError):
                MODULE.validate_runtime(snapshot, conf)

    def test_rejects_enabled_pitr(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            conf = config(Path(directory))
            snapshot = runtime_snapshot(manifest())
            snapshot["pgbackrest"]["pitr_enabled"] = "true"
            with self.assertRaises(MODULE.DeployError):
                MODULE.validate_runtime(snapshot, conf)


class RealTreeTests(unittest.TestCase):
    def test_real_migration_tree_has_single_head(self) -> None:
        root = HERE.parents[1]
        files = MODULE.read_migrations(root)
        self.assertEqual(MODULE.single_head(files), "128")
        self.assertNotIn("__init__.py", files)


class PreflightContractTests(unittest.TestCase):
    def test_terminal_payment_statuses_cover_the_backend_contract(self) -> None:
        import re
        source = (
            HERE.parents[1] / "services/backend/app/services/payment_checker.py"
        ).read_text(encoding="utf-8")
        match = re.search(r"TERMINAL_STATUSES\s*=\s*\(([^)]*)\)", source)
        self.assertIsNotNone(match)
        backend = set(re.findall(r'"([a-z_]+)"', match.group(1)))
        self.assertTrue(backend <= set(MODULE.TERMINAL_PAYMENT_STATUSES))
        self.assertIn("'wrong_amount'", MODULE.PREFLIGHT_SQL)


class RollbackOverrideTests(unittest.TestCase):
    def test_accepts_recorded_rollback_tags(self) -> None:
        text = MODULE.render_rollback_override({
            "backend": "ttxvpn-backend:rollback-abcdef123456-1",
            "scheduler": "ttxvpn-scheduler:rollback-abcdef123456-1",
        })
        self.assertIn("image: ttxvpn-backend:rollback-", text)

    def test_rejects_registry_digest_or_foreign_name(self) -> None:
        for reference in (
            f"ghcr.io/mxlxtxff/ttxvpn-backend@{DIGEST}",
            "ttxvpn-backend:latest",
            "other-backend:rollback-1",
            "ttxvpn-scheduler:rollback-resent-1",
            "ttxvpn-backend:rollback-resent-1\n",
        ):
            with self.assertRaises(MODULE.DeployError):
                MODULE.render_rollback_override({"backend": reference})

    def test_rejects_non_application_service(self) -> None:
        with self.assertRaises(MODULE.DeployError):
            MODULE.render_rollback_override({"postgres": "ttxvpn-database:rollback-1"})


class FailurePathTests(unittest.TestCase):
    def test_backup_failure_stops_before_restore(self) -> None:
        from unittest import mock

        docker = SimpleNamespace(env_var=lambda container, name: "synthetic")
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.object(
                MODULE.subprocess, "run",
                return_value=SimpleNamespace(returncode=1, stderr=b"failure"),
            ):
                with self.assertRaises(MODULE.DeployError):
                    MODULE.backup_database(docker, None, Path(directory))
            self.assertFalse((Path(directory) / "metadata.json").exists())

    def test_health_failure_is_bounded_and_raises(self) -> None:
        ticks = iter(range(0, 10_000))
        context = SimpleNamespace(
            config={"backend_port": 1, "frontend_port": 2, "health_timeout_seconds": 10},
            http_get=lambda url: (500, b""),
            clock=lambda: next(ticks),
            sleep=lambda seconds: None,
        )
        with self.assertRaises(MODULE.DeployError):
            MODULE.health(context, "backend")


class PlanTests(unittest.TestCase):
    def test_noop_when_every_digest_matches(self) -> None:
        plan = MODULE.plan_deployment(manifest(), runtime_snapshot(manifest()))
        self.assertEqual(plan["action"], "noop")

    def test_only_changed_services(self) -> None:
        snapshot = runtime_snapshot(manifest())
        snapshot["containers"]["bot"]["repo_digests"] = OTHER_DIGEST
        plan = MODULE.plan_deployment(manifest(), snapshot)
        self.assertEqual(plan["action"], "deploy")
        self.assertEqual(set(plan["services"]), {"bot"})

    def test_backend_and_scheduler_are_always_paired(self) -> None:
        snapshot = runtime_snapshot(manifest())
        snapshot["containers"]["backend"]["repo_digests"] = OTHER_DIGEST
        plan = MODULE.plan_deployment(manifest(), snapshot)
        self.assertEqual(set(plan["services"]), {"backend", "scheduler"})

    def test_infrastructure_is_never_a_deploy_target(self) -> None:
        snapshot = runtime_snapshot(manifest())
        snapshot["containers"]["postgres"]["repo_digests"] = OTHER_DIGEST
        plan = MODULE.plan_deployment(manifest(), snapshot)
        self.assertNotIn("postgres", plan.get("services", {}))
        self.assertEqual(plan["infrastructure"]["policy"], "observed-not-managed")


class StateTests(unittest.TestCase):
    def test_durable_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            state = MODULE.StateStore(directory)
            state.begin({"commit": COMMIT})
            state.step("backup")
            self.assertEqual(state.load()["in_progress"]["step"], "backup")
            state.succeed({"commit": COMMIT})
            self.assertIsNone(state.load()["in_progress"])
            self.assertEqual(state.load()["last_successful"]["commit"], COMMIT)

    def test_unfinished_window_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            state = MODULE.StateStore(directory)
            state.begin({"commit": COMMIT})
            with self.assertRaises(MODULE.UnsafeState):
                MODULE.StateStore(directory).begin({"commit": OTHER_COMMIT})

    def test_failure_records_reason(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            state = MODULE.StateStore(directory)
            state.begin({"commit": COMMIT})
            state.fail("restore proof failed", unsafe=True)
            saved = state.load()["last_failed"]
            self.assertEqual(saved["reason"], "restore proof failed")
            self.assertTrue(saved["unsafe"])

    def test_resolving_unsafe_requires_marker_and_reason(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            state = MODULE.StateStore(directory)
            with self.assertRaises(MODULE.DeployError):
                state.resolve_unsafe("not unsafe")
            state.begin({"commit": COMMIT})
            state.fail("restore failed", unsafe=True)
            state.resolve_unsafe("operator inspected the stack; forward fix")
            self.assertFalse(state.load()["last_failed"]["unsafe"])
            self.assertEqual(
                state.load()["last_failed"]["resolution"],
                "operator inspected the stack; forward fix",
            )

    def test_host_lock_is_exclusive(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "lock"
            with MODULE.HostLock(path):
                with self.assertRaises(MODULE.DeployError):
                    with MODULE.HostLock(path):
                        pass
            self.assertEqual(stat_mode(path), 0o600)
            self.assertEqual(stat_mode(path.parent), 0o700)

    def test_failed_manual_rollback_persists_hold_and_unsafe(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            state = MODULE.StateStore(directory)
            state.succeed({"commit": COMMIT, "artifact_id": 555})
            state.rollback_failed("rollback did not reach healthy state")
            saved = state.load()
            self.assertTrue(saved["hold"])
            self.assertTrue(saved["last_failed"]["unsafe"])
            self.assertIsNone(saved["in_progress"])


class FakeDocker:
    """Minimal adapter recording every mutating call."""

    def __init__(self, snapshot: dict, manifest_data: dict, fail: str | None = None):
        self.snapshot = snapshot
        self.manifest_data = manifest_data
        self.fail = fail
        self.calls: list[list[str]] = []
        self.commands = types.SimpleNamespace(out=self._out, run=self._run)

    def _out(self, argv):
        self.calls.append(argv)
        if argv[:3] == ["git", "-C", str(self.snapshot.get("project_dir", ""))]:
            pass
        if "valkey-cli" in " ".join(argv) or "config get" in " ".join(argv):
            return "maxmemory\n536870912\nmaxmemory-policy\nvolatile-lfu"
        if "sha256sum" in " ".join(argv):
            return "hash  -\n"
        return ""

    def _run(self, argv, **kwargs):
        self.calls.append(argv)
        if self.fail and self.fail in " ".join(argv):
            return SimpleNamespace(returncode=1, stdout="", stderr="")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    def containers(self):
        return self.snapshot["containers"]

    def db_scalar(self, sql):
        self.calls.append(["db_scalar", sql])
        if "alembic_version" in sql:
            return self.snapshot["db_revision"]
        return "128"

    def db_script(self, sql):
        self.calls.append(["db_script", sql])
        if sql is MODULE.PREFLIGHT_SQL:
            return "\n".join(f"{key}|{value}" for key, value in self.snapshot["pending"].items())
        return "users|6|abc\nalembic|1|128"

    def env_var(self, container, name):
        return "false"

    def compose(self, *args, override=None):
        self.calls.append(["compose", *args])
        return ""

    def compose_argv(self, *args, override=None):
        return ["compose", *args]

    def pull(self, reference):
        self.calls.append(["pull", reference])
        if self.fail == "pull":
            raise MODULE.DeployError("registry unavailable")

    def image_inspect(self, reference):
        return {
            "Id": "img", "Architecture": "amd64",
            "Config": {"Labels": {
                "org.opencontainers.image.revision": COMMIT,
                "org.opencontainers.image.version": "v1.0.0",
                "org.opencontainers.image.source": "https://github.com/MXLXTXFF/ttxvpn",
            }},
            "RepoDigests": [reference],
        }


class FakeCommands:
    def __init__(self, project_dir: Path):
        self.project_dir = str(project_dir)

    def out(self, argv):
        if argv[:2] == ["git", "-C"]:
            if "remote" in argv:
                return (MANIFEST.REPOSITORY_URL if "--push" in argv
                        else MODULE.APPROVED_SSH_FETCH_URL)
            if "rev-parse" in argv:
                return COMMIT
            if "symbolic-ref" in argv:
                return "main"
            if "status" in argv:
                return ""
        return ""

    def run(self, argv, **kwargs):
        return SimpleNamespace(returncode=0, stdout="", stderr="")


class CycleTests(unittest.TestCase):
    def context(self, directory: Path, *, origin=COMMIT, fail=None) -> tuple:
        conf = config(directory)
        conf["project_dir"] = str(directory)
        versions = directory / "services/backend/alembic/versions"
        versions.mkdir(parents=True)
        (versions / "128_x.py").write_text("revision = '128'\n", encoding="utf-8")
        manifest_data = manifest()
        manifest_data["source"]["migrations_sha256"] = MODULE.migrations_checksum(
            MODULE.read_migrations(directory)
        )
        snapshot = runtime_snapshot(manifest_data, directory)
        docker = FakeDocker(snapshot, manifest_data, fail=fail)
        commands = FakeCommands(directory)
        command_calls = []
        commands_out, commands_run = commands.out, commands.run

        def out(argv):
            command_calls.append(argv)
            return commands_out(argv)

        def run_(argv, **kwargs):
            command_calls.append(argv)
            return commands_run(argv, **kwargs)

        commands.out, commands.run = out, run_
        state = MODULE.StateStore(directory / "state")
        payload = artifact_payload(manifest_data)
        context = MODULE.Context(
            config=conf, state=state, docker=docker, commands=commands,
            github_runs=lambda: [run()],
            github_artifacts=lambda run_id: [artifact(run_id=run_id, digest="sha256:" + __import__("hashlib").sha256(payload).hexdigest())],
            github_download=lambda artifact_id: payload,
            origin_main=lambda: origin,
            http_get=lambda url: (200, b"1.0.0"),
            clock=lambda: 0.0, sleep=lambda seconds: None,
        )
        return context, docker, command_calls, snapshot

    def test_plan_noop_with_matching_runtime(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            context, docker, _calls, _snapshot = self.context(Path(directory))
            result = MODULE.run_cycle(context, "plan")
            self.assertEqual(result["action"], "noop")

    def test_repeated_success_is_noop(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            context, _docker, _calls, _snapshot = self.context(Path(directory))
            context.state.succeed({"commit": COMMIT, "artifact_id": 555})
            downloads = []
            context.github_download = lambda artifact_id: downloads.append(artifact_id) or b""
            result = MODULE.run_cycle(context, "once")
            self.assertEqual(result["action"], "noop")
            self.assertEqual(downloads, [])

    def test_branch_movement_before_mutation_stops_execution(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            context, docker, _calls, _snapshot = self.context(Path(directory), origin=OTHER_COMMIT)
            plan = MODULE.plan_deployment(manifest(), _snapshot)
            with self.assertRaises(MODULE.DeployError):
                MODULE.execute(context, manifest(), plan, artifact(), "sha256:" + "0" * 64)
            self.assertFalse(any(call[0] == "pull" for call in docker.calls))

    def test_registry_unavailable_does_not_touch_containers(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            context, docker, _calls, snapshot = self.context(Path(directory), fail="pull")
            plan = MODULE.plan_deployment(manifest(), snapshot)
            with self.assertRaises(MODULE.DeployError):
                MODULE.execute(context, manifest(), plan, artifact(), "sha256:" + "0" * 64)
            self.assertFalse(any(call[:2] == ["compose", "up"] for call in docker.calls))
            self.assertTrue(context.state.load()["last_failed"])

    def test_unsafe_state_disables_further_polls(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            context, docker, _calls, _snapshot = self.context(Path(directory))
            context.state.begin({"commit": COMMIT})
            context.state.fail("restore proof failed", unsafe=True)
            with self.assertRaises(MODULE.UnsafeState):
                MODULE.run_cycle(context, "once")
            self.assertFalse(any(call[0] == "pull" for call in docker.calls))

    def test_two_failures_of_one_candidate_stop_retries(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            context, docker, _calls, _snapshot = self.context(Path(directory))
            identity = {
                "commit": COMMIT, "run_id": 42, "run_attempt": 1,
                "artifact_id": 555, "manifest_digest": "sha256:" + "0" * 64,
            }
            for _ in range(2):
                context.state.begin(identity)
                context.state.fail("synthetic failure")
            with self.assertRaises(MODULE.UnsafeState):
                MODULE.run_cycle(context, "once")
            self.assertFalse(any(call[0] == "pull" for call in docker.calls))

    def test_hold_after_manual_rollback_blocks_polls(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            context, docker, _calls, _snapshot = self.context(Path(directory))
            context.state.manual_rollback("test")
            with self.assertRaises(MODULE.UnsafeState):
                MODULE.run_cycle(context, "once")
            self.assertFalse(any(call[0] == "pull" for call in docker.calls))

    def test_noop_requires_a_healthy_stack(self) -> None:
        import itertools
        with tempfile.TemporaryDirectory() as directory:
            context, _docker, _calls, _snapshot = self.context(Path(directory))
            ticks = itertools.count()
            context.clock = lambda: next(ticks)
            context.http_get = lambda url: (503, b"")
            with self.assertRaises(MODULE.DeployError):
                MODULE.run_cycle(context, "once")

    def test_artifact_digest_mismatch_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            context, _docker, _calls, _snapshot = self.context(Path(directory))
            context.github_artifacts = lambda run_id: [
                artifact(run_id=run_id, digest="sha256:" + "0" * 64)
            ]
            with self.assertRaises(MODULE.DeployError):
                MODULE.run_cycle(context, "plan")

    def test_conflicting_digest_set_for_same_commit_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            context, _docker, _calls, _snapshot = self.context(Path(directory))
            context.state.succeed({
                "commit": COMMIT, "images": {"backend": OTHER_DIGEST},
            })
            with self.assertRaises(MODULE.DeployError):
                MODULE.run_cycle(context, "plan")

    def test_partial_previous_digest_set_for_same_commit_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            context, _docker, _calls, _snapshot = self.context(Path(directory))
            context.state.succeed({
                "commit": COMMIT, "artifact_id": 999,
                "images": {"frontend": DIGEST},
            })
            with self.assertRaises(MODULE.DeployError) as caught:
                MODULE.run_cycle(context, "plan")
            self.assertIn("digest set", str(caught.exception))

    def test_pending_payment_blocks_plan(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            context, _docker, _calls, snapshot = self.context(Path(directory))
            context.docker.snapshot = copy.deepcopy(snapshot)
            context.docker.db_script = lambda sql: (
                "payments|1\nautopay_due|0\nprovisioning|0\ncleanup_jobs|0"
                if sql is MODULE.PREFLIGHT_SQL else "users|6|abc\nalembic|1|128"
            )
            with self.assertRaises(MODULE.DeployError):
                MODULE.run_cycle(context, "plan")

    def _saved_success_context(self, directory: Path) -> tuple:
        context, docker, _calls, snapshot = self.context(directory)
        context.state.succeed({
            "commit": COMMIT, "artifact_id": 555,
            "images": {"backend": DIGEST, "scheduler": DIGEST, "bot": DIGEST, "frontend": DIGEST},
            "window_start": "2026-12-17T00:00:00Z",
        })
        context.state.polled({"commit": "previous", "result": "deploy"})
        return context, docker, snapshot

    def test_saved_success_healthy_noop_checks_both_health_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            context, docker, _snapshot = self._saved_success_context(Path(directory))
            before = context.state.load()
            downloads = []
            health_urls = []
            context.github_download = lambda artifact_id: downloads.append(artifact_id) or b""
            context.http_get = lambda url: health_urls.append(url) or (200, b"1.0.0")
            result = MODULE.run_cycle(context, "once")
            self.assertEqual(result["action"], "noop")
            self.assertEqual(downloads, [])
            self.assertEqual(health_urls, [
                "http://127.0.0.1:53080/api/health/live",
                "http://127.0.0.1:53090/api/health/ready",
            ])
            self.assertEqual(docker.calls, [])
            after = context.state.load()
            self.assertEqual(after["last_successful"], before["last_successful"])
            self.assertEqual(after["last_poll"]["result"], "no-op")
            self.assertEqual(after["last_poll"]["artifact_id"], 555)
            self.assertNotEqual(after["last_poll"], before["last_poll"])

    def test_saved_success_noop_backend_unhealthy_preserves_state(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            context, docker, _snapshot = self._saved_success_context(Path(directory))
            before = context.state.load()
            clock = _FakeClock()
            context.clock = clock
            context.sleep = clock.sleep
            context.config["health_timeout_seconds"] = 10
            downloads = []
            health_urls = []
            context.github_download = lambda artifact_id: downloads.append(artifact_id) or b""
            context.http_get = lambda url: health_urls.append(url) or (503, b"")
            with self.assertRaises(MODULE.DeployError) as caught:
                MODULE.run_cycle(context, "once")
            self.assertIn("backend did not become healthy (status 503)", str(caught.exception))
            self.assertEqual(downloads, [])
            self.assertTrue(health_urls)
            self.assertTrue(all("/api/health/live" in url for url in health_urls))
            self.assertEqual(docker.calls, [])
            self.assertEqual(context.state.load(), before)

    def test_saved_success_noop_frontend_unhealthy_preserves_state(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            context, docker, _snapshot = self._saved_success_context(Path(directory))
            before = context.state.load()
            clock = _FakeClock()
            context.clock = clock
            context.sleep = clock.sleep
            context.config["health_timeout_seconds"] = 10
            downloads = []
            health_urls = []
            context.github_download = lambda artifact_id: downloads.append(artifact_id) or b""

            def http_get(url):
                health_urls.append(url)
                return (200, b"") if "/api/health/live" in url else (503, b"")

            context.http_get = http_get
            with self.assertRaises(MODULE.DeployError) as caught:
                MODULE.run_cycle(context, "once")
            self.assertIn("frontend did not become healthy (status 503)", str(caught.exception))
            self.assertEqual(downloads, [])
            self.assertEqual(health_urls[0], "http://127.0.0.1:53080/api/health/live")
            self.assertTrue(any("/api/health/ready" in url for url in health_urls))
            self.assertEqual(docker.calls, [])
            self.assertEqual(context.state.load(), before)

    def test_saved_success_noop_health_timeout_is_bounded_and_preserves_state(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            context, docker, _snapshot = self._saved_success_context(Path(directory))
            before = context.state.load()
            clock = _FakeClock()
            context.clock = clock
            context.sleep = clock.sleep
            context.config["health_timeout_seconds"] = 10
            context.http_get = lambda url: (_ for _ in ()).throw(TimeoutError("synthetic"))
            with self.assertRaises(MODULE.DeployError) as caught:
                MODULE.run_cycle(context, "once")
            self.assertIn("backend did not become healthy (TimeoutError)", str(caught.exception))
            self.assertEqual(clock.sleeps, [3, 3, 3, 3])
            self.assertGreaterEqual(clock.now, 10)
            self.assertEqual(docker.calls, [])
            self.assertEqual(context.state.load(), before)

    def test_plan_with_saved_success_is_read_only(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            context, docker, _snapshot = self._saved_success_context(Path(directory))
            before = context.state.load()
            downloads = []
            health_urls = []
            context.github_download = lambda artifact_id: downloads.append(artifact_id) or b""
            context.http_get = lambda url: health_urls.append(url) or (200, b"")
            result = MODULE.run_cycle(context, "plan")
            self.assertEqual(result["action"], "noop")
            self.assertEqual(downloads, [])
            self.assertEqual(health_urls, [])
            self.assertEqual(docker.calls, [])
            self.assertEqual(context.state.load(), before)

    @staticmethod
    def _mutating_docker_calls(calls: list[list[str]]) -> list[list[str]]:
        mutating = []
        compose_mutations = {
            "up", "stop", "run", "down", "start", "restart", "build", "pull", "rm",
        }
        docker_mutations = {"tag", "rm", "run", "pull", "stop", "start", "restart", "build"}
        for call in calls:
            if not call:
                continue
            if call[0] in {"pull", "tag", "rm", "stop", "start", "restart"}:
                mutating.append(call)
            elif call[0] == "compose" and len(call) > 1 and call[1] in compose_mutations:
                mutating.append(call)
            elif call[0] == "docker" and len(call) > 1:
                if call[1] == "image" and len(call) > 2 and call[2] in {
                    "rm", "tag", "build", "pull",
                }:
                    mutating.append(call)
                elif call[1] == "compose" and len(call) > 2 and call[2] in compose_mutations:
                    mutating.append(call)
                elif call[1] in docker_mutations:
                    mutating.append(call)
        return mutating

    def test_mutating_docker_call_detector_covers_real_deploy_commands(self) -> None:
        mutating = [
            ["docker", "tag", "img", "rollback"],
            ["docker", "image", "rm", "img"],
            ["docker", "rm", "-f", "name"],
            ["docker", "pull", "registry/image@sha256:" + "a" * 64],
            ["docker", "compose", "up", "-d", "backend"],
            ["compose", "stop", "-t", "30", "backend"],
            ["pull", "registry/image@sha256:" + "a" * 64],
        ]
        for call in mutating:
            self.assertTrue(self._mutating_docker_calls([call]), call)
        read_only = [
            ["docker", "exec", "ttxvpn-database", "psql"],
            ["docker", "ps"],
            ["docker", "inspect", "ttxvpn-backend"],
            ["compose", "logs", "backend"],
            ["db_scalar", "select 1"],
        ]
        self.assertEqual(self._mutating_docker_calls(read_only), [])

    def _runtime_digest_noop_context(self, directory: Path) -> tuple:
        context, docker, _calls, _snapshot = self.context(directory)
        context.state.succeed({"commit": OTHER_COMMIT, "artifact_id": 999})
        context.state.polled({"commit": "previous", "result": "deploy"})
        return context, docker

    def test_runtime_digest_noop_checks_both_health_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            context, docker, _calls, _snapshot = self.context(Path(directory))
            before = context.state.load()
            downloads = []
            original_download = context.github_download
            context.github_download = (
                lambda artifact_id: downloads.append(artifact_id) or original_download(artifact_id)
            )
            health_urls = []
            context.http_get = lambda url: health_urls.append(url) or (200, b"1.0.0")
            result = MODULE.run_cycle(context, "once")
            self.assertEqual(result["action"], "noop")
            self.assertEqual(downloads, [555])
            self.assertEqual(health_urls, [
                "http://127.0.0.1:53080/api/health/live",
                "http://127.0.0.1:53090/api/health/ready",
            ])
            self.assertEqual(context.state.load()["last_poll"]["result"], "no-op")
            self.assertEqual(context.state.load()["last_successful"], before["last_successful"])
            self.assertEqual(self._mutating_docker_calls(docker.calls), [])

    def test_runtime_digest_noop_backend_unhealthy_preserves_state(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            context, docker = self._runtime_digest_noop_context(Path(directory))
            before = context.state.load()
            clock = _FakeClock()
            context.clock = clock
            context.sleep = clock.sleep
            context.config["health_timeout_seconds"] = 10
            downloads = []
            original_download = context.github_download
            context.github_download = (
                lambda artifact_id: downloads.append(artifact_id) or original_download(artifact_id)
            )
            context.http_get = lambda url: (503, b"")
            with self.assertRaises(MODULE.DeployError) as caught:
                MODULE.run_cycle(context, "once")
            self.assertIn("backend did not become healthy (status 503)", str(caught.exception))
            self.assertEqual(downloads, [555])
            self.assertEqual(context.state.load(), before)
            self.assertEqual(self._mutating_docker_calls(docker.calls), [])

    def test_runtime_digest_noop_frontend_unhealthy_preserves_state(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            context, docker = self._runtime_digest_noop_context(Path(directory))
            before = context.state.load()
            clock = _FakeClock()
            context.clock = clock
            context.sleep = clock.sleep
            context.config["health_timeout_seconds"] = 10
            downloads = []
            original_download = context.github_download
            context.github_download = (
                lambda artifact_id: downloads.append(artifact_id) or original_download(artifact_id)
            )
            health_urls = []

            def http_get(url):
                health_urls.append(url)
                return (200, b"") if "/api/health/live" in url else (503, b"")

            context.http_get = http_get
            with self.assertRaises(MODULE.DeployError) as caught:
                MODULE.run_cycle(context, "once")
            self.assertIn("frontend did not become healthy (status 503)", str(caught.exception))
            self.assertEqual(downloads, [555])
            self.assertEqual(health_urls[0], "http://127.0.0.1:53080/api/health/live")
            self.assertTrue(any("/api/health/ready" in url for url in health_urls))
            self.assertEqual(context.state.load(), before)
            self.assertEqual(self._mutating_docker_calls(docker.calls), [])

    def test_runtime_digest_noop_network_error_is_bounded_and_preserves_state(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            context, docker = self._runtime_digest_noop_context(Path(directory))
            before = context.state.load()
            clock = _FakeClock()
            context.clock = clock
            context.sleep = clock.sleep
            context.config["health_timeout_seconds"] = 10
            downloads = []
            original_download = context.github_download
            context.github_download = (
                lambda artifact_id: downloads.append(artifact_id) or original_download(artifact_id)
            )
            context.http_get = lambda url: (_ for _ in ()).throw(ConnectionRefusedError("synthetic"))
            with self.assertRaises(MODULE.DeployError) as caught:
                MODULE.run_cycle(context, "once")
            self.assertIn("backend did not become healthy (ConnectionRefusedError)", str(caught.exception))
            self.assertEqual(downloads, [555])
            self.assertEqual(clock.sleeps, [3, 3, 3, 3])
            self.assertEqual(context.state.load(), before)
            self.assertEqual(self._mutating_docker_calls(docker.calls), [])


class CliTests(unittest.TestCase):
    def test_cli_plan_reads_token_stdin_and_runs_manual_mode(self) -> None:
        from unittest import mock
        token = "ghs_" + "e" * 36
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            conf = config(directory)
            config_path = directory / "deploy-config.json"
            config_path.write_text(json.dumps(conf), encoding="utf-8")
            context = SimpleNamespace(
                state=MODULE.StateStore(conf["state_dir"]),
                config=conf,
            )
            calls = []

            def build_context(cfg, received_token=None, *, actor=""):
                calls.append(("context", received_token, actor))
                return context

            def run_cycle(ctx, mode):
                calls.append(("cycle", mode))
                return {"action": "noop"}

            stdin = SimpleNamespace(buffer=io.BytesIO((token + "\n").encode()))
            with mock.patch.object(MODULE, "build_context", side_effect=build_context), \
                    mock.patch.object(MODULE, "run_cycle", side_effect=run_cycle), \
                    mock.patch.object(MODULE.sys, "stdin", stdin), \
                    mock.patch("builtins.print"):
                rc = MODULE.main([
                    "--config", str(config_path),
                    "--plan",
                    "--actor", "MXLXTXFF",
                    "--token-stdin",
                ])
        self.assertEqual(rc, 0)
        self.assertEqual(calls[0], ("context", token, "MXLXTXFF"))
        self.assertEqual(calls[1], ("cycle", "plan"))

    def test_cli_rejects_current_run_flag_removed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            conf = config(Path(directory))
            config_path = Path(directory) / "deploy-config.json"
            config_path.write_text(json.dumps(conf), encoding="utf-8")
            with self.assertRaises(SystemExit) as caught:
                MODULE.main(["--config", str(config_path), "--current-run", "--once"])
            self.assertEqual(caught.exception.code, 2)

class _FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class ExecDocker:
    """Docker double for a complete execute() window."""

    def __init__(self, root: Path, manifest_data: dict):
        self.root = root
        self.manifest = manifest_data
        self.calls: list[list[str]] = []
        self.before = runtime_snapshot(manifest_data, root)
        for service in MODULE.APP_SERVICES:
            self.before["containers"][service]["repo_digests"] = OTHER_DIGEST
        # frontend already runs the target digest: it must never be re-upped.
        self.before["containers"]["frontend"]["repo_digests"] = (
            manifest_data["images"]["frontend"]["digest"]
        )
        self.deployed: set[str] = set()
        self.rolled_back = False
        self.commands = SimpleNamespace(out=self._out, run=self._run)

    def _out(self, argv):
        self.calls.append(argv)
        if "valkey" in " ".join(argv):
            return "maxmemory\n536870912\nmaxmemory-policy\nvolatile-lfu"
        if "sha256sum" in " ".join(argv):
            return MODULE.EMPTY_SPOOL_SHA256 + "  -"
        return ""

    def _run(self, argv, **_kwargs):
        self.calls.append(argv)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    def containers(self):
        snapshot = copy.deepcopy(self.before["containers"])
        for service in self.deployed:
            if self.rolled_back:
                continue
            snapshot[service]["repo_digests"] = self.manifest["images"][service]["digest"]
            snapshot[service]["image_id"] = f"new-{service}"
        return snapshot

    def db_scalar(self, sql):
        self.calls.append(["db_scalar", sql])
        return "128"

    def db_script(self, sql):
        self.calls.append(["db_script", "preflight" if sql is MODULE.PREFLIGHT_SQL else "aggregate"])
        if sql is MODULE.PREFLIGHT_SQL:
            return "payments|0\nautopay_due|0\nprovisioning|0\ncleanup_jobs|0"
        return "users|6|abc\npayments|2|def\nalembic|1|128"

    def env_var(self, _container, _name):
        return "synthetic"

    def compose(self, *args, override=None):
        self.calls.append(["compose", *args])
        if args[0] == "up":
            service = args[-1]
            if override is not None and "rollback" in str(override):
                self.rolled_back = True
            else:
                self.deployed.add(service)
        return ""

    def compose_argv(self, *args, override=None):
        return ["compose", *args]

    def pull(self, reference):
        self.calls.append(["pull", reference])

    def image_inspect(self, reference):
        if "database" in reference:
            return {"Id": "db-image"}
        return {
            "Id": "img", "Architecture": "amd64",
            "Config": {"Labels": {
                "org.opencontainers.image.revision": COMMIT,
                "org.opencontainers.image.version": "v1.0.0",
                "org.opencontainers.image.source": "https://github.com/MXLXTXFF/ttxvpn",
            }},
            "RepoDigests": [reference],
        }


class ExecCommands:
    def __init__(self):
        self.calls: list[list[str]] = []

    def out(self, argv):
        self.calls.append(argv)
        if argv[-1] == MODULE.AGGREGATE_SQL:
            return "users|6|abc\npayments|2|def\nalembic|1|128"
        if "alembic_version" in " ".join(argv):
            return "128"
        if argv[:2] == ["git", "-C"]:
            if "remote" in argv:
                return (MANIFEST.REPOSITORY_URL if "--push" in argv
                        else MODULE.APPROVED_SSH_FETCH_URL)
            if "rev-parse" in argv:
                return COMMIT
            if "symbolic-ref" in argv:
                return "main"
            if "status" in argv:
                return ""
        return ""

    def run(self, argv, **_kwargs):
        self.calls.append(argv)
        return SimpleNamespace(returncode=0, stdout="", stderr="")


class DockerContainerTests(unittest.TestCase):
    def test_container_snapshot_reads_image_repo_digests(self) -> None:
        calls = []

        class FakeCommands:
            def run(self, argv, **kwargs):
                calls.append(argv)
                if argv[:2] == ["docker", "ps"]:
                    return SimpleNamespace(returncode=0, stdout="cid123\n", stderr="")
                if argv[:3] == ["docker", "inspect", "cid123"]:
                    data = [{
                        "Id": "cid123", "Name": "/ttxvpn-backend",
                        "Image": "sha256:image123", "RestartCount": 0,
                        "State": {"Status": "running"},
                        "Config": {
                            "Image": "ghcr.io/mxlxtxff/ttxvpn-backend@sha256:" + "a" * 64,
                            "Labels": {
                                "com.docker.compose.project": "ttxvpn",
                                "com.docker.compose.service": "backend",
                            },
                        },
                        "Mounts": [],
                    }]
                    return SimpleNamespace(returncode=0, stdout=json.dumps(data), stderr="")
                if argv == ["docker", "image", "inspect", "sha256:image123"]:
                    data = [{"RepoDigests": [
                        "ghcr.io/mxlxtxff/ttxvpn-backend@sha256:" + "b" * 64,
                    ]}]
                    return SimpleNamespace(returncode=0, stdout=json.dumps(data), stderr="")
                raise AssertionError(argv)

        docker = MODULE.Docker(FakeCommands(), {
            "project_dir": ".", "compose_project": "ttxvpn",
        })
        containers = docker.containers()
        self.assertEqual(
            containers["backend"]["repo_digests"],
            "ghcr.io/mxlxtxff/ttxvpn-backend@sha256:" + "b" * 64,
        )
        self.assertEqual(containers["backend"]["image_id"], "sha256:image123")
        self.assertIn(["docker", "image", "inspect", "sha256:image123"], calls)


class RestoreProofTests(unittest.TestCase):
    def test_restore_proof_uses_tcp_and_removes_disposable_container(self) -> None:
        from unittest import mock
        calls = []

        class FakeCommands:
            def run(self, argv, **kwargs):
                calls.append(("run", argv, kwargs))
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            def out(self, argv):
                calls.append(("out", argv))
                if MODULE.AGGREGATE_SQL in argv:
                    return "users|6|abc\n"
                if "select version_num from alembic_version" in " ".join(argv):
                    return "128\n"
                return ""

        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            (directory / "database.dump").write_bytes(b"synthetic dump")
            metadata = {
                "revision": "128",
                "aggregates": {"users": ("6", "abc")},
            }
            def fake_subprocess(argv, **kwargs):
                calls.append(("subprocess", argv, kwargs))
                return SimpleNamespace(returncode=0, stderr=b"")

            with mock.patch.object(MODULE.subprocess, "run", side_effect=fake_subprocess):
                MODULE.restore_proof(
                    None, FakeCommands(), directory, metadata, "database-image"
                )
        run_commands = [item[1] for item in calls if item[0] in ("run", "out", "subprocess")]
        self.assertTrue(any("pg_isready" in cmd for cmd in run_commands))
        self.assertTrue(any("pg_restore" in cmd for cmd in run_commands))
        self.assertTrue(any("psql" in cmd for cmd in run_commands))
        for cmd in run_commands:
            if any(tool in cmd for tool in ("pg_isready", "pg_restore", "psql")):
                self.assertIn("-h", cmd)
                self.assertEqual(cmd[cmd.index("-h") + 1], "127.0.0.1")
        self.assertTrue(any(
            item[0] == "run" and item[1][:3] == ["docker", "rm", "-f"]
            for item in calls
        ))


class ExecuteTests(unittest.TestCase):
    def context(self, directory: Path, *, http_get=None):
        import itertools
        conf = config(directory)
        versions = directory / "services/backend/alembic/versions"
        versions.mkdir(parents=True)
        (versions / "128_x.py").write_text("revision = '128'\n", encoding="utf-8")
        manifest_data = manifest()
        docker = ExecDocker(directory, manifest_data)
        commands = ExecCommands()
        ticks = itertools.count()

        def default_http_get(url):
            if url.endswith("/"):
                return (200, b'<a href="https://t.me/TTXVPNDEVbot">bot</a>')
            return (200, b"1.0.0")

        context = MODULE.Context(
            config=conf, state=MODULE.StateStore(directory / "state"), docker=docker,
            commands=commands, github_runs=lambda: [], github_artifacts=lambda _id: [],
            github_download=lambda _id: b"", origin_main=lambda: COMMIT,
            http_get=http_get or default_http_get,
            clock=lambda: next(ticks), sleep=lambda _seconds: None,
        )
        context.baseline_aggregates = docker.before["aggregates"]
        context.baseline_bot_state = docker.before["bot_state"]
        context.baseline_containers = docker.before["containers"]
        plan = MODULE.plan_deployment(manifest_data, docker.before)
        return context, docker, commands, manifest_data, plan

    def fake_subprocess(self):
        from unittest import mock

        def fake_run(_argv, **kwargs):
            handle = kwargs.get("stdout")
            if handle is not None:
                handle.write(b"dump-bytes")
            return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

        return mock.patch.object(MODULE.subprocess, "run", side_effect=fake_run)

    def test_successful_window_updates_only_planned_services(self) -> None:
        with tempfile.TemporaryDirectory() as directory, self.fake_subprocess():
            context, docker, _commands, manifest_data, plan = self.context(Path(directory))
            self.assertEqual(set(plan["services"]), {"backend", "scheduler", "bot"})
            summary = MODULE.execute(context, manifest_data, plan, {"id": 555},
                                     "sha256:" + "0" * 64)
            self.assertEqual(set(summary["images"]), {"backend", "scheduler", "bot"})
            self.assertEqual(
                summary["app_digests"],
                {name: manifest_data["images"][name]["digest"] for name in MODULE.APP_SERVICES},
            )
            self.assertIsNotNone(context.state.load()["last_successful"])
            self.assertIsNone(context.state.load()["last_failed"])
            compose_ups = [call for call in docker.calls
                           if call[:3] == ["compose", "up", "-d"]]
            self.assertEqual(len(compose_ups), 3)
            self.assertFalse(any(call[-1] == "frontend" for call in compose_ups))
            for call in docker.calls:
                joined = " ".join(call)
                self.assertNotIn("down", call[:2])
                self.assertNotIn("prune", joined)

    def test_preflight_and_rollback_use_compose_run_flags_supported_by_cli(self) -> None:
        with tempfile.TemporaryDirectory() as directory, self.fake_subprocess():
            context, docker, _commands, manifest_data, plan = self.context(Path(directory))
            MODULE.execute(context, manifest_data, plan, {"id": 555},
                           "sha256:" + "0" * 64)
            run_calls = [call for call in docker.calls if call[:2] == ["compose", "run"]]
            self.assertTrue(run_calls)
            for call in run_calls:
                self.assertNotIn("--no-build", call)
                self.assertIn("--pull", call)
                self.assertEqual(call[call.index("--pull") + 1], "never")

    def test_post_check_failure_rolls_back_and_records_it(self) -> None:
        def http_get(url):
            if "/api/version" in url and not docker_flag["rolled"]:
                return (500, b"")
            return (200, b"1.0.0")

        docker_flag = {"rolled": False}
        with tempfile.TemporaryDirectory() as directory, self.fake_subprocess():
            context, docker, _commands, manifest_data, plan = self.context(
                Path(directory), http_get=http_get
            )
            original_compose = docker.compose

            def compose(*args, override=None):
                result = original_compose(*args, override=override)
                if docker.rolled_back:
                    docker_flag["rolled"] = True
                return result

            docker.compose = compose
            with self.assertRaises(MODULE.DeployError):
                MODULE.execute(context, manifest_data, plan, {"id": 555},
                               "sha256:" + "0" * 64)
            saved = context.state.load()["last_failed"]
            self.assertFalse(saved["unsafe"])
            rollback_file = Path(directory) / "state/rollback-images.yml"
            self.assertTrue(rollback_file.exists())
            self.assertIn("rollback-", rollback_file.read_text(encoding="utf-8"))

    def test_unverified_rollback_marks_state_unsafe(self) -> None:
        with tempfile.TemporaryDirectory() as directory, self.fake_subprocess():
            context, _docker, _commands, manifest_data, plan = self.context(
                Path(directory), http_get=lambda url: (503, b"")
            )
            with self.assertRaises(MODULE.DeployError):
                MODULE.execute(context, manifest_data, plan, {"id": 555},
                               "sha256:" + "0" * 64)
            self.assertTrue(context.state.load()["last_failed"]["unsafe"])

    def test_rollback_rejects_wrong_schema_and_pending_operations(self) -> None:
        refs = {"backend": "ttxvpn-backend:rollback-resent-1"}
        previous = {"backend": "old-image"}
        for mutate in ("schema", "pending"):
            with tempfile.TemporaryDirectory() as directory:
                context, docker, _commands, _manifest, _plan = self.context(Path(directory))
                original_scalar = docker.db_scalar
                original_script = docker.db_script
                if mutate == "schema":
                    docker.db_scalar = lambda sql: "127"
                else:
                    docker.db_script = lambda sql: (
                        "payments|1\nautopay_due|0\nprovisioning|0\ncleanup_jobs|0"
                    )
                self.assertFalse(MODULE.rollback_apps(context, refs, previous))
                self.assertFalse(any(call[:2] == ["compose", "stop"] for call in docker.calls))
                self.assertFalse(any(call[:2] == ["compose", "up"] for call in docker.calls))
                docker.db_scalar = original_scalar
                docker.db_script = original_script

    def test_schema_mismatch_after_stop_marks_unsafe_without_rollout(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            context, docker, _commands, manifest_data, plan = self.context(Path(directory))
            docker.db_scalar = lambda sql: "127"
            with self.assertRaises(MODULE.DeployError):
                MODULE.execute(context, manifest_data, plan, {"id": 555},
                               "sha256:" + "0" * 64)
            saved = context.state.load()["last_failed"]
            self.assertTrue(saved["unsafe"])
            self.assertFalse(any(call[:2] == ["compose", "up"] for call in docker.calls))




class ArtifactHardeningTests(unittest.TestCase):
    def test_rejects_missing_or_malformed_digest(self) -> None:
        for digest in (
            None, "", "sha256:xyz", "md5:abc", "sha256:" + "A" * 64,
            "sha256:" + "a" * 64 + "\n",
        ):
            with self.subTest(digest=digest), self.assertRaises(MODULE.DeployError):
                MODULE.select_artifact([artifact(digest=digest)], run(), COMMIT)

    def test_rejects_missing_or_expired_expiry(self) -> None:
        for expires_at in (None, "", "2099-01-01T00:00:00", "2000-01-01T00:00:00Z", "bad"):
            with self.subTest(expires_at=expires_at), self.assertRaises(MODULE.DeployError):
                MODULE.select_artifact([artifact(expires_at=expires_at)], run(), COMMIT)

    def test_rejects_expired_flag_missing_or_true(self) -> None:
        for value in (True, None, "false"):
            with self.subTest(value=value), self.assertRaises(MODULE.DeployError):
                MODULE.select_artifact([artifact(expired=value)], run(), COMMIT)

    def test_rejects_bad_artifact_id_and_foreign_workflow_run(self) -> None:
        for item in (
            artifact(id=0),
            artifact(id=None),
            artifact(workflow_run={
                "id": 42, "head_sha": OTHER_COMMIT, "head_branch": "main",
                "repository_id": MANIFEST.REPOSITORY_ID,
                "head_repository_id": MANIFEST.REPOSITORY_ID,
            }),
            artifact(workflow_run={"id": 99}),
            artifact(workflow_run={}),
            artifact(size_in_bytes=0),
        ):
            with self.subTest(item=item), self.assertRaises(MODULE.DeployError):
                MODULE.select_artifact([item], run(), COMMIT)

    def test_accepts_api_expiry_with_future_now(self) -> None:
        from datetime import datetime, timezone
        now = datetime(2026, 12, 18, tzinfo=timezone.utc)
        item = artifact(expires_at="2027-01-01T00:00:00Z")
        selected = MODULE.select_artifact([item], run(), COMMIT, now=now)
        self.assertEqual(selected["id"], 555)

    def test_rejects_archive_with_extra_directory_entry(self) -> None:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("candidate.json", "{}")
            archive.writestr("extra/", "")
        with self.assertRaises(MODULE.DeployError):
            MODULE.safe_extract_candidate(buffer.getvalue())

    def test_rejects_non_zip_artifact(self) -> None:
        with self.assertRaises(MODULE.DeployError):
            MODULE.safe_extract_candidate(b"not a zip archive")


class PaginationTests(unittest.TestCase):
    def api(self, pages):
        calls = []

        def fake(path):
            calls.append(path)
            page = int(path.rsplit("page=", 1)[1])
            return 200, json.dumps(pages[page]).encode()

        return fake, calls

    def test_reads_multiple_pages_bounded(self) -> None:
        pages = {
            1: {"total_count": 3, "jobs": [{"id": 1}, {"id": 2}]},
            2: {"total_count": 3, "jobs": [{"id": 3}]},
        }
        api, calls = self.api(pages)
        items = MODULE.paginate_github(api, "/path?filter=latest", "jobs", per_page=2)
        self.assertEqual([item["id"] for item in items], [1, 2, 3])
        self.assertEqual(len(calls), 2)
        self.assertIn("&per_page=2&page=1", calls[0])

    def test_rejects_incomplete_duplicate_or_errors(self) -> None:
        bad_pages = [
            {1: {"total_count": 3, "jobs": [{"id": 1}]}},
            {
                1: {"total_count": 3, "jobs": [{"id": 1}, {"id": 2}]},
                2: {"total_count": 3, "jobs": [{"id": 2}]},
            },
            {
                1: {"total_count": 3, "jobs": [{"id": 1}, {"id": 2}]},
                2: {"total_count": 4, "jobs": [{"id": 3}]},
            },
            {1: {"jobs": [{"id": 1}]}},
        ]
        for pages in bad_pages:
            api, _calls = self.api(pages)
            with self.subTest(pages=pages), self.assertRaises(MODULE.DeployError):
                MODULE.paginate_github(api, "/path", "jobs", per_page=2)

        def unavailable(_path):
            return 503, b""

        with self.assertRaises(MODULE.DeployError):
            MODULE.paginate_github(unavailable, "/path", "jobs", per_page=2)


class TokenAndAuthTests(unittest.TestCase):
    def test_read_token_stdin_accepts_single_token(self) -> None:
        token = "ghs_" + "a" * 36
        self.assertEqual(MODULE.read_token_stdin(io.BytesIO((token + "\n").encode())), token)

    def test_read_token_stdin_rejects_missing_multiline_oversize(self) -> None:
        for payload in (
            b"", b"\n", b"short", b"ghs_" + b"a" * 36 + b"\nsecond",
            b"ghs_" + b"a" * 4097,
        ):
            with self.subTest(size=len(payload)), self.assertRaises(MODULE.DeployError):
                MODULE.read_token_stdin(io.BytesIO(payload))

    def test_registry_auth_uses_isolated_temp_dir_and_cleans_up(self) -> None:
        import stat
        from unittest import mock
        token = "ghs_" + "b" * 36

        class FakeCommands:
            def __init__(self):
                self.calls = []

            def run(self, argv, **kwargs):
                self.calls.append((argv, kwargs))
                return SimpleNamespace(returncode=0, stdout="", stderr="")

        commands = FakeCommands()
        with tempfile.TemporaryDirectory() as parent:
            stale = Path(parent) / "docker-stale"
            stale.mkdir(mode=0o700)
            with MODULE.RegistryAuth(token, "MXLXTXFF", parent, commands=commands) as directory:
                self.assertFalse(stale.exists())
                info = os.stat(directory)
                self.assertEqual(stat.S_IMODE(info.st_mode), 0o700)
                self.assertTrue(str(directory).startswith(parent))
                argv, kwargs = commands.calls[0]
                self.assertEqual(argv[:2], ["docker", "login"])
                self.assertIn("--password-stdin", argv)
                self.assertNotIn(token, " ".join(argv))
                self.assertEqual(kwargs["input_bytes"], token.encode())
                self.assertEqual(kwargs["env"]["DOCKER_CONFIG"], str(directory))
            self.assertFalse(Path(directory).exists())

    def test_registry_auth_failure_cleans_up(self) -> None:
        class FailingCommands:
            def run(self, argv, **kwargs):
                return SimpleNamespace(returncode=1, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as parent:
            with self.assertRaises(MODULE.DeployError):
                with MODULE.RegistryAuth("ghs_" + "c" * 36, "MXLXTXFF", parent,
                                         commands=FailingCommands()):
                    pass
            self.assertEqual(list(Path(parent).iterdir()), [])

    def test_github_api_rejects_foreign_origin(self) -> None:
        with self.assertRaises(MODULE.DeployError):
            MODULE.github_api("ghs_" + "d" * 36, "https://evil.example/api")

    def test_redirect_strips_authorization_on_foreign_host_only(self) -> None:
        import urllib.request
        from unittest import mock

        def fake_super(self, req, fp, code, msg, headers, newurl):
            original = req.get_header("Authorization")
            return urllib.request.Request(newurl, headers={"Authorization": original})

        handler = MODULE._SameHostRedirect()
        req = urllib.request.Request(
            "https://api.github.com/repos/a/b/actions/artifacts/1/zip",
            headers={"Authorization": "Bearer synthetic-token"},
        )
        with mock.patch.object(urllib.request.HTTPRedirectHandler, "redirect_request", fake_super):
            same = handler.redirect_request(
                req, None, 302, "", {}, "https://api.github.com/next"
            )
            foreign = handler.redirect_request(
                req, None, 302, "", {},
                "https://productionresultsservices.blob.core.windows.net/x",
            )
            insecure = handler.redirect_request(
                req, None, 302, "", {}, "http://api.github.com/next"
            )
        self.assertEqual(same.get_header("Authorization"), "Bearer synthetic-token")
        self.assertIsNone(foreign.get_header("Authorization"))
        self.assertNotIn("Authorization", foreign.headers)
        self.assertIsNone(insecure)


class HttpGetTests(unittest.TestCase):
    def test_public_http_get_sends_explicit_user_agent(self) -> None:
        from unittest import mock

        class Response:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                return False

            def read(self):
                return b"ok"

        with mock.patch.object(MODULE.urllib.request, "urlopen", return_value=Response()) as opened:
            status, body = MODULE.http_get("https://vpn-dev.twentur.net/")
        self.assertEqual((status, body), (200, b"ok"))
        request = opened.call_args.args[0]
        self.assertEqual(request.get_header("User-agent"), "ttxvpn-deploy/1.0")


class ManualCycleHardeningTests(unittest.TestCase):
    def context(self, directory: Path, *, manifest_payload: bytes | None = None,
                workflow: dict | None = None):
        context, docker, calls, _snapshot = CycleTests().context(directory)
        if workflow is not None:
            context.github_workflow = lambda: workflow
        if manifest_payload is not None:
            import hashlib
            digest = "sha256:" + hashlib.sha256(manifest_payload).hexdigest()
            context.github_download = lambda artifact_id: manifest_payload
            context.github_artifacts = lambda run_id: [
                artifact(run_id=run_id, digest=digest)
            ]
        return context, docker, calls

    def test_wrong_workflow_metadata_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            context, docker, _calls = self.context(
                Path(directory),
                workflow={"id": WORKFLOW_ID, "path": ".github/workflows/other.yml",
                          "name": "ci", "state": "active"},
            )
            with self.assertRaises(MODULE.DeployError):
                MODULE.run_cycle(context, "plan")
            self.assertEqual(docker.calls, [])

    def test_foreign_dev_bot_username_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            manifest_data = manifest()
            manifest_data["build"]["public_config"]["bot_username"] = "TTXVPNbot"
            manifest_data["build"]["public_config"]["fingerprint"] = (
                MANIFEST.public_config_fingerprint(manifest_data["build"]["public_config"])
            )
            payload = artifact_payload(manifest_data)
            context, _docker, _calls = self.context(
                Path(directory), manifest_payload=payload
            )
            with self.assertRaises(MODULE.DeployError) as caught:
                MODULE.run_cycle(context, "plan")
            self.assertIn("DEV", str(caught.exception))

    def test_refuses_local_env_bot_username_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            context, docker, _calls = self.context(directory)
            env_path = directory / ".env"
            env_path.write_text(
                env_path.read_text(encoding="utf-8").replace(
                    "NEXT_PUBLIC_BOT_USERNAME=TTXVPNDEVbot",
                    "NEXT_PUBLIC_BOT_USERNAME=@TTXVPNbot",
                ),
                encoding="utf-8",
            )
            with self.assertRaises(MODULE.DeployError) as caught:
                MODULE.run_cycle(context, "plan")
            self.assertIn("NEXT_PUBLIC_BOT_USERNAME", str(caught.exception))
            self.assertFalse(any(call[0] == "pull" for call in docker.calls))

class RuntimeHardeningTests(unittest.TestCase):
    def test_rejects_unapproved_fetch_url_and_head_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            conf = config(Path(directory))
            snapshot = runtime_snapshot(manifest(), Path(directory))
            snapshot["origin_fetch_url"] = "git@evil.example:MXLXTXFF/ttxvpn.git"
            with self.assertRaises(MODULE.DeployError):
                MODULE.validate_runtime(snapshot, conf)
            snapshot = runtime_snapshot(manifest(), Path(directory))
            snapshot["origin_fetch_url"] = MANIFEST.REPOSITORY_URL
            with self.assertRaises(MODULE.DeployError):
                MODULE.validate_runtime(snapshot, conf)
            snapshot = runtime_snapshot(manifest(), Path(directory))
            snapshot["origin_url"] = "git@github.com:MXLXTXFF/ttxvpn.git"
            with self.assertRaises(MODULE.DeployError):
                MODULE.validate_runtime(snapshot, conf)
            snapshot = runtime_snapshot(manifest(), Path(directory))
            snapshot["head_sha"] = OTHER_COMMIT
            with self.assertRaises(MODULE.DeployError):
                MODULE.validate_runtime(snapshot, conf, expected_commit=COMMIT)

    def test_accepts_approved_ssh_fetch_and_https_push(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            conf = config(Path(directory))
            snapshot = runtime_snapshot(manifest(), Path(directory))
            snapshot["origin_fetch_url"] = MODULE.APPROVED_SSH_FETCH_URL
            snapshot["origin_url"] = MODULE.CANONICAL_PUSH_URL
            MODULE.validate_runtime(snapshot, conf, expected_commit=COMMIT)


class ExecuteGuardTests(unittest.TestCase):
    def test_origin_move_before_stop_refuses_without_stopping_services(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            context, docker, _commands, manifest_data, plan = ExecuteTests().context(
                Path(directory)
            )
            calls = iter([COMMIT, OTHER_COMMIT])
            context.origin_main = lambda: next(calls)
            with self.assertRaises(MODULE.DeployError):
                MODULE.execute(context, manifest_data, plan, {"id": 555},
                               "sha256:" + "0" * 64)
            self.assertFalse(any(call[:2] == ["compose", "stop"] for call in docker.calls))
            self.assertFalse(any(call[:2] == ["compose", "up"] for call in docker.calls))
            self.assertTrue(context.state.load()["last_failed"])
            self.assertFalse(context.state.load()["last_failed"]["unsafe"])

    def test_public_bot_link_check_rejects_other_username(self) -> None:
        with self.assertRaises(MODULE.DeployError):
            MODULE.verify_public_bot_link(b'<a href="https://t.me/TTXVPNbot">bot</a>',
                                          "TTXVPNDEVbot")
        MODULE.verify_public_bot_link(
            b'<a href="https://t.me/TTXVPNDEVbot">bot</a>', "TTXVPNDEVbot"
        )

if __name__ == "__main__":
    unittest.main()
