"""Build the private payload for a recoverable backend backup."""

import json
import os
import platform
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from importlib.metadata import distributions
from pathlib import Path

from sqlalchemy.engine import make_url

from app.services.backup_archive import create_encrypted_archive


class RecoveryBackupError(Exception):
    """The payload could not be completed and no backup was published."""


def _postgres_environment(database_url: str) -> dict[str, str]:
    url = make_url(database_url)
    if url.drivername not in {"postgresql", "postgresql+asyncpg"} or not url.host or not url.database:
        raise RecoveryBackupError("invalid_database_url")
    env = {key: value for key, value in os.environ.items() if not key.startswith("PG")}
    env.update({"PGHOST": url.host, "PGPORT": str(url.port or 5432), "PGDATABASE": url.database})
    if url.username:
        env["PGUSER"] = url.username
    if url.password is not None:
        env["PGPASSWORD"] = url.password
    return env


def _run_dump(args: list[str], env: dict[str, str]) -> None:
    try:
        result = subprocess.run(args, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                timeout=1800, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RecoveryBackupError("postgres_dump_failed") from exc
    if result.returncode:
        raise RecoveryBackupError("postgres_dump_failed")


def _copy_log_snapshot(source: Path, destination: Path) -> None:
    # Do not follow links and do not chase a file that grows during the copy.
    flags = os.O_RDONLY | os.O_NOFOLLOW
    fd = os.open(source, flags)
    with os.fdopen(fd, "rb") as reader, destination.open("wb") as writer:
        remaining = os.fstat(reader.fileno()).st_size
        while remaining:
            chunk = reader.read(min(1024 * 1024, remaining))
            if not chunk:
                break
            writer.write(chunk)
            remaining -= len(chunk)


def _copy_today_log(source: Path, destination: Path, now: datetime) -> None:
    try:
        fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return
    with os.fdopen(fd, "rb") as reader, destination.open("wb") as writer:
        remaining = os.fstat(reader.fileno()).st_size
        include = False
        while remaining:
            line = reader.readline(remaining)
            if not line:
                break
            remaining -= len(line)
            try:
                timestamp = datetime.strptime(line[:19].decode("ascii"), "%H:%M:%S %d.%m.%Y")
            except (ValueError, UnicodeDecodeError):
                pass  # Continuation lines belong to the preceding log record.
            else:
                include = timestamp.date() == now.date()
            if include:
                writer.write(line)


def _copy_tree(source: Path, destination: Path) -> None:
    for root, dirs, files in os.walk(source, followlinks=False):
        if any((Path(root) / name).is_symlink() for name in dirs + files):
            raise RecoveryBackupError("runtime_symlink_not_allowed")
    shutil.copytree(source, destination, symlinks=False,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".env", ".env.*"))


def _copy_runtime(backend_root: Path, deployment_root: Path, output: Path) -> None:
    """Include the running backend image's source and its deployment inputs."""
    backend_output = output / "backend"
    backend_output.mkdir(parents=True, mode=0o700)
    for name in ("app", "alembic", "scripts"):
        source = backend_root / name
        if source.is_symlink() or not source.is_dir():
            raise RecoveryBackupError("runtime_source_missing")
        _copy_tree(source, backend_output / name)
    for name in ("Dockerfile", "requirements.txt", "alembic.ini"):
        source = backend_root / name
        if source.is_symlink() or not source.is_file():
            raise RecoveryBackupError("runtime_source_missing")
        shutil.copyfile(source, backend_output / name)
    for name in ("docker-compose.yml", "README.md"):
        source = deployment_root / name
        if source.is_symlink() or not source.is_file():
            raise RecoveryBackupError("deployment_source_missing")
        shutil.copyfile(source, output / name)
    postgres = deployment_root / "postgres"
    if postgres.is_symlink() or not postgres.is_dir():
        raise RecoveryBackupError("deployment_source_missing")
    _copy_tree(postgres, output / "postgres")
    docs = deployment_root / "docs"
    if docs.is_symlink() or not docs.is_dir():
        raise RecoveryBackupError("deployment_source_missing")
    _copy_tree(docs, output / "docs")


def create_recovery_backup(
    *, database_url: str, log_files: list[Path], destination: Path,
    password: str, compression_level: int, app_version: str, backend_root: Path, deployment_root: Path,
    staging_dir: Path,
) -> None:
    """Dump PostgreSQL and capture configuration and logs before encrypting.

    The caller passes log files belonging to the active UTC day. The .env file
    is deliberately excluded. No output is published on failure.
    """
    if not password:
        raise RecoveryBackupError("backup_password_required")
    pg_env = _postgres_environment(database_url)
    try:
        # Plaintext dumps must never be staged on the persistent backup volume.
        # The scheduler's temporary directory must be mounted as tmpfs.
        with tempfile.TemporaryDirectory(prefix=".recovery-", dir=staging_dir) as temp:
            staging = Path(temp)
            _run_dump(["pg_dump", "--format=custom", "--file", str(staging / "database.dump")], pg_env)
            _run_dump(["pg_dumpall", "--globals-only", "--file", str(staging / "globals.sql")], pg_env)
            _copy_runtime(backend_root, deployment_root, staging / "runtime")
            logs = staging / "logs"
            logs.mkdir(mode=0o700)
            now = datetime.now(timezone.utc)
            for log in log_files:
                _copy_today_log(log, logs / log.name, now)
            (staging / "manifest.json").write_text(json.dumps({
                "format": 1,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "backend_version": app_version,
                "postgres_database": make_url(database_url).database,
                "python_version": platform.python_version(),
                "packages": sorted(f"{dist.metadata['Name']}=={dist.version}" for dist in distributions()
                                   if dist.metadata.get("Name")),
            }, ensure_ascii=False, indent=2), encoding="utf-8")
            (staging / "RESTORE.txt").write_text(
                "Restore with the matching backend version and PostgreSQL major version.\n"
                "Keep the archive password and the original .env outside the server. Restore .env separately, "
                "initialise an empty PostgreSQL cluster using a temporary superuser name different from "
                "the original, restore globals.sql as that user, create the application database, then "
                "restore database.dump with pg_restore. See docs/backup-and-pitr.md.\n",
                encoding="utf-8",
            )
            create_encrypted_archive(staging, destination, password, compression_level)
    except RecoveryBackupError:
        raise
    except (OSError, ValueError) as exc:
        raise RecoveryBackupError("recovery_payload_failed") from exc
