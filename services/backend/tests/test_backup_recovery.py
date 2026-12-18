import json
import subprocess
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import asyncpg
import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.config import settings
from app.services import backup_recovery
from app.services.secret_encryption import SecretCategory
from app.services.secret_store import get_secret, set_secret


def _runtime_fixture(tmp_path):
    backend_root = tmp_path / "backend-runtime"
    deployment_root = tmp_path / "deployment"
    backend_root.mkdir()
    deployment_root.mkdir()
    for name in ("app", "alembic", "scripts"):
        (backend_root / name).mkdir()
        (backend_root / name / "sample.py").write_text("# synthetic\n")
    for name in ("Dockerfile", "requirements.txt", "alembic.ini"):
        (backend_root / name).write_text("synthetic\n")
    for name in ("docker-compose.yml", "README.md"):
        (deployment_root / name).write_text("synthetic\n")
    (deployment_root / "postgres").mkdir()
    (deployment_root / "postgres" / "Dockerfile").write_text("synthetic\n")
    (deployment_root / "docs").mkdir()
    (deployment_root / "docs" / "backup-and-pitr.md").write_text("synthetic\n")
    return backend_root, deployment_root


def test_recovery_backup_contains_dumps_logs_and_runtime_without_env(tmp_path, monkeypatch):
    log = tmp_path / "info.log"
    now = datetime.now(timezone.utc)
    previous = (now - timedelta(days=1)).strftime("%H:%M:%S %d.%m.%Y")
    current = now.strftime("%H:%M:%S %d.%m.%Y")
    log.write_text(f"{previous} | old log\n{current} | today log\n  continuation\n")
    destination = tmp_path / "recovery.7z"
    backend_root, deployment_root = _runtime_fixture(tmp_path)

    def fake_dump(args, env):
        assert env["PGUSER"] == "db-user"
        assert env["PGPASSWORD"] == "p@ss:word"
        assert env["PGDATABASE"] == "appdb"
        assert "p@ss:word" not in " ".join(args)
        from pathlib import Path
        Path(args[args.index("--file") + 1]).write_text("synthetic-dump")

    monkeypatch.setattr(backup_recovery, "_run_dump", fake_dump)
    backup_recovery.create_recovery_backup(
        database_url="postgresql+asyncpg://db-user:p%40ss%3Aword@postgres:5432/appdb",
        log_files=[log], destination=destination,
        password="synthetic-password", compression_level=6, app_version="1.2.3",
        backend_root=backend_root, deployment_root=deployment_root, staging_dir=tmp_path,
    )
    restored = tmp_path / "restored"
    result = subprocess.run(["7z", "x", "-y", f"-o{restored}", "-psynthetic-password", str(destination)],
                            capture_output=True, check=False)
    assert result.returncode == 0
    assert not (restored / ".env").exists()
    assert (restored / "database.dump").read_text() == "synthetic-dump"
    assert (restored / "globals.sql").read_text() == "synthetic-dump"
    assert (restored / "logs" / "info.log").read_text() == f"{current} | today log\n  continuation\n"
    assert json.loads((restored / "manifest.json").read_text())["backend_version"] == "1.2.3"
    assert (restored / "runtime" / "backend" / "app" / "sample.py").exists()
    assert (restored / "runtime" / "docker-compose.yml").exists()


def test_recovery_dump_failure_leaves_no_archive_or_plaintext_staging(tmp_path, monkeypatch):
    destination = tmp_path / "recovery.7z"
    backend_root, deployment_root = _runtime_fixture(tmp_path)

    def fail(*args):
        raise backup_recovery.RecoveryBackupError("postgres_dump_failed")

    monkeypatch.setattr(backup_recovery, "_run_dump", fail)
    with pytest.raises(backup_recovery.RecoveryBackupError):
        backup_recovery.create_recovery_backup(
            database_url="postgresql+asyncpg://user:password@postgres/appdb",
            log_files=[], destination=destination,
            password="synthetic-password", compression_level=6, app_version="1.2.3",
            backend_root=backend_root, deployment_root=deployment_root, staging_dir=tmp_path,
        )
    assert not destination.exists()
    assert not list(tmp_path.glob(".recovery-*"))


async def test_real_postgres_dump_restores_encrypted_application_secret(tmp_path, db):
    # conftest.py creates ttxvpn_test on the disposable server; the second
    # database gets a unique name and is dropped in the finally block.
    await set_secret(db, "backup_restore_test", SecretCategory.STORAGE, "synthetic-value")
    await db.commit()
    base = make_url(settings.database_url)
    test_url = base.set(database="ttxvpn_test").render_as_string(hide_password=False)
    admin_url = base.set(drivername="postgresql", database="postgres").render_as_string(hide_password=False)
    restore_name = "backup_restore_" + uuid4().hex
    admin = await asyncpg.connect(admin_url)
    archive = tmp_path / "recovery.7z"
    restored = tmp_path / "restored"
    backend_root, deployment_root = _runtime_fixture(tmp_path)
    try:
        backup_recovery.create_recovery_backup(
            database_url=test_url, log_files=[], destination=archive,
            password="synthetic-password", compression_level=1, app_version="test",
            backend_root=backend_root, deployment_root=deployment_root, staging_dir=tmp_path,
        )
        extract = subprocess.run(["7z", "x", "-y", f"-o{restored}", "-psynthetic-password", str(archive)],
                                 capture_output=True, check=False)
        assert extract.returncode == 0
        assert (restored / "globals.sql").stat().st_size > 0
        await admin.execute(f'CREATE DATABASE "{restore_name}"')
        restore_env = backup_recovery._postgres_environment(
            base.set(database=restore_name).render_as_string(hide_password=False)
        )
        restore = subprocess.run(["pg_restore", "--no-owner", "--no-acl", "--dbname", restore_name,
                                  str(restored / "database.dump")], env=restore_env,
                                 capture_output=True, check=False)
        assert restore.returncode == 0, restore.stderr.decode(errors="replace")[-2000:]
        restored_url = base.set(database=restore_name).render_as_string(hide_password=False)
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
        engine = create_async_engine(restored_url)
        try:
            async with async_sessionmaker(engine)() as session:
                assert await get_secret(session, "backup_restore_test", SecretCategory.STORAGE) == "synthetic-value"
                assert (await session.execute(text("SELECT count(*) FROM application_secrets"))).scalar() >= 1
        finally:
            await engine.dispose()
    finally:
        await admin.execute(f'DROP DATABASE IF EXISTS "{restore_name}" WITH (FORCE)')
        await admin.close()
