import asyncio
import gzip
import logging
import re
import shutil
import tarfile
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from app.config import settings
from app.logging_setup import log_file_names, log_files_by_service

logger = logging.getLogger(__name__)

ROTATION_GRACE_SECONDS = 2
_DAY_SUFFIX = re.compile(r"\.(\d{4}-\d{2}-\d{2})(?:\.gz)*$")
_BUNDLE_NAME = re.compile(r"^logs_(?:(backend|frontend|bot)_)?(\d{4}-\d{2}-\d{2})(?:_retry_[0-9a-f]{32})?\.tar\.gz$")
_LEGACY_BUNDLE_NAME = re.compile(r"^logs_\d{6}_(\d{2})(\d{2})(\d{4})\.tar\.gz$")


def _dated_log_file_name(name: str, log_names: tuple[str, ...]) -> tuple[str, str] | None:
    """Split a rotated file name into (base_log_name, iso_day)."""
    match = _DAY_SUFFIX.search(name)
    if match is None or not name.startswith(log_names):
        return None
    return name[: match.start()], match.group(1)


def _archive_dir(config) -> Path:
    return Path(config.log_backup_dir) if config.log_backup_dir else Path(config.log_dir)


def _archived_path(config, name: str, label: str) -> Path:
    suffix = ".gz" if config.log_rotation_compress else ""
    return _archive_dir(config) / f"{name}.{label}{suffix}"


def _closed_day(now: datetime) -> date:
    return (now - timedelta(days=1)).date()


def rotate_log_files(config, now: datetime | None = None) -> tuple[str, list[Path]]:
    now = now or datetime.now(timezone.utc)
    label = _closed_day(now).isoformat()
    log_dir = Path(config.log_dir)
    archive_dir = _archive_dir(config)
    archive_dir.mkdir(parents=True, exist_ok=True)

    renamed = False
    rotated: list[Path] = []
    seen: set[str] = set()
    log_names = log_file_names(config)
    for name in log_names:
        source = log_dir / name
        closed = log_dir / f"{name}.{label}"
        if _archived_path(config, name, label).exists():
            continue
        if not closed.exists():
            if not source.exists():
                continue
            source.rename(closed)
            renamed = True
        rotated.append(closed)
        seen.add(closed.name)

    if log_dir.is_dir():
        for path in log_dir.iterdir():
            if not path.is_file() or path.name in seen:
                continue
            dated = _dated_log_file_name(path.name, tuple(log_names))
            if dated is None or dated[1] > label:
                continue
            if path.name.endswith(".gz"):
                continue
            rotated.append(path)
            seen.add(path.name)

    if renamed:
        time.sleep(ROTATION_GRACE_SECONDS)
    return label, rotated


def archive_rotated_files(config, label: str, rotated: list[Path]) -> None:
    log_names = tuple(log_file_names(config))
    for closed in rotated:
        dated = _dated_log_file_name(closed.name, log_names)
        if dated is None:
            continue
        name, day = dated
        target = _archived_path(config, name, day)
        if target == closed:
            continue
        try:
            if config.log_rotation_compress:
                with open(closed, "rb") as src, gzip.open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                closed.unlink()
            else:
                closed.replace(target)
        except OSError:
            logger.warning(
                "Log archive step failed for %s; the file is kept for the next run",
                closed.name,
            )


def build_service_bundles(config, label: str, rotated: list[Path]) -> list[tuple[str, Path]]:
    bundles: list[tuple[str, Path]] = []
    for service, names in log_files_by_service(config).items():
        service_names = tuple(names)
        by_day: dict[str, list[Path]] = {}
        for path in rotated:
            dated = _dated_log_file_name(path.name, service_names)
            if dated is None:
                continue
            by_day.setdefault(dated[1], []).append(path)
        for day, paths in sorted(by_day.items()):
            archive_dir = _archive_dir(config)
            stem = f"logs_{service}_{day}"
            bundle = archive_dir / f"{stem}.tar.gz"
            if bundle.exists():
                bundle = archive_dir / f"{stem}_retry_{uuid4().hex}.tar.gz"
            with tempfile.TemporaryDirectory(prefix=".bundle-", dir=archive_dir) as staging:
                staged = Path(staging) / bundle.name
                with tarfile.open(staged, mode="w:gz") as tar:
                    for closed in paths:
                        tar.add(str(closed), arcname=_dated_log_file_name(closed.name, service_names)[0])
                staged.replace(bundle)
            bundles.append((service, bundle))
    return bundles


def _archive_day(name: str, log_names: tuple[str, ...]) -> date | None:
    try:
        if match := _BUNDLE_NAME.match(name):
            return date.fromisoformat(match.group(2))
        if match := _LEGACY_BUNDLE_NAME.match(name):
            day, month, year = match.groups()
            return date(int(year), int(month), int(day))
        if dated := _dated_log_file_name(name, log_names):
            return date.fromisoformat(dated[1])
    except ValueError:
        return None
    return None


def prune_old_archives(config, now: datetime | None = None) -> list[Path]:
    # Do not delete archived logs for unlimited or invalid negative retention.
    if config.log_rotation_keep_days <= 0:
        return []
    now = now or datetime.now(timezone.utc)
    oldest_kept = _closed_day(now) - timedelta(days=max(config.log_rotation_keep_days, 1) - 1)
    names = tuple(log_file_names(config))
    directories = dict.fromkeys([_archive_dir(config), Path(config.log_dir)])
    removed: list[Path] = []
    for directory in directories:
        if not directory.is_dir():
            continue
        for path in directory.iterdir():
            if not path.is_file():
                continue
            day = _archive_day(path.name, names)
            if day is None:
                continue
            if day < oldest_kept:
                try:
                    path.unlink()
                except OSError:
                    logger.warning("Could not remove old log archive: %s", path.name)
                    continue
                removed.append(path)
    return removed


async def _deliver_bundle(config, bundle: Path, service: str = "backend") -> None:
    from app.services.telegram_notify import send_file_to_chat

    telegram_sent = False
    try:
        telegram_sent = await send_file_to_chat(
            config.log_rotation_chat_id,
            f"📋 <b>Архив логов</b> ({service}): <code>{bundle.name}</code>",
            bundle,
        )
        if telegram_sent:
            logger.info("Log archive %s sent to Telegram", bundle.name)
        else:
            logger.warning("Could not send log archive %s to Telegram; the file is kept locally", bundle.name)
    except Exception as exc:
        logger.error("Log archive %s delivery failed: %s; the file is kept locally", bundle.name, exc)

    if config.s3_backup_enabled and config.s3_backup_bucket:
        from app.tasks.database_backup import _upload_to_s3_sync
        await asyncio.to_thread(_upload_to_s3_sync, config, bundle, telegram_sent)


async def run_log_rotation(config=None) -> None:
    config = config or settings
    label, rotated = await asyncio.to_thread(rotate_log_files, config)
    if not rotated:
        logger.info("Log rotation: nothing to archive for %s", label)
    else:
        bundles: list[tuple[str, Path]] = []
        if config.log_rotation_send_telegram and config.log_rotation_chat_id:
            bundles = await asyncio.to_thread(build_service_bundles, config, label, rotated)
        await asyncio.to_thread(archive_rotated_files, config, label, rotated)
        logger.info(
            "Log rotation: closed day %s (%s)", label, ", ".join(path.name for path in rotated)
        )
        for service, bundle in bundles:
            await _deliver_bundle(config, bundle, service)

    for path in await asyncio.to_thread(prune_old_archives, config):
        logger.info("Removed old log archive: %s", path.name)
