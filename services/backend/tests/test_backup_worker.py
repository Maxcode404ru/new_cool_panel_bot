import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models import BackupJob, BackupSettings
from app.tasks import backup_worker


@pytest.fixture
def directories(tmp_path, monkeypatch):
    recovery = tmp_path / "backups"
    logs = tmp_path / "logs"
    staging = tmp_path / "staging"
    staging.mkdir()
    logs.mkdir()
    monkeypatch.setattr(backup_worker, "RECOVERY_DIR", recovery)
    monkeypatch.setattr(backup_worker, "LOG_DIR", logs)
    monkeypatch.setattr(backup_worker, "LOG_ARCHIVE_DIR", logs / "archive")
    monkeypatch.setattr(backup_worker, "STAGING_DIR", staging)
    return recovery, logs


async def test_manual_backup_requires_password(directories, monkeypatch):
    async def configuration():
        return backup_worker.Configuration(3, 6, False, False, "123", None, ())
    monkeypatch.setattr(backup_worker, "_configuration", configuration)
    with pytest.raises(ValueError, match="backup_password_required"):
        await backup_worker._execute("a" * 32, "recovery")
    assert not directories[0].exists()


async def test_notification_contains_actual_s3_results(directories, monkeypatch):
    target = backup_worker.StorageTarget("https://s3.invalid", "bucket", "test", "us-east-1", "a", "s", "a" * 32)
    async def configuration():
        return backup_worker.Configuration(3, 6, True, False, "123", "password", (
            backup_worker.Destination(1, "good", 30, target),
            backup_worker.Destination(2, "bad", 30, target),
        ))
    def create(**kwargs):
        kwargs["destination"].write_bytes(b"synthetic")
    async def upload(destination, path):
        return destination.id == 1
    messages = []
    targets = []
    async def notify(target, message):
        targets.append(target)
        messages.append(message)
        return True
    monkeypatch.setattr(backup_worker, "_configuration", configuration)
    monkeypatch.setattr(backup_worker, "create_recovery_backup", create)
    monkeypatch.setattr(backup_worker, "_upload", upload)
    monkeypatch.setattr(backup_worker, "send_to_chat", notify)
    filename, results = await backup_worker._execute("b" * 32, "recovery")
    assert (directories[0] / filename).read_bytes() == b"synthetic"
    assert results["s3"] == {"1": True, "2": False}
    assert results["telegram"] == {"chat": True}
    assert targets == ["123"]
    assert "good: OK" in messages[0] and "bad: ошибка" in messages[0]


async def test_notification_defaults_to_owner_if_no_chat(directories, monkeypatch):
    async def configuration():
        return backup_worker.Configuration(3, 6, True, False, "", "password", ())
    def create(**kwargs):
        kwargs["destination"].write_bytes(b"synthetic")
    targets = []
    async def notify(target, message):
        targets.append(target)
        return True
    monkeypatch.setattr(backup_worker.settings, "owner_id", "987654321")
    monkeypatch.setattr(backup_worker, "_configuration", configuration)
    monkeypatch.setattr(backup_worker, "create_recovery_backup", create)
    monkeypatch.setattr(backup_worker, "send_to_chat", notify)
    _, results = await backup_worker._execute("d" * 32, "recovery")
    assert targets == ["987654321"] and results["telegram"] == {"owner": True}


async def test_unencrypted_logs_stay_local_but_telegram_gets_notification(directories, monkeypatch):
    target = backup_worker.StorageTarget("https://s3.invalid", "bucket", "test", "us-east-1", "a", "s", "a" * 32)
    async def configuration():
        return backup_worker.Configuration(3, 6, True, True, "123:4", None, (
            backup_worker.Destination(1, "target", 30, target),
        ))
    def create(config, path, password, level, staging):
        assert password is None
        path.write_bytes(b"synthetic")
    async def forbidden(*args):
        raise AssertionError("unencrypted file must not be sent externally")
    messages = []
    async def notify(target, message):
        messages.append((target, message))
        return True
    monkeypatch.setattr(backup_worker, "_configuration", configuration)
    monkeypatch.setattr(backup_worker, "create_log_backup", create)
    monkeypatch.setattr(backup_worker, "_upload", forbidden)
    monkeypatch.setattr(backup_worker, "send_file_to_chat", forbidden)
    monkeypatch.setattr(backup_worker, "send_to_chat", notify)
    filename, results = await backup_worker._execute("e" * 32, "logs")
    assert (directories[1] / "archive" / filename).exists()
    assert results["s3"] == {"1": False}
    assert results["external_blocked"] == "backup_password_required"
    assert results["telegram"] == {"chat": True}
    assert messages[0][0] == "123:4" and "Файл не отправлен" in messages[0][1]


async def test_worker_marks_interrupted_job_and_processes_queue(db, monkeypatch):
    db.add(BackupSettings(id=1))
    db.add(BackupJob(id="c" * 32, kind="recovery", status="running"))
    await db.commit()
    monkeypatch.setattr(backup_worker, "AsyncSessionFactory", async_sessionmaker(db.bind, expire_on_commit=False))
    async def execute(job_id, kind):
        return f"{kind}.7z", {"local": True}
    notifications = []
    async def notify_failure(kind, code):
        notifications.append((kind, code))
    monkeypatch.setattr(backup_worker, "_execute", execute)
    monkeypatch.setattr(backup_worker, "_notify_failure", notify_failure)
    await backup_worker.run_backup_worker()
    db.expire_all()
    jobs = (await db.execute(select(BackupJob))).scalars().all()
    old = next(job for job in jobs if job.id == "c" * 32)
    assert old.status == "failed" and old.error_code == "interrupted"
    assert any(job.kind == "logs" and job.status == "completed" for job in jobs)
    assert notifications == [("recovery", "interrupted")]


async def test_failure_notification_respects_configured_chat(db, monkeypatch):
    db.add(BackupSettings(id=1, telegram_notify=True, telegram_target="123:7"))
    await db.commit()
    monkeypatch.setattr(backup_worker, "AsyncSessionFactory", async_sessionmaker(db.bind, expire_on_commit=False))
    sent = []
    async def notify(target, message):
        sent.append((target, message))
        return True
    monkeypatch.setattr(backup_worker, "send_to_chat", notify)
    await backup_worker._notify_failure("recovery", "backup_password_required")
    assert sent[0][0] == "123:7" and "Не задан пароль" in sent[0][1]
