#!/usr/bin/env python3
"""Pull-based DEV deployment for TWENTUR VPN.

Fetch only a fully successful push run of the trusted main workflow, validate
its immutable candidate manifest, plan the minimal image-only update, and (in
`--once` mode) execute it inside an exclusive host lock with a durable state
machine, fresh backup/restore proof and a health-gated rollout.

Modes:
  --status   print the durable state (no network, no mutation)
  --plan     fetch, validate and print the deployment plan only
  --once     fetch, validate and execute one deployment window
  --rollback stop the stack back to the recorded previous app images

The downloaded artifact is data only. No shell from it is executed; the
override file is generated from the validated allowlist.

Exit codes: 0 success/no-op, 2 refused or failed safely (invalid input,
busy lock, registry/API error, failed gate with successful rollback), 4 the
stack may be unsafe and requires owner action.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import candidate_manifest as manifest_schema

EXIT_OK = 0
EXIT_REFUSED = 2
EXIT_UNSAFE = 4

APP_SERVICES = ("backend", "scheduler", "bot", "frontend")
EXPECTED_CONTAINERS = {
    "backend": "ttxvpn-backend",
    "scheduler": "ttxvpn-scheduler",
    "bot": "ttxvpn-bot",
    "frontend": "ttxvpn-frontend",
    "postgres": "ttxvpn-database",
    "redis": "ttxvpn-redis",
    "pgbackrest": "ttxvpn-pgbackrest",
}
EXPECTED_PROJECT = "ttxvpn"
REQUIRED_WORKFLOW_EVENT = "push"
STATE_SCHEMA = 1
HEX64 = re.compile(r"^[0-9a-f]{64}\Z")
DIGEST = re.compile(r"^sha256:[0-9a-f]{64}\Z")
GITHUB_ACTOR = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})\Z")
TOKEN_RE = re.compile(r"^[A-Za-z0-9_.-]{20,512}\Z")
APPROVED_SSH_FETCH_URL = "git@github-ttxvpn:MXLXTXFF/ttxvpn.git"
CANONICAL_PUSH_URL = manifest_schema.REPOSITORY_URL
ALLOWED_FETCH_URLS = {APPROVED_SSH_FETCH_URL}
EXPECTED_WORKFLOW_NAME = "ci"
GITHUB_API_ORIGIN = "https://api.github.com"
MAX_ARTIFACT_ZIP_BYTES = 1024 * 1024
MAX_CANDIDATE_JSON_BYTES = 65536
CONFIG_KEYS = {
    "schema_version", "project_dir", "repository_id", "repository_name",
    "origin_url", "workflow_file", "hostname", "dev_origin", "state_dir",
    "compose_project", "backend_port", "frontend_port",
    "max_manifest_age_days", "health_timeout_seconds", "observe_seconds",
}


class DeployError(RuntimeError):
    """A refusal or failed gate; the message never contains secrets."""


class UnsafeState(DeployError):
    """The stack may be inconsistent; automation must stop retrying."""


def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_config(path: str | Path) -> dict:
    with open(path, encoding="utf-8") as handle:
        config = json.load(handle)
    if not isinstance(config, dict) or set(config) != CONFIG_KEYS:
        raise DeployError("deploy config has missing or unexpected keys")
    if config["schema_version"] != 1:
        raise DeployError("unsupported deploy config schema")
    if config["repository_id"] != manifest_schema.REPOSITORY_ID:
        raise DeployError("deploy config repository id differs from the project")
    if config["repository_name"] != manifest_schema.REPOSITORY_NAME:
        raise DeployError("deploy config repository name differs from the project")
    if config["origin_url"] != manifest_schema.REPOSITORY_URL:
        raise DeployError("deploy config origin is not the canonical HTTPS URL")
    if config["workflow_file"] != manifest_schema.WORKFLOW_FILE:
        raise DeployError("deploy config workflow differs from the trusted workflow")
    for key in ("project_dir", "state_dir"):
        if not isinstance(config[key], str) or not config[key].startswith("/"):
            raise DeployError(f"{key} must be an absolute path")
    if config["compose_project"] != EXPECTED_PROJECT:
        raise DeployError("deploy config must target the ttxvpn project")
    if not str(config["dev_origin"]).startswith("https://"):
        raise DeployError("dev origin must be HTTPS")
    project_path = Path(config["project_dir"])
    if project_path.is_symlink():
        raise DeployError("project_dir must not be a symlink")
    resolved_project = project_path.resolve()
    resolved_state = Path(config["state_dir"]).resolve()
    if resolved_state == resolved_project or resolved_project not in resolved_state.parents:
        raise DeployError("state_dir must be inside the protected project directory")
    return config


# ─── Pure validation ────────────────────────────────────────────────────────

def _positive_int(value: object, where: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise DeployError(f"{where} must be a positive integer")
    return value


def select_run(runs: list[dict], origin_main: str, repository_id: int,
               workflow_file: str, workflow_id: int | None = None) -> dict:
    """Latest successful push run of main whose head is the current remote main."""
    if not HEX64.match(origin_main or ""):
        raise DeployError("remote main is not a full 64-hex SHA-256 commit")
    if workflow_id is not None:
        _positive_int(workflow_id, "workflow id")
    trusted = []
    for run in runs:
        if not isinstance(run, dict):
            continue
        if run.get("event") != REQUIRED_WORKFLOW_EVENT:
            continue
        if run.get("head_branch") != "main":
            continue
        if (run.get("head_sha") or "").lower() != origin_main:
            continue
        if not HEX64.match(str(run.get("head_sha") or "")):
            continue
        if (run.get("head_repository") or {}).get("id") != repository_id:
            continue
        if (run.get("repository") or {}).get("id") != repository_id:
            continue
        if workflow_id is not None and run.get("workflow_id") != workflow_id:
            continue
        if run.get("status") != "completed" or run.get("conclusion") != "success":
            continue
        if run.get("path") not in (workflow_file, workflow_file + "@main"):
            continue
        _positive_int(run.get("id"), "run id")
        _positive_int(run.get("run_number"), "run number")
        _positive_int(run.get("run_attempt"), "run attempt")
        trusted.append(run)
    if not trusted:
        raise DeployError("no successful trusted push run for the current main")
    return max(trusted, key=lambda run: (run["run_number"], run["run_attempt"]))


def _parse_expiry(value: object) -> datetime:
    if not isinstance(value, str):
        raise DeployError("artifact expiry is missing")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise DeployError("artifact expiry is not RFC 3339") from exc
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise DeployError("artifact expiry must be UTC")
    return parsed


def select_artifact(
    artifacts: list[dict], run: dict, commit: str, *,
    now: datetime | None = None,
) -> dict:
    if not HEX64.match(commit or ""):
        raise DeployError("artifact commit is not a full SHA-256")
    _positive_int(run.get("id"), "run id")
    _positive_int(run.get("run_attempt"), "run attempt")
    expected = f"ttxvpn-candidate-{commit}-{run['id']}-{run['run_attempt']}"
    if not isinstance(artifacts, list):
        raise DeployError("artifacts response is invalid")
    matches = []
    ids: set[int] = set()
    for item in artifacts:
        if not isinstance(item, dict):
            raise DeployError("artifact entry is not an object")
        artifact_id = _positive_int(item.get("id"), "artifact id")
        if artifact_id in ids:
            raise DeployError("duplicate artifact id in API response")
        ids.add(artifact_id)
        if item.get("name") != expected:
            continue
        matches.append(item)
    if len(matches) != 1:
        raise DeployError("exactly one matching candidate artifact must exist")
    artifact = matches[0]
    if artifact.get("expired") is not False:
        raise DeployError("candidate artifact is expired or expiry state is missing")
    expires = _parse_expiry(artifact.get("expires_at"))
    reference = now or datetime.now(timezone.utc)
    if expires <= reference:
        raise DeployError("candidate artifact has expired according to the API")
    workflow_run = artifact.get("workflow_run")
    if not isinstance(workflow_run, dict):
        raise DeployError("artifact workflow_run metadata is missing")
    for key, expected_value in (
        ("id", run["id"]),
        ("head_sha", commit),
        ("head_branch", "main"),
        ("repository_id", manifest_schema.REPOSITORY_ID),
        ("head_repository_id", manifest_schema.REPOSITORY_ID),
    ):
        if workflow_run.get(key) != expected_value:
            raise DeployError(f"artifact workflow_run.{key} differs from the candidate")
    digest = artifact.get("digest")
    if not isinstance(digest, str) or not DIGEST.match(digest):
        raise DeployError("artifact SHA-256 digest is missing or malformed")
    size = artifact.get("size_in_bytes")
    if size is not None and (not isinstance(size, int) or isinstance(size, bool) or size <= 0):
        raise DeployError("artifact size is invalid")
    return artifact


def safe_extract_candidate(payload: bytes) -> dict:
    """Read candidate.json from an artifact zip without trusting its paths."""
    if len(payload) > MAX_ARTIFACT_ZIP_BYTES:
        raise DeployError("artifact archive is too large")
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            infos = archive.infolist()
            if len(infos) != 1:
                raise DeployError("artifact must contain exactly candidate.json")
            info = infos[0]
            if (
                info.is_dir()
                or info.filename != "candidate.json"
                or info.file_size > MAX_CANDIDATE_JSON_BYTES
                or info.compress_size > MAX_ARTIFACT_ZIP_BYTES
                or info.flag_bits & 0x1
            ):
                raise DeployError("artifact must contain exactly one plain candidate.json")
            raw = archive.read("candidate.json")
    except zipfile.BadZipFile as exc:
        raise DeployError("artifact is not a valid zip archive") from exc
    if len(raw) > MAX_CANDIDATE_JSON_BYTES:
        raise DeployError("candidate.json is too large")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise DeployError("candidate.json is not valid JSON") from exc


def migrations_checksum(files: dict[str, bytes]) -> str:
    """SHA-256 over sorted `relative path NUL blob sha256 LF` records."""
    lines = []
    for name in sorted(files):
        lines.append(f"{name}\0{hashlib.sha256(files[name]).hexdigest()}\n")
    return hashlib.sha256("".join(lines).encode("utf-8")).hexdigest()


MIGRATION_FILE = re.compile(r"^[0-9]{3}_[A-Za-z0-9_]+[.]py\Z")


def read_migrations(project_dir: str | Path) -> dict[str, bytes]:
    """Only numbered migration files; `__init__.py` and helpers are not migrations."""
    root = Path(project_dir) / "services/backend/alembic/versions"
    files = {}
    for path in sorted(root.glob("*.py")):
        if path.name == "__init__.py":
            continue
        if not MIGRATION_FILE.match(path.name):
            raise DeployError(f"unexpected file in the migrations directory: {path.name}")
        files[path.name] = path.read_bytes()
    if not files:
        raise DeployError("no migrations found in the checkout")
    return files


def single_head(files: dict[str, bytes]) -> str:
    revisions: set[str] = set()
    parents: set[str] = set()
    for name, payload in files.items():
        text = payload.decode("utf-8", errors="replace")
        match = re.search(r'^revision(?::\s*str)?\s*=\s*["\']([^"\']+)["\']', text, re.M)
        if not match:
            raise DeployError(f"migration without a revision in {name}")
        revisions.add(match.group(1))
        for parent in re.findall(r'^down_revision(?::[^\n=]+)?\s*=\s*["\']([^"\']+)["\']', text, re.M):
            parents.add(parent)
    heads = sorted(revisions - parents)
    if len(heads) != 1:
        raise DeployError("migrations do not have exactly one head")
    return heads[0]


def render_image_override(images: dict[str, str]) -> str:
    """Minimal image-only Compose override for the allowlisted app services."""
    if set(images) - set(APP_SERVICES):
        raise DeployError("override contains a non-application service")
    lines = ["# Generated by ttxvpn deploy: image-only, no env, mounts or commands.", "services:"]
    for service in APP_SERVICES:
        if service not in images:
            continue
        reference = images[service]
        if "@sha256:" not in reference or not DIGEST.match(reference.rsplit("@", 1)[1]):
            raise DeployError("override image is not pinned by digest")
        lines.extend([f"  {service}:", f"    image: {reference}"])
    return "\n".join(lines) + "\n"


ROLLBACK_TAG = re.compile(
    r"^ttxvpn-(backend|scheduler|bot|frontend):rollback-[A-Za-z0-9._-]+\Z"
)


def render_rollback_override(refs: dict[str, str]) -> str:
    """Image-only override with the exact immutable local rollback tags."""
    if set(refs) - set(APP_SERVICES):
        raise DeployError("rollback override contains a non-application service")
    lines = ["# Generated by ttxvpn deploy: rollback images only.", "services:"]
    for service in APP_SERVICES:
        if service not in refs:
            continue
        match = ROLLBACK_TAG.match(refs[service])
        if not match or match.group(1) != service:
            raise DeployError("rollback reference is not an immutable local tag for this service")
        lines.extend([f"  {service}:", f"    image: {refs[service]}"])
    return "\n".join(lines) + "\n"


def validate_pulled_image(service: str, inspected: dict, manifest: dict) -> None:
    expected = manifest["images"][service]
    labels = (inspected.get("Config") or {}).get("Labels") or {}
    if inspected.get("Architecture") != manifest["build"]["architecture"]:
        raise DeployError(f"{service} image architecture mismatch")
    if labels.get("org.opencontainers.image.revision") != manifest["source"]["commit"]:
        raise DeployError(f"{service} image revision label mismatch")
    if labels.get("org.opencontainers.image.version") != "v1.0.0":
        raise DeployError(f"{service} image version label mismatch")
    if labels.get("org.opencontainers.image.source") != "https://github.com/MXLXTXFF/ttxvpn":
        raise DeployError(f"{service} image source label mismatch")
    repo_digests = inspected.get("RepoDigests") or []
    if f"{expected['ref']}@{expected['digest']}" not in repo_digests:
        raise DeployError(f"{service} image digest is not the manifest digest")


def validate_runtime(
    snapshot: dict, config: dict, *, expected_commit: str | None = None,
) -> None:
    if snapshot["hostname"] != config["hostname"]:
        raise DeployError("this host is not the configured DEV target")
    if snapshot["project"] != config["compose_project"]:
        raise DeployError("Compose project is not the DEV project")
    if snapshot.get("origin_url") != config["origin_url"]:
        raise DeployError("checkout push URL is not the canonical HTTPS repository")
    if snapshot.get("origin_fetch_url") not in ALLOWED_FETCH_URLS:
        raise DeployError("checkout fetch URL is not an approved repository URL")
    if expected_commit is not None:
        if not HEX64.match(expected_commit or "") or snapshot.get("head_sha") != expected_commit:
            raise DeployError("checkout HEAD differs from the verified candidate commit")
    if snapshot["branch"] != "main":
        raise DeployError("checkout is not on main")
    if snapshot["dirty"]:
        raise DeployError("checkout has uncommitted changes")
    if set(snapshot["containers"]) != set(EXPECTED_CONTAINERS):
        raise DeployError("running service set differs from the expected seven")
    for service, name in EXPECTED_CONTAINERS.items():
        if snapshot["containers"][service]["name"] != name:
            raise DeployError(f"container identity mismatch for {service}")
        if snapshot["containers"][service]["state"] != "running":
            raise DeployError(f"{service} is not running")
    if snapshot["db_revision"] != manifest_schema.DB_SCHEMA_HEAD:
        raise DeployError("database revision is not 128")
    if set(snapshot["env_keys"]) != set(snapshot["env_template_keys"]):
        raise DeployError("runtime .env keys differ from the template")
    if len(snapshot["env_keys"]) != 130:
        raise DeployError("runtime .env does not have the expected 130 names")
    for name, count in snapshot["pending"].items():
        if count:
            raise DeployError(f"pending operation detected: {name}")
    if snapshot["redis"]["maxmemory"] != "536870912":
        raise DeployError("Valkey maxmemory is not 512MiB")
    if snapshot["redis"]["policy"] != "volatile-lfu":
        raise DeployError("Valkey policy is not volatile-lfu")
    if snapshot["pgbackrest"]["pitr_enabled"] != "false":
        raise DeployError("PITR must stay disabled")

    project_dir = Path(config["project_dir"]).resolve()
    expected_scheduler_binds = {
        "/run/backup-deployment/postgres": project_dir / "infrastructure/postgres",
        "/run/backup-deployment/docs": project_dir / "docs",
        "/run/backup-deployment/docker-compose.yml": project_dir / "docker-compose.yml",
        "/run/backup-deployment/README.md": project_dir / "README.md",
    }
    scheduler_binds = {
        mount["destination"]: Path(mount["source"]).resolve()
        for mount in snapshot["containers"]["scheduler"]["mounts"]
        if mount["type"] == "bind"
    }
    if scheduler_binds != {key: value.resolve() for key, value in expected_scheduler_binds.items()}:
        raise DeployError("scheduler backup mounts do not point at this checkout")
    backend_binds = {
        mount["destination"]: Path(mount["source"]).resolve()
        for mount in snapshot["containers"]["backend"]["mounts"]
        if mount["type"] == "bind"
    }
    if backend_binds != {"/run/backend-installation-probe": (project_dir / "README.md").resolve()}:
        raise DeployError("backend installation probe mount is not this checkout")


def app_image_digests(manifest: dict) -> dict[str, str]:
    return {
        name: manifest["images"][name]["digest"]
        for name in APP_SERVICES
    }


def plan_deployment(manifest: dict, snapshot: dict) -> dict:
    """Minimal app-service update; infrastructure is never changed here."""
    changes = {}
    for service in APP_SERVICES:
        running = snapshot["containers"][service]
        target = manifest["images"][service]
        changes[service] = {
            "from_image": running["image_ref"],
            "from_image_id": running["image_id"],
            "to_ref": target["ref"],
            "to_digest": target["digest"],
            "changed": target["digest"] not in running.get("repo_digests", ""),
        }
    infrastructure = {
        "policy": "observed-not-managed",
        "postgres": snapshot["containers"]["postgres"]["image_id"],
        "redis": snapshot["containers"]["redis"]["image_id"],
        "pgbackrest": snapshot["containers"]["pgbackrest"]["image_id"],
    }
    if changes["backend"]["changed"] or changes["scheduler"]["changed"]:
        # Same image and a shared runtime contract: update them together.
        changes["backend"]["changed"] = True
        changes["scheduler"]["changed"] = True
    if not any(item["changed"] for item in changes.values()):
        return {"action": "noop", "services": changes, "infrastructure": infrastructure}
    return {
        "action": "deploy",
        "services": {name: item for name, item in changes.items() if item["changed"]},
        "unchanged": [name for name, item in changes.items() if not item["changed"]],
        "infrastructure": infrastructure,
    }


# ─── Durable state and locking ──────────────────────────────────────────────

class StateStore:
    def __init__(self, directory: str | Path):
        self.directory = Path(directory)
        self.path = self.directory / "state.json"

    def empty(self) -> dict:
        return {
            "schema_version": STATE_SCHEMA,
            "last_poll": None,
            "in_progress": None,
            "last_successful": None,
            "last_failed": None,
            "hold": None,
        }

    def load(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return self.empty()
        if data.get("schema_version") != STATE_SCHEMA:
            raise UnsafeState("deploy state schema is unknown")
        return data

    def save(self, data: dict) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        os.chmod(self.directory, 0o700)
        descriptor, temporary = tempfile.mkstemp(dir=self.directory, prefix=".state-")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(data, handle, indent=1, sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temporary, 0o600)
            os.replace(temporary, self.path)
            directory = os.open(self.directory, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def begin(self, identity: dict) -> dict:
        state = self.load()
        if state["in_progress"]:
            raise UnsafeState(
                "a previous deployment window did not finish; inspect state and resume manually"
            )
        state["in_progress"] = {
            "identity": identity, **identity, "started_at": utcnow(), "step": "started",
        }
        self.save(state)
        return state

    def step(self, name: str) -> None:
        state = self.load()
        if not state["in_progress"]:
            raise UnsafeState("no deployment window is in progress")
        state["in_progress"]["step"] = name
        state["in_progress"]["updated_at"] = utcnow()
        self.save(state)

    def succeed(self, summary: dict) -> None:
        state = self.load()
        state["last_successful"] = {**summary, "at": utcnow()}
        state["in_progress"] = None
        state["last_failed"] = None
        self.save(state)

    def fail(self, reason: str, *, unsafe: bool = False) -> None:
        state = self.load()
        identity = (state["in_progress"] or {}).get("identity") or {}
        previous = state["last_failed"] or {}
        attempts = 1
        if previous.get("identity") == identity and identity:
            attempts = int(previous.get("attempts") or 0) + 1
        state["last_failed"] = {
            "at": utcnow(), "reason": reason, "unsafe": unsafe,
            "identity": identity, "attempts": attempts,
            "in_progress": state["in_progress"],
        }
        state["in_progress"] = None
        self.save(state)

    def resolve_unsafe(self, reason: str) -> None:
        state = self.load()
        failed = state["last_failed"] or {}
        held = state.get("hold") or {}
        if not failed.get("unsafe") and not held:
            raise DeployError("the state is neither unsafe nor on hold")
        if failed:
            failed["unsafe"] = False
            failed["attempts"] = 0
            failed["resolved_at"] = utcnow()
            failed["resolution"] = reason
            state["last_failed"] = failed
        if held:
            held["released_at"] = utcnow()
            held["resolution"] = reason
            state["hold"] = None
            state.setdefault("history", []).append({"hold": held})
        self.save(state)

    def manual_rollback(self, reason: str) -> None:
        state = self.load()
        state["hold"] = {
            "reason": reason, "at": utcnow(), "in_progress": state["in_progress"],
        }
        state["in_progress"] = None
        state["last_successful"] = None
        state["last_failed"] = {"at": utcnow(), "reason": f"manual rollback: {reason}",
                                "unsafe": False}
        self.save(state)

    def rollback_failed(self, reason: str) -> None:
        """Manual rollback could not prove a healthy state; block automation."""
        state = self.load()
        state["hold"] = {
            "reason": f"manual rollback failed: {reason}",
            "at": utcnow(),
            "in_progress": state["in_progress"],
        }
        state["in_progress"] = None
        state["last_failed"] = {
            "at": utcnow(), "reason": reason, "unsafe": True,
        }
        self.save(state)

    def polled(self, summary: dict) -> None:
        state = self.load()
        state["last_poll"] = {**summary, "at": utcnow()}
        self.save(state)


class HostLock:
    """Exclusive flock; a busy lock skips instead of interrupting work."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.handle = None

    def __enter__(self) -> "HostLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(self.path.parent, 0o700)
        self.handle = open(self.path, "a+", encoding="utf-8")
        os.chmod(self.path, 0o600)
        try:
            fcntl.flock(self.handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            self.handle.close()
            self.handle = None
            raise DeployError("another deployment holds the host lock") from exc
        return self

    def __exit__(self, *_exc) -> None:
        if self.handle is not None:
            fcntl.flock(self.handle, fcntl.LOCK_UN)
            self.handle.close()
            self.handle = None


# ─── Command adapters ──────────────────────────────────────────────────────

class Commands:
    """Thin subprocess adapter; argv lists only, never a shell string."""

    def __init__(self, cwd: str | Path | None = None):
        self.cwd = str(cwd) if cwd else None

    def run(self, argv: list[str], *, check: bool = True,
            input_bytes: bytes | None = None,
            env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        run_env = None
        if env:
            run_env = {**os.environ, **env}
        if input_bytes is None:
            result = subprocess.run(
                argv, cwd=self.cwd, check=False, text=True,
                capture_output=True, stdin=subprocess.DEVNULL, env=run_env,
            )
        else:
            result = subprocess.run(
                argv, cwd=self.cwd, check=False, input=input_bytes,
                capture_output=True, env=run_env,
            )
        if check and result.returncode != 0:
            raise DeployError(f"command failed ({result.returncode}): {argv[1:3]}")
        return result

    def out(self, argv: list[str]) -> str:
        return self.run(argv).stdout.strip()


class Docker:
    def __init__(self, commands: Commands, config: dict):
        self.commands = commands
        self.config = config
        self.project_dir = Path(config["project_dir"])
        self.env: dict[str, str] | None = None

    def _run(self, argv: list[str], *, check: bool = True,
             input_bytes: bytes | None = None) -> subprocess.CompletedProcess:
        return self.commands.run(argv, check=check, input_bytes=input_bytes, env=self.env)

    def _out(self, argv: list[str]) -> str:
        return self._run(argv).stdout.strip()

    def compose_argv(self, *args: str, override: Path | None = None) -> list[str]:
        argv = [
            "docker", "compose", "--project-name", self.config["compose_project"],
            "--env-file", str(self.project_dir / ".env"),
            "-f", "docker-compose.yml",
        ]
        if override is not None:
            argv.extend(["-f", str(override)])
        return [*argv, *args]

    def compose(self, *args: str, override: Path | None = None) -> str:
        return self._out(self.compose_argv(*args, override=override))

    def containers(self) -> dict[str, dict]:
        raw = self._out([
            "docker", "ps",
            "--filter", f"label=com.docker.compose.project={self.config['compose_project']}",
            "--format", "{{.ID}}",
        ])
        found = {}
        for container_id in raw.split():
            data = json.loads(self._out(["docker", "inspect", container_id]))[0]
            labels = data.get("Config", {}).get("Labels") or {}
            service = labels.get("com.docker.compose.service")
            if labels.get("com.docker.compose.project") != self.config["compose_project"]:
                raise DeployError("container label does not match the DEV project")
            if service in found:
                raise DeployError(f"duplicate running container for {service}")
            image = self.image_inspect(data["Image"])
            found[service] = {
                "name": data["Name"].lstrip("/"),
                "id": data["Id"],
                "image_id": data["Image"],
                "image_ref": data["Config"]["Image"],
                "state": data["State"]["Status"],
                "restart_count": data["RestartCount"],
                "repo_digests": " ".join(image.get("RepoDigests") or []),
                "mounts": [
                    {
                        "type": mount.get("Type"),
                        "source": mount.get("Source"),
                        "destination": mount.get("Destination"),
                    }
                    for mount in data.get("Mounts") or []
                ],
            }
        return found

    def image_inspect(self, reference: str) -> dict:
        return json.loads(self._out(["docker", "image", "inspect", reference]))[0]

    def pull(self, reference: str) -> None:
        self._run(["docker", "pull", reference])

    def db_scalar(self, sql: str) -> str:
        return self._out([
            "docker", "exec", "ttxvpn-database", "sh", "-c",
            f'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc {shlex_quote(sql)}',
        ]).strip()

    def db_script(self, sql: str) -> str:
        result = self._run(
            ["docker", "exec", "-i", "ttxvpn-database", "sh", "-c",
             'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tA -F "|"'],
            input_bytes=sql.encode(),
        )
        return result.stdout if isinstance(result.stdout, str) else result.stdout.decode()

    def env_var(self, container: str, name: str) -> str:
        if not re.match(r"^[A-Z][A-Z0-9_]*$", name):
            raise DeployError("invalid environment name")
        return self._out([
            "docker", "exec", container, "sh", "-c", f'printf %s "${name}"',
        ])


class RegistryAuth:
    """Temporary 0700 Docker config for one GHCR login; removed on all exits."""

    def __init__(self, token: str, actor: str, parent_dir: str | Path,
                 commands: Commands | None = None):
        if not isinstance(token, str) or not TOKEN_RE.match(token):
            raise DeployError("registry token input is missing or malformed")
        if not isinstance(actor, str) or not GITHUB_ACTOR.match(actor):
            raise DeployError("registry username is malformed")
        self.token = token
        self.actor = actor
        self.parent_dir = Path(parent_dir)
        self.commands = commands or Commands()
        self.directory: Path | None = None
        self.previous_env: dict[str, str] | None = None

    def __enter__(self) -> Path:
        self.parent_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.parent_dir, 0o700)
        for stale in self.parent_dir.glob("docker-*"):
            if stale.is_symlink() or not stale.is_dir():
                continue
            try:
                info = stale.lstat()
            except OSError:
                continue
            if info.st_uid == os.geteuid():
                shutil.rmtree(stale)
        try:
            self.directory = Path(tempfile.mkdtemp(prefix="docker-", dir=self.parent_dir))
            os.chmod(self.directory, 0o700)
            env = {"DOCKER_CONFIG": str(self.directory)}
            result = self.commands.run(
                ["docker", "login", "ghcr.io", "--username", self.actor,
                 "--password-stdin"],
                check=False, input_bytes=self.token.encode("utf-8"), env=env,
            )
            if result.returncode != 0:
                raise DeployError("GHCR login failed; containers were not stopped")
        except Exception:
            if self.directory is not None:
                try:
                    self._cleanup()
                except Exception:
                    pass
            raise
        return self.directory

    def env(self) -> dict[str, str]:
        if self.directory is None:
            raise DeployError("registry auth is not active")
        return {"DOCKER_CONFIG": str(self.directory)}

    def _cleanup(self) -> None:
        if self.directory is not None:
            shutil.rmtree(self.directory, ignore_errors=False)
            if self.directory.exists():
                raise DeployError("temporary Docker credential directory was not removed")
            self.directory = None

    def __exit__(self, *_exc) -> None:
        self._cleanup()


def shlex_quote(value: str) -> str:
    return "'" + value.replace("'", "'\\''") + "'"


def read_env_keys(path: Path) -> list[str]:
    keys = []
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)=", line)
        if match:
            keys.append(match.group(1))
    return sorted(keys)


def read_public_env(path: Path) -> dict[str, str]:
    """Read only the two owner-confirmed public DEV values, never secrets."""
    wanted = {"NEXT_PUBLIC_SITE_URL": "site_url", "NEXT_PUBLIC_BOT_USERNAME": "bot_username"}
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line)
        if match and match.group(1) in wanted:
            value = match.group(2).strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            values[wanted[match.group(1)]] = value
    return values


# Mirrors app/services/payment_checker.py TERMINAL_STATUSES (contract-tested)
# plus the legacy `expired` status.
TERMINAL_PAYMENT_STATUSES = (
    "completed", "failed", "cancelled", "wrong_amount", "refunded", "expired",
)

PREFLIGHT_SQL = f"""
select 'payments', count(*) from payments
  where status not in ({", ".join(repr(item) for item in TERMINAL_PAYMENT_STATUSES)});
select 'autopay_due', count(*) from autopay_attempts
  where status in ('charging', 'charged_pending_provision', 'autopay_reconciliation_required')
     or (status = 'pending' and (scheduled_for <= now() or panel_dispatch_started));
select 'provisioning', count(*) from subscription_provisioning
  where status in ('prepared', 'dispatching', 'reconciliation_required');
select 'cleanup_jobs', count(*) from remnawave_profile_cleanup_jobs
  where status in ('pending', 'dispatching');
"""

AGGREGATE_SQL = """
select 'users', count(*), coalesce(md5(string_agg(id::text, ',' order by id)), '') from users;
select 'payments', count(*), coalesce(md5(string_agg(id::text, ',' order by id)), '') from payments;
select 'alembic', 1, version_num from alembic_version;
"""


def parse_pipe_rows(output: str) -> list[list[str]]:
    return [line.split("|") for line in output.splitlines() if line]


def pending_counts(output: str) -> dict[str, int]:
    counts = {}
    for row in parse_pipe_rows(output):
        if len(row) != 2:
            raise DeployError("unexpected preflight row")
        counts[row[0]] = int(row[1])
    return counts


def aggregate_map(output: str) -> dict[str, tuple[str, str]]:
    return {row[0]: (row[1], row[2]) for row in parse_pipe_rows(output) if len(row) == 3}


# ─── Backup and restore proof ──────────────────────────────────────────────

def backup_database(docker: Docker, commands: Commands, directory: Path) -> dict:
    directory.mkdir(parents=True, exist_ok=True)
    os.chmod(directory, 0o700)
    user = docker.env_var("ttxvpn-database", "POSTGRES_USER")
    database = docker.env_var("ttxvpn-database", "POSTGRES_DB")
    dump = directory / "database.dump"
    with open(dump, "wb") as handle:
        result = subprocess.run(
            ["docker", "exec", "ttxvpn-database", "pg_dump", "-U", user, "-d", database, "-Fc"],
            check=False, stdout=handle, stderr=subprocess.PIPE,
        )
    if result.returncode != 0 or dump.stat().st_size == 0:
        raise DeployError("pg_dump failed; deployment stops")
    globals_file = directory / "globals.sql"
    with open(globals_file, "wb") as handle:
        result = subprocess.run(
            ["docker", "exec", "ttxvpn-database", "pg_dumpall", "-U", user, "--globals-only"],
            check=False, stdout=handle, stderr=subprocess.PIPE,
        )
    if result.returncode != 0:
        raise DeployError("pg_dumpall globals failed; deployment stops")
    for path in (dump, globals_file):
        os.chmod(path, 0o600)
        with open(path, "rb") as handle:
            os.fsync(handle.fileno())
    metadata = {
        "created_at": utcnow(),
        "revision": docker.db_scalar("select version_num from alembic_version"),
        "aggregates": aggregate_map(docker.db_script(AGGREGATE_SQL)),
        "dump_sha256": hashlib.sha256(dump.read_bytes()).hexdigest(),
        "dump_bytes": dump.stat().st_size,
        "globals_sha256": hashlib.sha256(globals_file.read_bytes()).hexdigest(),
    }
    (directory / "metadata.json").write_text(json.dumps(metadata, indent=1), encoding="utf-8")
    os.chmod(directory / "metadata.json", 0o600)
    return metadata


def restore_proof(docker: Docker, commands: Commands, directory: Path, metadata: dict,
                  image: str) -> None:
    name = f"ttxvpn-restore-{int(time.time())}"
    started = False
    try:
        commands.run([
            "docker", "run", "-d", "--rm", "--name", name, "--network", "none",
            "--label", "ttxvpn.restore-proof=true",
            "-e", "POSTGRES_PASSWORD=synthetic-restore-only",
            "-e", "POSTGRES_USER=restore",
            "-e", "POSTGRES_DB=restore",
            "-e", "PITR_ENABLED=false",
            image,
        ])
        started = True
        deadline = time.time() + 120
        while time.time() < deadline:
            if commands.run([
                "docker", "exec", name, "pg_isready", "-h", "127.0.0.1", "-U", "restore",
            ], check=False).returncode == 0:
                break
            time.sleep(2)
        else:
            raise DeployError("restore database did not become ready")
        with open(directory / "database.dump", "rb") as handle:
            result = subprocess.run(
                ["docker", "exec", "-i", name, "pg_restore", "-h", "127.0.0.1", "-U", "restore",
                 "-d", "restore", "--no-owner", "--no-privileges", "--exit-on-error"],
                check=False, stdin=handle, stderr=subprocess.PIPE,
            )
        if result.returncode != 0:
            raise DeployError("pg_restore failed on the disposable server")
        revision = commands.out([
            "docker", "exec", name, "psql", "-h", "127.0.0.1", "-U", "restore", "-d", "restore",
            "-tAc", "select version_num from alembic_version",
        ]).strip()
        if revision != metadata["revision"]:
            raise DeployError("restored revision differs from the backup")
        aggregates = aggregate_map(commands.out([
            "docker", "exec", name, "psql", "-h", "127.0.0.1", "-U", "restore", "-d", "restore",
            "-tA", "-F", "|", "-c", AGGREGATE_SQL,
        ]))
        if aggregates != metadata["aggregates"]:
            raise DeployError("restored aggregates differ from the backup")
    finally:
        if started:
            commands.run(["docker", "rm", "-f", name], check=False)


# ─── Main cycle ────────────────────────────────────────────────────────────

@dataclass
class Context:
    config: dict
    state: StateStore
    docker: Docker
    commands: Commands
    github_runs: callable
    github_artifacts: callable
    github_download: callable
    origin_main: callable
    http_get: callable
    clock: callable = time.time
    sleep: callable = time.sleep
    events: list = field(default_factory=list)
    baseline_aggregates: dict = field(default_factory=dict)
    baseline_bot_state: str = ""
    baseline_containers: dict = field(default_factory=dict)
    github_workflow: callable | None = None
    token: str = ""
    actor: str = ""

    def event(self, name: str, **data) -> None:
        self.events.append({"event": name, "at": utcnow(), **data})


def snapshot_runtime(context: Context) -> dict:
    config = context.config
    docker = context.docker
    containers = docker.containers()
    project_dir = Path(config["project_dir"])
    hostname = os.uname().nodename
    origin_fetch = context.commands.out([
        "git", "-C", str(project_dir), "remote", "get-url", "origin",
    ])
    origin_push = context.commands.out([
        "git", "-C", str(project_dir), "remote", "get-url", "--push", "origin",
    ])
    head_sha = context.commands.out([
        "git", "-C", str(project_dir), "rev-parse", "HEAD",
    ]).strip().lower()
    branch = context.commands.out(["git", "-C", str(project_dir), "symbolic-ref", "--short", "HEAD"])
    dirty = bool(context.commands.out(["git", "-C", str(project_dir), "status", "--porcelain"]))
    redis = docker.commands.out([
        "docker", "exec", "ttxvpn-redis", "sh", "-c",
        'if [ -n "$REDIS_PASSWORD" ]; then REDISCLI_AUTH="$REDIS_PASSWORD" valkey-cli '
        'config get maxmemory maxmemory-policy; else valkey-cli config get maxmemory maxmemory-policy; fi',
    ]).splitlines()
    redis_values = dict(zip(redis[0::2], redis[1::2]))
    return {
        "hostname": hostname,
        "project": config["compose_project"],
        "origin_url": origin_push,
        "origin_fetch_url": origin_fetch,
        "head_sha": head_sha,
        "branch": branch,
        "dirty": dirty,
        "containers": containers,
        "db_revision": docker.db_scalar("select version_num from alembic_version"),
        "env_keys": read_env_keys(project_dir / ".env"),
        "env_template_keys": read_env_keys(project_dir / ".env.example"),
        "public_env": read_public_env(project_dir / ".env"),
        "pending": pending_counts(docker.db_script(PREFLIGHT_SQL)),
        "redis": {
            "maxmemory": redis_values.get("maxmemory", ""),
            "policy": redis_values.get("maxmemory-policy", ""),
        },
        "pgbackrest": {
            "pitr_enabled": docker.env_var("ttxvpn-pgbackrest", "PITR_ENABLED"),
        },
        "aggregates": aggregate_map(docker.db_script(AGGREGATE_SQL)),
        "bot_state": docker.commands.out([
            "docker", "exec", "ttxvpn-bot", "sh", "-c",
            "find /app/state -maxdepth 1 -type f -print0 2>/dev/null | sort -z | "
            "xargs -0 -r sha256sum 2>/dev/null | awk '{print $1}' | sort | sha256sum",
        ]).split()[0] if containers.get("bot") else "",
    }


def verify_images(context: Context, manifest: dict) -> None:
    for service in APP_SERVICES:
        if service == "scheduler":
            continue
        target = manifest["images"][service]
        reference = f"{target['ref']}@{target['digest']}"
        context.docker.pull(reference)
        validate_pulled_image(service, context.docker.image_inspect(reference), manifest)


def pull_verified_images(context: Context, manifest: dict) -> None:
    """Authenticate to GHCR in a temporary 0700 config, pull and verify, then remove it."""
    if not context.token:
        verify_images(context, manifest)
        return
    state_dir = Path(context.config["state_dir"])
    state_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(state_dir, 0o700)
    with RegistryAuth(context.token, context.actor, state_dir) as _directory:
        previous_env = getattr(context.docker, "env", None)
        if hasattr(context.docker, "env"):
            context.docker.env = {"DOCKER_CONFIG": str(_directory)}
        try:
            verify_images(context, manifest)
        finally:
            if hasattr(context.docker, "env"):
                context.docker.env = previous_env


def health(context: Context, service: str) -> None:
    port = context.config["backend_port"] if service != "frontend" else context.config["frontend_port"]
    path = "/api/health/live" if service == "backend" else "/api/health/ready"
    deadline = context.clock() + context.config["health_timeout_seconds"]
    last = None
    while context.clock() < deadline:
        try:
            status, _body = context.http_get(f"http://127.0.0.1:{port}{path}")
            if status == 200:
                return
            last = f"status {status}"
        except OSError as exc:
            last = type(exc).__name__
        context.sleep(3)
    raise DeployError(f"{service} did not become healthy ({last})")


def check_noop_health(context: Context) -> None:
    """Both no-op paths require the same bounded liveness/readiness gates."""
    health(context, "backend")
    health(context, "frontend")


def wait_bot_heartbeat(context: Context) -> None:
    deadline = context.clock() + context.config["health_timeout_seconds"]
    while context.clock() < deadline:
        status, _body = context.http_get(
            f"http://127.0.0.1:{context.config['backend_port']}/api/health/ready"
        )
        if status == 200:
            return
        context.sleep(3)
    raise DeployError("backend readiness (bot heartbeat) did not recover")


def execute(context: Context, manifest: dict, plan: dict, artifact: dict,
            manifest_digest: str) -> dict:
    config = context.config
    state = context.state
    docker = context.docker
    identity = {
        "commit": manifest["source"]["commit"],
        "run_id": manifest["workflow"]["run_id"],
        "run_attempt": manifest["workflow"]["run_attempt"],
        "artifact_id": artifact["id"],
        "manifest_digest": manifest_digest,
    }
    state.begin(identity)
    override = Path(config["state_dir"]) / "current-images.yml"
    previous_ids = {name: item["from_image_id"] for name, item in plan["services"].items()}
    rollback_refs = {}
    backup_dir = Path(config["state_dir"]) / "backups" / manifest["source"]["commit"][:12]
    touched = False
    window_start = ""
    try:
        # Branch movement is rechecked immediately before any mutation.
        if context.origin_main() != manifest["source"]["commit"]:
            raise DeployError("main moved after the candidate was selected")

        state.step("prepare-rollback")
        superseded = (state.load()["last_successful"] or {}).get("previous_image_refs") or {}
        stamp = int(time.time())
        for name, item in plan["services"].items():
            tag = f"ttxvpn-{name}:rollback-{manifest['source']['commit'][:12]}-{stamp}"
            docker.commands.run(["docker", "tag", item["from_image_id"], tag])
            rollback_refs[name] = tag

        state.step("verify-images")
        pull_verified_images(context, manifest)

        override.write_text(render_image_override(
            {name: f"{item['to_ref']}@{item['to_digest']}" for name, item in plan["services"].items()}
        ), encoding="utf-8")
        os.chmod(override, 0o600)
        preflight_override = override if "backend" in plan["services"] else None
        writers = set(plan["services"]) & {"backend", "scheduler", "bot"}
        if writers:
            restore_image = docker.image_inspect("ttxvpn/ttxvpn-database:18")["Id"]
            state.step("preflight-before-window")
            docker.compose("run", "--rm", "--no-deps", "--pull", "never", "backend",
                           "python", "-m", "scripts.preflight_migration_124",
                           override=preflight_override)

            # Recheck remote main immediately before stopping services and
            # before any post-quiesce network authentication could be needed.
            if context.origin_main() != manifest["source"]["commit"]:
                raise DeployError("main moved immediately before the deployment window")
            state.step("quiesce")
            stop_order = [name for name in ("scheduler", "backend", "bot") if name in writers]
            touched = True
            docker.compose("stop", "-t", "30", *stop_order)
            if docker.db_scalar("select version_num from alembic_version") != manifest_schema.DB_SCHEMA_HEAD:
                raise DeployError("database revision changed during the window")
            if pending_counts(docker.db_script(PREFLIGHT_SQL)) != {
                "payments": 0, "autopay_due": 0, "provisioning": 0, "cleanup_jobs": 0,
            }:
                raise DeployError("a pending operation appeared after quiesce")

            state.step("preflight-after-quiesce")
            result = docker.commands.run(
                docker.compose_argv(
                    "run", "--rm", "--no-deps", "--pull", "never", "backend",
                    "python", "-m", "scripts.preflight_migration_124",
                    override=preflight_override,
                ),
                check=False,
            )
            if result.returncode != 0:
                raise DeployError(f"preflight 124 blocked the window (exit {result.returncode})")

            state.step("backup")
            metadata = backup_database(docker, context.commands, backup_dir)
            state.step("restore-proof")
            restore_proof(docker, context.commands, backup_dir, metadata, restore_image)
        else:
            if context.origin_main() != manifest["source"]["commit"]:
                raise DeployError("main moved immediately before the deployment window")

        state.step("rollout")
        window_start = utcnow()
        for service in ("backend", "bot", "scheduler", "frontend"):
            if service not in plan["services"]:
                continue
            touched = True
            docker.compose("up", "-d", "--no-deps", "--no-build", "--pull", "never",
                           service, override=override)
            if service == "backend":
                health(context, "backend")
            elif service == "bot":
                wait_bot_heartbeat(context)
            elif service == "frontend":
                health(context, "frontend")

        state.step("post-checks")
        observations = post_checks(context, manifest, plan, window_start)

        summary = {
            "commit": manifest["source"]["commit"],
            "run_id": manifest["workflow"]["run_id"],
            "run_attempt": manifest["workflow"]["run_attempt"],
            "artifact_id": artifact["id"],
            "manifest_digest": manifest_digest,
            "images": {name: item["to_digest"] for name, item in plan["services"].items()},
            "app_digests": app_image_digests(manifest),
            "previous_image_ids": previous_ids,
            "previous_image_refs": rollback_refs,
            "backup_dir": str(backup_dir),
            "window_start": window_start,
            "spool_after": observations["spool_after"],
        }
        state.succeed(summary)
        for old in superseded.values():
            try:
                docker.commands.run(["docker", "image", "rm", old], check=False)
            except OSError:
                pass
        context.event("deploy-succeeded", commit=summary["commit"])
        return summary
    except Exception as exc:  # noqa: BLE001 - the state machine must record every failure
        reason = f"{type(exc).__name__}: {exc}"
        rolled = False
        if touched:
            rolled = rollback_apps(context, rollback_refs, previous_ids)
        state.fail(reason, unsafe=touched and not rolled)
        context.event("deploy-failed", reason=reason, rolled_back=rolled or not touched)
        raise DeployError(reason) from exc


def rollback_apps(context: Context, rollback_refs: dict[str, str],
                  previous_ids: dict[str, str]) -> bool:
    """Restore recorded images only on schema 128 with no pending operations."""
    docker = context.docker
    try:
        if docker.db_scalar("select version_num from alembic_version") != manifest_schema.DB_SCHEMA_HEAD:
            return False
        if pending_counts(docker.db_script(PREFLIGHT_SQL)) != {
            "payments": 0, "autopay_due": 0, "provisioning": 0, "cleanup_jobs": 0,
        }:
            return False
        path = Path(context.config["state_dir"]) / "rollback-images.yml"
        path.write_text(render_rollback_override(rollback_refs), encoding="utf-8")
        os.chmod(path, 0o600)
        for service in ("frontend", "scheduler", "bot", "backend"):
            if service in rollback_refs:
                docker.compose("stop", "-t", "30", service)
        for service in ("backend", "bot", "scheduler", "frontend"):
            if service in rollback_refs:
                docker.compose("up", "-d", "--no-deps", "--no-build", "--pull", "never",
                               service, override=path)
        running = docker.containers()
        for service, image_id in previous_ids.items():
            if running[service]["image_id"] != image_id:
                return False
        health(context, "backend")
        if "bot" in rollback_refs:
            wait_bot_heartbeat(context)
        if "frontend" in rollback_refs:
            health(context, "frontend")
        return True
    except Exception:  # noqa: BLE001 - caller records the unsafe state
        return False


EMPTY_SPOOL_SHA256 = hashlib.sha256(b"").hexdigest()


def verify_public_bot_link(body: bytes, bot_username: str) -> None:
    text = body.decode("utf-8", errors="replace")
    if f"https://t.me/{bot_username}" not in text:
        raise DeployError("public DEV page does not link the confirmed bot username")


def post_checks(context: Context, manifest: dict, plan: dict, window_start: str) -> dict:
    config = context.config
    status, body = context.http_get(f"http://127.0.0.1:{config['backend_port']}/api/version")
    if status != 200 or b"1.0.0" not in body:
        raise DeployError("running backend version is not 1.0.0")
    health(context, "backend")
    wait_bot_heartbeat(context)
    health(context, "frontend")
    status, public_body = context.http_get(config["dev_origin"] + "/")
    if status != 200:
        raise DeployError("public DEV origin is not serving")
    verify_public_bot_link(public_body, manifest["build"]["public_config"]["bot_username"])
    if context.docker.db_scalar("select version_num from alembic_version") != manifest_schema.DB_SCHEMA_HEAD:
        raise DeployError("database revision changed")
    after = snapshot_runtime(context)
    for service in EXPECTED_CONTAINERS:
        container = after["containers"].get(service)
        if container is None or container["state"] != "running":
            raise DeployError(f"{service} is not running after deployment")
    for service in plan["services"]:
        if manifest["images"][service]["digest"] not in after["containers"][service]["repo_digests"]:
            raise DeployError(f"{service} does not run the planned digest")
        if after["containers"][service]["restart_count"]:
            raise DeployError(f"{service} restarted during the window")
    if after["containers"]["scheduler"]["restart_count"]:
        raise DeployError("scheduler restarted during the window")
    for service in set(APP_SERVICES) - set(plan["services"]):
        if after["containers"][service]["id"] != context.baseline_containers[service]["id"]:
            raise DeployError(f"{service} was recreated without being planned")
    if after["aggregates"] != context.baseline_aggregates:
        raise DeployError("protected aggregates changed during the window")
    if context.baseline_bot_state == EMPTY_SPOOL_SHA256:
        if after["bot_state"] != context.baseline_bot_state:
            raise DeployError("Stars spool changed while it was empty")
    # A non-empty spool is processed by the restarted bot; the before/after
    # hashes are returned and stored in the durable deploy state.
    for service in ("postgres", "redis", "pgbackrest"):
        if after["containers"][service]["id"] != context.baseline_containers[service]["id"]:
            raise DeployError(f"{service} container was recreated")
    if after["redis"] != {"maxmemory": "536870912", "policy": "volatile-lfu"}:
        raise DeployError("Valkey configuration changed")
    context.sleep(config["observe_seconds"])
    errors = context.docker.compose(
        "logs", "--since", window_start, "--no-color",
        "backend", "scheduler", "bot", "frontend",
    ).count(" ERROR ")
    if errors:
        raise DeployError("ERROR lines appeared in application logs after deployment")
    return {"spool_after": after["bot_state"]}


# ─── Entry point ──────────────────────────────────────────────────────────

class _SameHostRedirect(urllib.request.HTTPRedirectHandler):
    """Follow HTTPS redirects without forwarding Authorization off-host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is None:
            return None
        old = urllib.parse.urlsplit(req.full_url)
        target = urllib.parse.urlsplit(newurl)
        if target.scheme != "https":
            return None
        if (target.hostname != old.hostname) or (target.port != old.port):
            for header in ("Authorization", "Proxy-Authorization"):
                new.remove_header(header)
                new.headers.pop(header, None)
                new.unredirected_hdrs.pop(header, None)
        return new


_API_OPENER = urllib.request.build_opener(_SameHostRedirect())


def github_api(token: str, url: str) -> tuple[int, bytes]:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc != "api.github.com":
        raise DeployError("GitHub API URL is not the fixed api.github.com endpoint")
    request = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "ttxvpn-deploy",
    })
    try:
        with _API_OPENER.open(request, timeout=30) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, b""
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        raise DeployError(f"GitHub API unavailable ({type(exc).__name__})") from exc


def http_get(url: str) -> tuple[int, bytes]:
    request = urllib.request.Request(url, headers={"User-Agent": "ttxvpn-deploy/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, b""
    except (urllib.error.URLError, OSError, TimeoutError):
        return 0, b""


def read_token_stdin(stream=None) -> str:
    raw_stream = stream if stream is not None else sys.stdin.buffer
    data = raw_stream.read(4097)
    if len(data) > 4096:
        raise DeployError("GitHub token stdin is too large")
    try:
        token = data.decode("utf-8").strip()
    except UnicodeDecodeError as exc:
        raise DeployError("GitHub token stdin is not UTF-8") from exc
    if not TOKEN_RE.match(token):
        raise DeployError("GitHub token stdin is missing or malformed")
    return token


def _json_object(payload: bytes, what: str) -> dict:
    try:
        data = json.loads(payload)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise DeployError(f"{what} returned invalid JSON") from exc
    if not isinstance(data, dict):
        raise DeployError(f"{what} returned a non-object response")
    return data


def paginate_github(api: callable, path: str, key: str, *,
                    per_page: int = 100, max_pages: int = 50) -> list[dict]:
    """Fetch all pages strictly, rejecting incomplete or duplicated items."""
    items: list[dict] = []
    seen_ids: set[int] = set()
    total: int | None = None
    for page in range(1, max_pages + 1):
        separator = "&" if "?" in path else "?"
        status, payload = api(f"{path}{separator}per_page={per_page}&page={page}")
        if status != 200:
            raise DeployError(f"GitHub API unavailable ({status})")
        data = _json_object(payload, "GitHub paginated API")
        total_count = data.get("total_count")
        if not isinstance(total_count, int) or isinstance(total_count, bool) or total_count < 0:
            raise DeployError("GitHub API returned an invalid total_count")
        if total is None:
            total = total_count
        elif total_count != total:
            raise DeployError("GitHub pagination total_count changed between pages")
        page_items = data.get(key)
        if not isinstance(page_items, list):
            raise DeployError(f"GitHub API response has no {key} list")
        if len(page_items) > per_page:
            raise DeployError("GitHub API returned more items than requested")
        for item in page_items:
            if not isinstance(item, dict):
                raise DeployError("GitHub API list contains a non-object item")
            item_id = item.get("id")
            if item_id is not None:
                if not isinstance(item_id, int) or isinstance(item_id, bool) or item_id < 1:
                    raise DeployError("GitHub API list item has an invalid id")
                if item_id in seen_ids:
                    raise DeployError("GitHub API pagination returned a duplicate item")
                seen_ids.add(item_id)
            items.append(item)
        if len(items) > total:
            raise DeployError("GitHub API returned more items than total_count")
        if len(items) == total:
            return items
        if len(page_items) < per_page:
            raise DeployError("GitHub API pagination ended before total_count")
    raise DeployError("GitHub API pagination exceeded the page limit")


def validate_workflow_metadata(workflow: object, workflow_file: str) -> int:
    if not isinstance(workflow, dict):
        raise DeployError("workflow metadata response is not an object")
    workflow_id = _positive_int(workflow.get("id"), "workflow id")
    if workflow.get("path") != workflow_file:
        raise DeployError("workflow metadata path differs from the trusted workflow")
    if workflow.get("name") != EXPECTED_WORKFLOW_NAME:
        raise DeployError("workflow metadata name differs from the trusted workflow")
    if workflow.get("state") not in (None, "active"):
        raise DeployError("trusted workflow is not active")
    return workflow_id


def build_context(config: dict, token: str | None = None, *,
                  actor: str = "") -> Context:
    if token is not None and not TOKEN_RE.match(token):
        raise DeployError("GitHub token is missing or malformed")
    commands = Commands(config["project_dir"])
    docker = Docker(commands, config)
    owner_repo = config["repository_name"]
    workflow_name = Path(config["workflow_file"]).name

    def api(path: str) -> tuple[int, bytes]:
        if not token:
            raise DeployError("GitHub token is required for this operation")
        if not path.startswith("/"):
            raise DeployError("GitHub API path must be absolute")
        return github_api(token, GITHUB_API_ORIGIN + path)

    def workflow() -> dict:
        status, payload = api(
            f"/repos/{owner_repo}/actions/workflows/{workflow_name}"
        )
        if status != 200:
            raise DeployError(f"GitHub workflow API unavailable ({status})")
        return _json_object(payload, "GitHub workflow API")

    def runs() -> list[dict]:
        # The REST API accepts the workflow file name, not its full path.
        return paginate_github(
            api,
            f"/repos/{owner_repo}/actions/workflows/{workflow_name}/runs"
            "?branch=main&event=push",
            "workflow_runs",
        )

    def artifacts(run_id: int) -> list[dict]:
        _positive_int(run_id, "run id")
        return paginate_github(
            api,
            f"/repos/{owner_repo}/actions/runs/{run_id}/artifacts",
            "artifacts",
        )

    def download(artifact_id: int) -> bytes:
        _positive_int(artifact_id, "artifact id")
        status, payload = api(
            f"/repos/{owner_repo}/actions/artifacts/{artifact_id}/zip"
        )
        if status != 200:
            raise DeployError(f"GitHub artifact download failed ({status})")
        if len(payload) > MAX_ARTIFACT_ZIP_BYTES:
            raise DeployError("downloaded artifact archive is too large")
        return payload

    def origin_main() -> str:
        status, payload = api(f"/repos/{owner_repo}/git/ref/heads/main")
        if status != 200:
            raise DeployError(f"GitHub main ref API unavailable ({status})")
        data = _json_object(payload, "GitHub main ref API")
        if data.get("ref") not in (None, "refs/heads/main"):
            raise DeployError("GitHub main ref response names another ref")
        obj = data.get("object")
        if not isinstance(obj, dict):
            raise DeployError("GitHub main ref response has no object")
        if obj.get("type") not in (None, "commit"):
            raise DeployError("GitHub main ref is not a commit")
        sha = obj.get("sha")
        if not isinstance(sha, str) or not HEX64.match(sha):
            raise DeployError("origin/main is not a full 64-hex SHA-256 commit")
        return sha

    return Context(
        config=config, state=StateStore(config["state_dir"]), docker=docker,
        commands=commands, github_runs=runs, github_artifacts=artifacts,
        github_download=download, origin_main=origin_main, http_get=http_get,
        github_workflow=workflow,
        token=token or "", actor=actor,
    )


def run_cycle(context: Context, mode: str) -> dict:
    state = context.state
    config = context.config
    saved = state.load()
    if saved.get("hold"):
        raise UnsafeState("deployment is on hold after a manual rollback; owner release required")
    if (saved["last_failed"] or {}).get("unsafe"):
        raise UnsafeState(
            "previous failure is marked unsafe; automatic retries are disabled until "
            "the owner inspects the state and resolves it (rollback/forward-fix)"
        )
    if saved["in_progress"] and mode == "once":
        raise UnsafeState("previous window is unfinished; owner resume required")
    origin_main = context.origin_main()
    if not isinstance(origin_main, str) or not HEX64.match(origin_main):
        raise DeployError("remote main is not a full 64-hex SHA-256 commit")

    workflow = None
    workflow_id = None
    if context.github_workflow is not None:
        workflow = context.github_workflow()
        workflow_id = validate_workflow_metadata(workflow, config["workflow_file"])

    runs = context.github_runs()
    run = select_run(
        runs, origin_main, config["repository_id"], config["workflow_file"],
        workflow_id=workflow_id,
    )
    artifacts = context.github_artifacts(run["id"])
    artifact = select_artifact(artifacts, run, origin_main)
    identity = {
        "commit": origin_main, "run_id": run["id"], "run_attempt": run["run_attempt"],
        "artifact_id": artifact["id"],
    }
    saved = state.load()
    failed = saved["last_failed"] or {}
    if (failed.get("identity", {}).get("artifact_id") == artifact["id"]
            and int(failed.get("attempts") or 0) >= 2):
        raise UnsafeState(
            "this candidate already failed twice; automatic retries stop until the owner decides"
        )
    successful = saved["last_successful"] or {}
    if (successful.get("artifact_id") == artifact["id"]
            and successful.get("commit") == origin_main):
        if mode == "once":
            check_noop_health(context)
            state.polled({**identity, "result": "no-op"})
        return {"action": "noop", **identity}
    payload = context.github_download(artifact["id"])
    manifest_digest = "sha256:" + hashlib.sha256(payload).hexdigest()
    if artifact["digest"] != manifest_digest:
        raise DeployError("downloaded artifact digest differs from the API digest")
    manifest = safe_extract_candidate(payload)
    try:
        manifest_schema.validate_manifest(
            manifest, commit=origin_main, run_id=run["id"], run_attempt=run["run_attempt"],
            workflow_file=config["workflow_file"], site_url=config["dev_origin"],
            max_age_days=config["max_manifest_age_days"],
        )
        manifest_schema.validate_dev_public_config(manifest)
    except manifest_schema.InvalidManifest as exc:
        raise DeployError(f"candidate manifest is invalid: {exc}") from exc
    migrations = read_migrations(config["project_dir"])
    if migrations_checksum(migrations) != manifest["source"]["migrations_sha256"]:
        raise DeployError("migration files differ from the candidate manifest")
    if single_head(migrations) != manifest_schema.DB_SCHEMA_HEAD:
        raise DeployError("migration chain does not have the single head 128")

    previous_success = state.load()["last_successful"] or {}
    if previous_success.get("commit") == origin_main:
        previous_images = (
            previous_success.get("app_digests") or previous_success.get("images") or {}
        )
        if previous_images != app_image_digests(manifest):
            raise DeployError(
                "a different or incomplete digest set already succeeded for this commit; "
                "owner decision required instead of a silent overwrite"
            )

    snapshot = snapshot_runtime(context)
    validate_runtime(snapshot, config, expected_commit=origin_main)
    public_env = snapshot.get("public_env") or {}
    public_config = manifest["build"]["public_config"]
    if public_env.get("bot_username") != public_config["bot_username"]:
        raise DeployError(
            "DEV .env NEXT_PUBLIC_BOT_USERNAME differs from the candidate manifest"
        )
    if public_env.get("site_url") != public_config["site_url"]:
        raise DeployError("DEV .env NEXT_PUBLIC_SITE_URL differs from the candidate manifest")
    plan = plan_deployment(manifest, snapshot)
    if mode == "plan":
        return {
            "action": plan["action"], "plan": plan, **identity,
            "manifest_digest": manifest_digest,
        }
    if plan["action"] == "noop":
        # A no-op is only safe when the already running stack is responsive.
        check_noop_health(context)
        state.polled({**identity, "result": "no-op"})
        return {"action": "noop", **identity}

    context.baseline_aggregates = snapshot["aggregates"]
    context.baseline_bot_state = snapshot["bot_state"]
    context.baseline_containers = snapshot["containers"]
    return execute(context, manifest, plan, artifact, manifest_digest)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Controlled DEV deployment")
    parser.add_argument("--config", required=True)
    group = parser.add_mutually_exclusive_group(required=True)
    for name in ("status", "plan", "once", "rollback", "resolve-unsafe"):
        group.add_argument(f"--{name}", action="store_true")
    parser.add_argument("--reason", help="required with --resolve-unsafe")
    parser.add_argument("--token-stdin", action="store_true",
                        help="read the short-lived GitHub token from stdin")
    parser.add_argument("--actor")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
        if args.status:
            print(json.dumps(StateStore(config["state_dir"]).load(), indent=1, sort_keys=True))
            return EXIT_OK
        actor = args.actor or config["repository_name"].split("/", 1)[0]
        if not GITHUB_ACTOR.match(actor):
            raise DeployError("--actor is malformed")
        token = None
        if args.plan or args.once:
            if not args.token_stdin:
                raise DeployError("--plan/--once require --token-stdin")
            token = read_token_stdin()
            context = build_context(config, token, actor=actor)
        else:
            context = build_context(config, None)
        with HostLock(Path(config["state_dir"]) / "deploy.lock"):
            if args.resolve_unsafe:
                if not args.reason:
                    raise DeployError("--resolve-unsafe requires --reason")
                context.state.resolve_unsafe(args.reason)
                print("unsafe/hold state resolved by the operator")
                return EXIT_OK
            if args.rollback:
                state = context.state.load()
                successful = state["last_successful"] or {}
                if not successful.get("previous_image_ids"):
                    raise DeployError("no recorded rollback target")
                refs = dict(successful.get("previous_image_refs", {}))
                if not refs:
                    raise DeployError("no recorded rollback references")
                if not rollback_apps(
                    context, refs, successful.get("previous_image_ids", {})
                ):
                    context.state.rollback_failed(
                        "manual rollback did not reach a verified healthy schema-128 state"
                    )
                    raise UnsafeState("rollback did not reach a verified healthy state")
                context.state.manual_rollback("operator --rollback")
                print("rollback OK; deployment is on hold until --resolve-unsafe")
                return EXIT_OK
            result = run_cycle(context, "plan" if args.plan else "once")
            print(json.dumps(result, indent=1, sort_keys=True))
            return EXIT_OK
    except UnsafeState as exc:
        print(f"unsafe: {exc}", file=sys.stderr)
        return EXIT_UNSAFE
    except DeployError as exc:
        print(f"refused/failed: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    except Exception as exc:  # noqa: BLE001
        print(f"internal error: {type(exc).__name__}", file=sys.stderr)
        return EXIT_REFUSED


if __name__ == "__main__":
    raise SystemExit(main())
