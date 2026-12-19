"""Opt-in clean-server rehearsal; both PostgreSQL servers must be disposable."""

import asyncio
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import asyncpg
import httpx
import pytest
from sqlalchemy import select
from dotenv import dotenv_values
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import settings
from app.services.backup_recovery import _postgres_environment, create_recovery_backup
from app.services.secret_encryption import SecretCategory
from app.services.secret_store import get_secret, set_secret
from app.models import BackupJob, BackupSettings
from app.services.backup_jobs import enqueue_manual
from app.tasks import backup_worker, log_rotation

RESTORE_ADMIN = os.environ.get("BACKUP_TEST_RESTORE_URL")
pytestmark = pytest.mark.skipif(not RESTORE_ADMIN, reason="requires two disposable PostgreSQL servers")


@pytest.fixture(autouse=True)
def _require_disposable_restore_server():
    parsed = urlsplit(RESTORE_ADMIN or "")
    assert (parsed.hostname, parsed.username, parsed.password, parsed.path) == (
        "backup-restore-db", "restore_admin", "restore-only", "/postgres"
    ), "clean-restore rehearsal requires its dedicated disposable server"
    source = urlsplit(settings.database_url.replace("postgresql+asyncpg://", "postgresql://", 1))
    assert (source.hostname, source.username, source.password, source.path) == (
        "postgres", "perf", "disposable-performance-only", "/ttxvpn_performance_dev"
    ), "clean-restore rehearsal requires the disposable source server"


async def test_worker_creates_local_archives_on_named_volumes(tmp_path, db, monkeypatch):
    db.add(BackupSettings(id=1))
    await set_secret(db, "database_backup_password", SecretCategory.STORAGE, "synthetic-password")
    job = await enqueue_manual(db)
    job_id = job.id
    await db.commit()
    monkeypatch.setattr(backup_worker, "AsyncSessionFactory", async_sessionmaker(db.bind, expire_on_commit=False))
    monkeypatch.setattr(settings, "database_url", db.bind.url.render_as_string(hide_password=False))
    monkeypatch.setattr(log_rotation, "ROTATION_GRACE_SECONDS", 0)
    stamp = datetime.now(timezone.utc).strftime("%H:%M:%S %d.%m.%Y")
    Path("/app/logs/info.log").write_text(f"{stamp} | synthetic current day\n")
    for _ in range(3):
        await backup_worker.run_backup_worker()
    db.expire_all()
    job = await db.get(BackupJob, job_id)
    assert job.status == "completed" and job.delivery_results["local"] is True
    backup_path = Path("/app/backups") / job.filename
    assert backup_path.is_file()
    restored = tmp_path / "worker-restore"
    unpack = subprocess.run(["7z", "x", "-y", f"-o{restored}", "-psynthetic-password", str(backup_path)],
                            capture_output=True)
    assert unpack.returncode == 0
    assert not list(restored.rglob(".env"))
    assert "synthetic current day" in (restored / "logs" / "info.log").read_text()
    scheduled_logs = (await db.execute(select(BackupJob).where(BackupJob.kind == "logs"))).scalars().all()
    assert scheduled_logs and scheduled_logs[0].status == "completed"


async def test_archive_restores_backend_with_external_env(tmp_path):
    # The source and destination URLs are supplied only by the isolated test stand.
    source_url = settings.database_url
    migration_env = {**os.environ, "DATABASE_URL": source_url}
    migration = subprocess.run(["alembic", "upgrade", "head"], env=migration_env, capture_output=True)
    assert migration.returncode == 0, migration.stderr.decode(errors="replace")[-2000:]
    engine = create_async_engine(source_url)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            await set_secret(session, "restore_acceptance", SecretCategory.STORAGE, "synthetic-restored-secret")
            await session.commit()
    finally:
        await engine.dispose()

    archive = tmp_path / "recovery.7z"
    create_recovery_backup(database_url=source_url, log_files=[], destination=archive,
                           password="synthetic-password", compression_level=1, app_version="test",
                           backend_root=Path("/app"), deployment_root=Path("/run/backup-deployment"),
                           staging_dir=tmp_path)
    extracted = tmp_path / "extract"
    unpack = subprocess.run(["7z", "x", "-y", f"-o{extracted}", "-psynthetic-password", str(archive)],
                            capture_output=True)
    assert unpack.returncode == 0
    assert not list(extracted.rglob(".env"))

    restore_admin = await asyncpg.connect(RESTORE_ADMIN)
    database_name = "restore_" + uuid4().hex
    restore_env = _postgres_environment(RESTORE_ADMIN)
    try:
        globals_restore = subprocess.run(["psql", "-X", "-v", "ON_ERROR_STOP=1", "-f", str(extracted / "globals.sql")],
                                         env=restore_env, capture_output=True)
        assert globals_restore.returncode == 0, globals_restore.stderr.decode(errors="replace")[-2000:]
        await restore_admin.execute(f'CREATE DATABASE "{database_name}" OWNER perf')
        restored_db_url = RESTORE_ADMIN.replace("postgresql://restore_admin:restore-only@", "postgresql+asyncpg://perf:disposable-performance-only@")
        restored_db_url = restored_db_url.rsplit("/", 1)[0] + "/" + database_name
        restore = subprocess.run(["pg_restore", "--dbname", database_name, str(extracted / "database.dump")],
                                 env=restore_env, capture_output=True)
        assert restore.returncode == 0, restore.stderr.decode(errors="replace")[-2000:]

        # This synthetic environment is supplied independently, not extracted
        # from the archive, just as an operator supplies the original .env.
        env_keys = ["ALLOWED_ORIGINS", "OAUTH_REDIRECT_BASE_URL", "BOT_TOKEN", "OWNER_ID", "INTERNAL_API_KEY",
                    "JWT_SECRET", "APP_ENCRYPTION_KEY_AUTH", "APP_ENCRYPTION_KEY_TELEGRAM",
                    "APP_ENCRYPTION_KEY_PAYMENTS", "APP_ENCRYPTION_KEY_STORAGE", "APP_ENCRYPTION_KEY_INTEGRATIONS",
                    "APP_ENCRYPTION_KEY_SESSION"]
        external_env = tmp_path / "operator.env"
        external_env.write_text("".join(f"{key}={os.environ[key]}\n" for key in env_keys) +
                                f"DATABASE_URL={restored_db_url}\nREDIS_ENABLED=false\nPITR_ENABLED=false\n")
        runtime = extracted / "runtime" / "backend"
        process_env = {**os.environ, **dotenv_values(external_env), "LOG_DIR": str(tmp_path / "runtime-logs")}
        log_file = tmp_path / "backend.log"
        with log_file.open("wb") as output:
            process = subprocess.Popen(["sh", "scripts/start.sh"], cwd=runtime, env=process_env,
                                       stdout=output, stderr=subprocess.STDOUT)
            try:
                async with httpx.AsyncClient(timeout=2) as client:
                    for _ in range(60):
                        if process.poll() is not None:
                            break
                        try:
                            response = await client.get("http://127.0.0.1:8080/api/health/live")
                            if response.status_code == 200:
                                break
                        except httpx.HTTPError:
                            pass
                        await asyncio.sleep(0.5)
                    else:
                        pytest.fail("restored backend did not become live")
                    assert process.poll() is None, log_file.read_text()[-4000:]
                restore_engine = create_async_engine(restored_db_url)
                try:
                    async with async_sessionmaker(restore_engine)() as session:
                        assert await get_secret(session, "restore_acceptance", SecretCategory.STORAGE) == "synthetic-restored-secret"
                finally:
                    await restore_engine.dispose()
            finally:
                process.terminate()
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
    finally:
        await restore_admin.execute(f'DROP DATABASE IF EXISTS "{database_name}" WITH (FORCE)')
        await restore_admin.close()
