"""Scheduler-owned execution of the backup queue."""

import asyncio
import html
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select, update

from app.config import settings
from app.database import AsyncSessionFactory
from app.logging_setup import log_file_names
from app.models import BackupJob, BackupSettings, BackupStorage
from app.services.backup_jobs import claim_next, enqueue_due
from app.services.backup_local import prune_backups
from app.services.backup_logs import create_log_backup
from app.services.backup_recovery import create_recovery_backup
from app.services.backup_storage import StorageTarget, make_client, prune, upload
from app.services.secret_encryption import SecretCategory
from app.services.secret_store import get_secret
from app.services import remnawave_profiles
from app.services.notify import _now_str
from app.services.telegram_notify import send_file_to_chat, send_to_chat
from app.tasks.database_backup import _is_retryable_s3_error, _s3_error_identity
from app.tasks.log_rotation import _dated_log_file_name

logger = logging.getLogger(__name__)
RECOVERY_DIR = Path("/app/backups")
LOG_DIR = Path("/app/logs")
LOG_ARCHIVE_DIR = LOG_DIR / "archive"
STAGING_DIR = Path("/run/backup-tmp")
DEPLOYMENT_ROOT = Path("/run/backup-deployment")
BACKEND_ROOT = Path("/app")


@dataclass(frozen=True)
class Destination:
    id: int
    name: str
    retention_days: int
    target: StorageTarget | None = field(repr=False)


@dataclass(frozen=True)
class Configuration:
    local_days: int
    compression: int
    notify: bool
    send_file: bool
    telegram_target: str
    password: str | None = field(repr=False)
    destinations: tuple[Destination, ...] = field(repr=False)


async def _configuration() -> Configuration:
    async with AsyncSessionFactory() as db:
        policy = await db.get(BackupSettings, 1)
        if policy is None:
            raise RuntimeError("backup_settings_unavailable")
        password = await get_secret(db, "database_backup_password", SecretCategory.STORAGE)
        rows = (await db.execute(select(BackupStorage).where(BackupStorage.enabled.is_(True)))).scalars().all()
        destinations = []
        for row in rows:
            access = await get_secret(db, row.access_secret_name, SecretCategory.STORAGE) if row.access_secret_name else None
            secret = await get_secret(db, row.secret_secret_name, SecretCategory.STORAGE) if row.secret_secret_name else None
            target = (StorageTarget(row.endpoint, row.bucket, row.prefix, row.region, access, secret, policy.namespace)
                      if row.bucket and access and secret else None)
            destinations.append(Destination(row.id, row.name, row.retention_days, target))
        return Configuration(policy.local_retention_days, policy.compression_level, policy.telegram_notify,
                             policy.telegram_send_file, policy.telegram_target or "",
                             password, tuple(destinations))


async def _upload(destination: Destination, path: Path) -> bool:
    if destination.target is None:
        return False
    delays = (0, 5, 30)
    for attempt, delay in enumerate(delays, start=1):
        if delay:
            await asyncio.sleep(delay)
        try:
            client = make_client(destination.target, total_max_attempts=1)
            await asyncio.to_thread(upload, client, destination.target, path)
            try:
                prune_client = make_client(destination.target, total_max_attempts=3)
                await asyncio.to_thread(prune, prune_client, destination.target, destination.retention_days)
            except Exception as exc:
                logger.warning(
                    "S3 backup retention failed (phase=retention, error=%s)",
                    type(exc).__name__,
                )
            return True
        except Exception as exc:
            error_type, code = _s3_error_identity(exc)
            retryable = _is_retryable_s3_error(exc)
            logger.warning(
                "S3 backup upload attempt %d/%d failed (phase=upload, error=%s, "
                "code=%s, retryable=%s)",
                attempt, len(delays), error_type, code or "-", retryable,
            )
            if not retryable or attempt == len(delays):
                return False
    return False


async def _execute(job_id: str, kind: str) -> tuple[str, dict]:
    config = await _configuration()
    if kind == "recovery" and not config.password:
        raise ValueError("backup_password_required")
    for directory in (RECOVERY_DIR, LOG_ARCHIVE_DIR):
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not STAGING_DIR.is_dir():
        raise ValueError("backup_staging_unavailable")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    extension = "7z" if kind == "recovery" or config.password else "tar.gz"
    filename = f"{kind}_{stamp}_{job_id}.{extension}"
    path = (RECOVERY_DIR if kind == "recovery" else LOG_ARCHIVE_DIR) / filename
    log_config = settings.model_copy(update={"log_dir": str(LOG_DIR), "log_backup_dir": str(LOG_ARCHIVE_DIR),
                                             "log_rotation_compress": True})
    remnawave_sync_result: dict | None = None
    if kind == "recovery":
        try:
            async with AsyncSessionFactory() as sync_db:
                synced_profiles = await remnawave_profiles.sync_remnawave_profiles_for_backup(sync_db)
            remnawave_sync_result = {"ok": True, "profiles": synced_profiles}
        except Exception as exc:  # noqa: BLE001 — a panel outage must not prevent DB backup
            logger.warning(
                "Remnawave profile sync before backup failed: %s", type(exc).__name__,
            )
            remnawave_sync_result = {"ok": False, "error": type(exc).__name__}
    if kind == "recovery":
        names = tuple(log_file_names(log_config))
        log_files = [LOG_DIR / name for name in names]
        if LOG_DIR.is_dir():
            log_files.extend(path for path in LOG_DIR.iterdir()
                             if not path.name.endswith(".gz") and _dated_log_file_name(path.name, names))
        await asyncio.to_thread(create_recovery_backup, database_url=settings.database_url, log_files=log_files,
                                destination=path, password=config.password, compression_level=config.compression,
                                app_version=settings.app_version, backend_root=BACKEND_ROOT,
                                deployment_root=DEPLOYMENT_ROOT, staging_dir=STAGING_DIR)
    else:
        await asyncio.to_thread(create_log_backup, log_config, path, config.password, config.compression, STAGING_DIR)

    results = {"local": True, "s3": {}}
    if remnawave_sync_result is not None:
        results["remnawave_sync"] = remnawave_sync_result
    unencrypted_logs = kind == "logs" and not config.password
    for destination in config.destinations:
        results["s3"][str(destination.id)] = False if unencrypted_logs else await _upload(destination, path)
    if unencrypted_logs and (config.destinations or config.send_file):
        results["external_blocked"] = "backup_password_required"
    if config.notify or config.send_file:
        details = [html.escape(d.name) + (": задайте пароль" if unencrypted_logs else
                   ": OK" if results["s3"][str(d.id)] else ": ошибка")
                   for d in config.destinations]
        message = f"💾 <b>Резервная копия</b>\n\n🗂 Файл: <code>{html.escape(filename)}</code>\n📦 Локально: OK"
        detail_messages = []
        if details and len(message) + sum(map(len, details)) + len(details) * 2 > 850:
            message += "\n📦 S3: подробности в следующих сообщениях"
            current = "📦 <b>Доставка в S3</b>\n\n"
            for detail in details:
                if len(current) + len(detail) + 1 > 3500:
                    detail_messages.append(current)
                    current = "📦 <b>Доставка в S3</b>\n\n"
                current += detail + "\n"
            detail_messages.append(current.rstrip())
        elif details:
            message += "\n📦 S3: " + ", ".join(details)
        if unencrypted_logs and config.send_file:
            message += "\n🔒 Файл не отправлен: задайте пароль архива"
        message += f"\n\n🕐 {_now_str()}"
        targets = [("chat", config.telegram_target)] if config.telegram_target else [("owner", settings.owner_id)]
        results["telegram"] = {}
        for label, target in targets:
            try:
                if config.send_file and not unencrypted_logs:
                    delivered = await send_file_to_chat(target, message, path)
                else:
                    delivered = await send_to_chat(target, message)
                for detail_message in detail_messages:
                    if not delivered:
                        break
                    delivered = await send_to_chat(target, detail_message + f"\n\n🕐 {_now_str()}")
                results["telegram"][label] = delivered
            except Exception as exc:
                logger.warning("Backup Telegram delivery failed: %s", type(exc).__name__)
                results["telegram"][label] = False
    try:
        await asyncio.to_thread(prune_backups, RECOVERY_DIR, LOG_ARCHIVE_DIR, config.local_days)
    except Exception as exc:
        logger.warning("Local backup retention failed: %s", type(exc).__name__)
        results["local_retention"] = False
    return filename, results


async def _notify_failure(kind: str, error_code: str) -> None:
    async with AsyncSessionFactory() as db:
        policy = await db.get(BackupSettings, 1)
        if not policy or not (policy.telegram_notify or policy.telegram_send_file):
            return
        target = policy.telegram_target or settings.owner_id
    reason = "Не задан пароль архива" if error_code == "backup_password_required" else "Проверьте журнал scheduler"
    message = (f"💾 <b>Не удалось создать резервную копию</b>\n\n"
               f"🗂 Тип: {'БД' if kind == 'recovery' else 'логи'}\n"
               f"❌ Причина: {reason}\n\n🕐 {_now_str()}")
    try:
        await send_to_chat(target, message)
    except Exception as exc:
        logger.warning("Backup failure notification failed: %s", type(exc).__name__)


async def run_backup_worker() -> None:
    """Called under the scheduler's cross-process singleton lock."""
    async with AsyncSessionFactory() as db:
        policy = await db.get(BackupSettings, 1)
        if policy is None:
            logger.error("Backup settings unavailable")
            return
        await enqueue_due(db, policy.database_time)
        # A previous executor cannot still run while this singleton lock is held.
        interrupted = (await db.execute(update(BackupJob).where(BackupJob.status == "running").values(
            status="failed", error_code="interrupted", completed_at=datetime.now(timezone.utc)
        ).returning(BackupJob.kind, BackupJob.attempt_count))).all()
        job = await claim_next(db)
        job_info = (job.id, job.kind, job.attempt_count) if job is not None else None
        await db.commit()
    for interrupted_kind, interrupted_attempts in interrupted:
        if interrupted_attempts <= 1:
            try:
                await _notify_failure(interrupted_kind, "interrupted")
            except Exception as exc:
                logger.warning("Backup interruption notification unavailable: %s", type(exc).__name__)
    if job_info is None:
        return
    job_id, kind, attempt_count = job_info
    try:
        filename, results = await _execute(job_id, kind)
        error_code = None
    except Exception as exc:
        filename, results = None, None
        error_code = str(exc) if isinstance(exc, ValueError) and str(exc) in {
            "backup_password_required", "backup_staging_unavailable"
        } else "backup_failed"
        log_failure = logger.error if attempt_count == 1 else logger.warning
        log_failure("Backup job %s failed: %s", job_id, type(exc).__name__)
    async with AsyncSessionFactory() as db:
        job = await db.get(BackupJob, job_id)
        if job is not None:
            job.status = "failed" if error_code else "completed"
            job.error_code = error_code
            job.filename = filename
            job.delivery_results = results
            job.completed_at = datetime.now(timezone.utc)
            await db.commit()
    if error_code and attempt_count == 1:
        try:
            await _notify_failure(kind, error_code)
        except Exception as exc:
            logger.warning("Backup failure notification unavailable: %s", type(exc).__name__)
