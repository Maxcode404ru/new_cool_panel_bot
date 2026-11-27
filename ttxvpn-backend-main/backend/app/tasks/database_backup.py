import asyncio
import gzip
import logging
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

logger = logging.getLogger(__name__)


def _parse_db_url(database_url: str) -> dict | None:
    m = re.match(
        r"postgresql\+asyncpg://([^:]+):([^@]+)@([^:/]+):(\d+)/(.+)",
        database_url,
    )
    if not m:
        return None
    return {
        "user": m.group(1),
        "password": m.group(2),
        "host": m.group(3),
        "port": m.group(4),
        "dbname": m.group(5),
    }


def _cleanup_old(backup_dir: Path, keep_days: int) -> None:
    cutoff = time.time() - keep_days * 86400
    for f in backup_dir.iterdir():
        if f.is_file() and f.stat().st_mtime < cutoff:
            f.unlink()
            logger.info("Removed old database backup: %s", f.name)


def _compress_file(sql_path: Path, password: str | None) -> Path:
    if password:
        try:
            import pyzipper
            zip_path = sql_path.with_suffix(".zip")
            with pyzipper.AESZipFile(
                str(zip_path), "w",
                compression=pyzipper.ZIP_DEFLATED,
                encryption=pyzipper.WZ_AES,
            ) as zf:
                zf.setpassword(password.encode())
                zf.write(str(sql_path), sql_path.name)
            sql_path.unlink()
            return zip_path
        except ImportError:
            logger.warning("pyzipper is not installed; using gzip without encryption")

    gz_path = sql_path.with_suffix(".sql.gz")
    with open(sql_path, "rb") as f_in, gzip.open(gz_path, "wb") as f_out:
        shutil.copyfileobj(f_in, f_out)
    sql_path.unlink()
    return gz_path


_S3_UPLOAD_MAX_ATTEMPTS = 3
_S3_UPLOAD_DELAYS_SECONDS = [60, 300, 600]


def _upload_to_s3_sync(settings, file_path: Path, telegram_sent: bool) -> bool:
    try:
        import boto3
        from botocore.config import Config

        kwargs: dict = {
            "aws_access_key_id": settings.s3_backup_access,
            "aws_secret_access_key": settings.s3_backup_secret,
            "region_name": settings.s3_backup_region,
            "config": Config(connect_timeout=10, read_timeout=20, retries={"max_attempts": 1}),
        }
        if settings.s3_backup_url:
            kwargs["endpoint_url"] = settings.s3_backup_url
        client = boto3.client("s3", **kwargs)
        s3_key = (
            f"{settings.s3_backup_bucket_dir}/{file_path.name}"
            if settings.s3_backup_bucket_dir
            else file_path.name
        )
    except ImportError:
        logger.warning("boto3 is not installed; S3 upload skipped")
        return False

    last_exc: Exception | None = None
    for attempt in range(1, _S3_UPLOAD_MAX_ATTEMPTS + 1):
        time.sleep(_S3_UPLOAD_DELAYS_SECONDS[attempt - 1])
        try:
            client.upload_file(str(file_path), settings.s3_backup_bucket, s3_key)
            logger.info("Backup uploaded to S3: s3://%s/%s", settings.s3_backup_bucket, s3_key)
            return True
        except Exception as exc:
            last_exc = exc
            logger.warning(
                "S3 upload attempt %d/%d failed: %s",
                attempt, _S3_UPLOAD_MAX_ATTEMPTS, exc,
            )

    telegram_note = "was sent to Telegram" if telegram_sent else "was NOT sent to Telegram (see the separate error above)"
    logger.error(
        "S3 upload failed after %d attempts: %s. The local copy is kept; the copy %s.",
        _S3_UPLOAD_MAX_ATTEMPTS, last_exc, telegram_note,
    )
    return False


async def run_database_backup() -> None:
    from app.config import settings

    if not settings.database_backup_enabled:
        return

    logger.info("Database backup started")
    backup_dir = Path(settings.database_backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)

    db = _parse_db_url(settings.database_url)
    if not db:
        logger.error("Could not parse DATABASE_URL for the database backup")
        return

    from datetime import datetime, timezone
    ts = datetime.now(timezone.utc).strftime("%H%M%S_%d%m%Y")
    dump_file = backup_dir / f"database_{ts}.sql"

    env = os.environ.copy()
    env["PGPASSWORD"] = db["password"]

    try:
        result = await asyncio.to_thread(
            subprocess.run,
            [
                "pg_dump",
                "-h", db["host"],
                "-p", db["port"],
                "-U", db["user"],
                "-d", db["dbname"],
                "--exclude-table-data=rate_limit_counters",
                "-f", str(dump_file),
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=300,
        )
        if result.returncode != 0:
            logger.error("pg_dump failed: %s", result.stderr)
            return
    except FileNotFoundError:
        logger.error("pg_dump not found; install postgresql-client in the Dockerfile")
        return
    except subprocess.TimeoutExpired:
        logger.error("pg_dump timed out")
        return
    except Exception as exc:
        logger.error("pg_dump error: %s", exc)
        return

    final_file = dump_file
    if settings.database_backup_compress:
        try:
            final_file = await asyncio.to_thread(
                _compress_file,
                dump_file,
                settings.database_backup_password or None,
            )
        except Exception as exc:
            logger.error("Database backup compression failed: %s", exc)

    logger.info("Database backup created: %s (%.1f KB)", final_file.name, final_file.stat().st_size / 1024)

    telegram_sent = False
    if settings.database_backup_send_telegram and settings.database_backup_chat_id:
        try:
            from app.services.telegram_notify import send_file_to_chat
            telegram_sent = await send_file_to_chat(
                settings.database_backup_chat_id,
                f"💾 <b>Бэкап БД</b>: <code>{final_file.name}</code>",
                final_file,
            )
            if not telegram_sent:
                logger.warning("Could not send the database backup to Telegram")
        except Exception as exc:
            logger.error("Database backup Telegram delivery failed: %s", exc)

    if settings.s3_backup_enabled and settings.s3_backup_bucket:
        await asyncio.to_thread(_upload_to_s3_sync, settings, final_file, telegram_sent)

    await asyncio.to_thread(_cleanup_old, backup_dir, settings.database_backup_keep_days)
