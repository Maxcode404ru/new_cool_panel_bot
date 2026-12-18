import asyncio
import gzip
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

logger = logging.getLogger(__name__)

_BACKUP_NAME = re.compile(r"database_\d{6}_\d{8}\.(?:sql(?:\.gz)?|zip)", re.ASCII)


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
    # Zero means unlimited retention. Negative values fail safe as well: a
    # malformed policy must never turn into immediate deletion of all backups.
    if keep_days <= 0:
        return
    cutoff = time.time() - keep_days * 86400
    for f in backup_dir.iterdir():
        if _BACKUP_NAME.fullmatch(f.name) and not f.is_symlink() and f.is_file() and f.stat().st_mtime < cutoff:
            f.unlink()
            logger.info("Removed old database backup: %s", f.name)


def _compress_file(sql_path: Path, password: str | None) -> Path:
    if password:
        import pyzipper

        zip_path = sql_path.with_suffix(".zip")
        with pyzipper.AESZipFile(
            str(zip_path), "w",
            compression=pyzipper.ZIP_DEFLATED,
            encryption=pyzipper.WZ_AES,
        ) as zf:
            zf.setpassword(password.encode())
            zf.write(str(sql_path), sql_path.name)
        return zip_path

    gz_path = sql_path.with_suffix(".sql.gz")
    with open(sql_path, "rb") as f_in, gzip.open(gz_path, "wb") as f_out:
        shutil.copyfileobj(f_in, f_out)
    return gz_path


_S3_UPLOAD_MAX_ATTEMPTS = 3
_S3_UPLOAD_RETRY_DELAYS_SECONDS = (15, 60)
_S3_CONNECT_TIMEOUT_SECONDS = 10
_S3_READ_TIMEOUT_SECONDS = 60
_S3_MULTIPART_THRESHOLD_BYTES = 8 * 1024 * 1024
_S3_MULTIPART_CHUNK_SIZE_BYTES = 8 * 1024 * 1024
_S3_MAX_CONCURRENCY = 4
_S3_TRANSIENT_ERROR_CODES = frozenset({
    "SlowDown", "Throttling", "ThrottlingException", "ThrottledException",
    "RequestThrottled", "RequestThrottledException", "TooManyRequests",
    "TooManyRequestsException", "RequestTimeout", "InternalError",
    "ServiceUnavailable", "BandwidthLimitExceeded", "RequestLimitExceeded",
    "ProvisionedThroughputExceededException",
})
_S3_KNOWN_ERROR_CODES = _S3_TRANSIENT_ERROR_CODES | frozenset({
    "AccessDenied", "AccountProblem", "AllAccessDisabled", "BadDigest",
    "BadRequest", "BucketAlreadyExists", "BucketAlreadyOwnedByYou",
    "BucketNotEmpty", "EntityTooLarge", "EntityTooSmall", "ExpiredToken",
    "Forbidden", "IncompleteBody", "InvalidAccessKeyId", "InvalidArgument",
    "InvalidBucketName", "InvalidDigest", "InvalidPart", "InvalidPartOrder",
    "InvalidRequest", "InvalidToken", "InvalidURI", "KeyTooLongError",
    "MalformedXML", "MethodNotAllowed", "MissingContentLength",
    "MissingSecurityHeader", "NoSuchBucket", "NoSuchBucketPolicy", "NoSuchKey",
    "NoSuchUpload", "NotImplemented", "OperationAborted", "PermanentRedirect",
    "PreconditionFailed", "QuotaExceeded", "Redirect", "RequestHeaderTooLarge",
    "RequestTimeTooSkewed", "SignatureDoesNotMatch", "TemporaryRedirect",
    "XAmzContentSHA256Mismatch",
})
_S3_TRANSIENT_ERROR_NAMES = frozenset({
    "ReadTimeoutError", "ConnectTimeoutError", "EndpointConnectionError",
    "ConnectionClosedError", "ConnectionResetError", "ConnectionRefusedError",
    "ConnectionAbortedError", "ConnectionError", "ProxyConnectionError",
    "ResponseStreamingError", "BrokenPipeError", "TimeoutError",
    "IncompleteReadError", "URLError",
})


def _s3_client_error_parts(exc: Exception) -> tuple[int | None, str]:
    response = getattr(exc, "response", None)
    if not isinstance(response, dict):
        return None, ""
    error = response.get("Error")
    if not isinstance(error, dict):
        error = {}
    code = error.get("Code")
    if not isinstance(code, str) or code not in _S3_KNOWN_ERROR_CODES:
        code = ""
    metadata = response.get("ResponseMetadata")
    if not isinstance(metadata, dict):
        metadata = {}
    status = metadata.get("HTTPStatusCode")
    if isinstance(status, bool) or not isinstance(status, int):
        status = error.get("HTTPStatusCode")
    if isinstance(status, bool) or not isinstance(status, int):
        status = None
    return status, code


def _s3_root_exception(exc: Exception) -> Exception:
    """Unwrap boto3's S3UploadFailedError without touching its message."""
    current = exc
    seen: set[int] = set()
    while id(current) not in seen:
        seen.add(id(current))
        status, code = _s3_client_error_parts(current)
        if status is not None or code or type(current).__name__ in _S3_TRANSIENT_ERROR_NAMES:
            return current
        cause = getattr(current, "__cause__", None) or getattr(current, "__context__", None)
        if not isinstance(cause, Exception):
            break
        current = cause
    return current


def _s3_error_identity(exc: Exception) -> tuple[str, str]:
    """Return only a safe exception type name and sanitized service code."""
    name = type(exc).__name__
    if not re.fullmatch(r"[A-Za-z0-9_]{1,80}", name):
        name = "Exception"
    root = _s3_root_exception(exc)
    status, code = _s3_client_error_parts(root)
    if not code and status is not None:
        code = str(status)
    return name, code


def _is_retryable_s3_error(exc: Exception) -> bool:
    root = _s3_root_exception(exc)
    status, code = _s3_client_error_parts(root)
    if status is not None or code:
        if status in {408, 429} or (status is not None and status >= 500):
            return True
        return code in _S3_TRANSIENT_ERROR_CODES
    if type(root).__name__ in _S3_TRANSIENT_ERROR_NAMES:
        return True
    return isinstance(root, (TimeoutError, ConnectionError))


def _upload_to_s3_sync(settings, file_path: Path, telegram_sent: bool) -> bool:
    path = Path(file_path)
    started = time.monotonic()
    try:
        if not path.is_file():
            raise FileNotFoundError(path.name)
        size = path.stat().st_size
    except OSError as exc:
        error_type, code = _s3_error_identity(exc)
        logger.error(
            "S3 upload failed (phase=local_file, error=%s, code=%s)",
            error_type, code or "-",
        )
        return False

    try:
        import boto3
        from boto3.s3.transfer import TransferConfig
        from botocore.config import Config
    except ImportError:
        logger.warning("boto3 is not installed; S3 upload skipped")
        return False

    try:
        kwargs: dict = {
            "aws_access_key_id": settings.s3_backup_access,
            "aws_secret_access_key": settings.s3_backup_secret,
            "region_name": settings.s3_backup_region,
            "config": Config(
                connect_timeout=_S3_CONNECT_TIMEOUT_SECONDS,
                read_timeout=_S3_READ_TIMEOUT_SECONDS,
                retries={"total_max_attempts": 1},
            ),
        }
        if settings.s3_backup_url:
            kwargs["endpoint_url"] = settings.s3_backup_url
        client = boto3.client("s3", **kwargs)
        transfer_config = TransferConfig(
            multipart_threshold=_S3_MULTIPART_THRESHOLD_BYTES,
            multipart_chunksize=_S3_MULTIPART_CHUNK_SIZE_BYTES,
            max_concurrency=_S3_MAX_CONCURRENCY,
        )
        s3_key = (
            f"{settings.s3_backup_bucket_dir}/{path.name}"
            if settings.s3_backup_bucket_dir
            else path.name
        )
    except Exception as exc:  # noqa: BLE001 — log only a safe type/code
        error_type, code = _s3_error_identity(exc)
        logger.error(
            "S3 upload failed (phase=client, error=%s, code=%s)",
            error_type, code or "-",
        )
        return False

    attempts_made = 0
    last_type = "Unknown"
    last_code = ""
    for attempt in range(1, _S3_UPLOAD_MAX_ATTEMPTS + 1):
        if attempt > 1:
            delay = _S3_UPLOAD_RETRY_DELAYS_SECONDS[
                min(attempt - 2, len(_S3_UPLOAD_RETRY_DELAYS_SECONDS) - 1)
            ]
            logger.info(
                "S3 upload retry scheduled (phase=upload, attempt=%d/%d, delay_seconds=%d)",
                attempt, _S3_UPLOAD_MAX_ATTEMPTS, delay,
            )
            time.sleep(delay)
        attempts_made = attempt
        try:
            client.upload_file(
                str(path), settings.s3_backup_bucket, s3_key, Config=transfer_config
            )
        except Exception as exc:  # noqa: BLE001 — no raw SDK exception in logs
            error_type, code = _s3_error_identity(exc)
            retryable = _is_retryable_s3_error(exc)
            last_type, last_code = error_type, code
            logger.warning(
                "S3 upload attempt %d/%d failed (phase=upload, error=%s, code=%s, "
                "retryable=%s, size_bytes=%d, elapsed_seconds=%.1f)",
                attempt, _S3_UPLOAD_MAX_ATTEMPTS, error_type, code or "-",
                retryable, size, time.monotonic() - started,
            )
            if retryable and attempt < _S3_UPLOAD_MAX_ATTEMPTS:
                continue
            break
        logger.info(
            "Backup uploaded to S3 (phase=upload, attempts=%d, size_bytes=%d, "
            "elapsed_seconds=%.1f)",
            attempt, size, time.monotonic() - started,
        )
        return True

    telegram_note = (
        "was sent to Telegram" if telegram_sent
        else "was NOT sent to Telegram (see the separate error above)"
    )
    logger.error(
        "S3 upload failed after %d attempt(s) (phase=upload, error=%s, code=%s, "
        "size_bytes=%d, elapsed_seconds=%.1f). The local copy is kept; the copy %s.",
        attempts_made, last_type, last_code or "-", size,
        time.monotonic() - started, telegram_note,
    )
    return False


def _create_backup(backup_dir: Path, name: str, db: dict, *, compress: bool, password: str) -> Path | None:
    with tempfile.TemporaryDirectory(prefix=".backup-", dir=backup_dir) as staging:
        dump_file = Path(staging) / name
        if not _dump_database(db, dump_file):
            return None

        final_file = dump_file
        if compress or password:
            try:
                final_file = _compress_file(dump_file, password or None)
            except Exception as exc:
                if password:
                    logger.error("Database backup encryption failed (%s)", type(exc).__name__)
                    return None
                logger.error("Database backup compression failed: %s", exc)

        return final_file.replace(backup_dir / final_file.name)


def _dump_database(db: dict, dump_file: Path) -> bool:
    env = os.environ.copy()
    env["PGPASSWORD"] = db["password"]

    try:
        result = subprocess.run(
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
            return False
    except FileNotFoundError:
        logger.error("pg_dump not found; install postgresql-client in the Dockerfile")
        return False
    except subprocess.TimeoutExpired:
        logger.error("pg_dump timed out")
        return False
    except Exception as exc:
        logger.error("pg_dump error: %s", exc)
        return False
    return True


async def run_database_backup() -> None:
    from datetime import datetime, timezone

    from app.config import settings

    if not settings.database_backup_enabled:
        return

    logger.info("Database backup started")
    # Old files in the parent directory cannot be distinguished from restored dumps.
    backup_dir = Path(settings.database_backup_dir) / "scheduled"
    if backup_dir.is_symlink():
        logger.error("Scheduled database backup directory must not be a symlink")
        return
    backup_dir.mkdir(parents=True, exist_ok=True, mode=0o700)

    db = _parse_db_url(settings.database_url)
    if not db:
        logger.error("Could not parse DATABASE_URL for the database backup")
        return

    try:
        from app.database import AsyncSessionFactory
        from app.services import remnawave_profiles

        async with AsyncSessionFactory() as sync_db:
            await remnawave_profiles.sync_remnawave_profiles_for_backup(sync_db)
    except Exception as exc:  # noqa: BLE001 — keep scheduled backups available on panel outage
        logger.warning("Remnawave profile sync before database backup failed: %s", type(exc).__name__)

    ts = datetime.now(timezone.utc).strftime("%H%M%S_%d%m%Y")
    final_file = await asyncio.to_thread(
        _create_backup, backup_dir, f"database_{ts}.sql", db,
        compress=settings.database_backup_compress, password=settings.database_backup_password,
    )
    if final_file is None:
        return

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
