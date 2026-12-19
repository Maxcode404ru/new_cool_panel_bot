"""Local backup operations constrained to managed names and directories."""

import os
import stat
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import BinaryIO

from app.services.backup_storage import backup_kind


def _directory(filename: str, recovery_dir: Path, log_archive_dir: Path) -> Path:
    return recovery_dir if backup_kind(filename) == "recovery" else log_archive_dir


def open_backup(filename: str, recovery_dir: Path, log_archive_dir: Path) -> BinaryIO:
    directory = _directory(filename, recovery_dir, log_archive_dir)
    if directory.is_symlink():
        raise ValueError("invalid_backup_directory")
    fd = os.open(directory / filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise ValueError("invalid_backup_file")
    return os.fdopen(fd, "rb")


def list_backups(recovery_dir: Path, log_archive_dir: Path) -> list[dict]:
    results = []
    for kind, directory in (("recovery", recovery_dir), ("logs", log_archive_dir)):
        if not directory.is_dir() or directory.is_symlink():
            continue
        for path in directory.iterdir():
            try:
                if backup_kind(path.name) != kind:
                    continue
                info = path.lstat()
                if not stat.S_ISREG(info.st_mode):
                    continue
                results.append({"filename": path.name, "kind": kind, "size": info.st_size,
                                "created_at": datetime.fromtimestamp(info.st_mtime, timezone.utc)})
            except (ValueError, FileNotFoundError):
                continue
    return sorted(results, key=lambda item: item["created_at"], reverse=True)


def delete_backup(filename: str, recovery_dir: Path, log_archive_dir: Path) -> None:
    directory = _directory(filename, recovery_dir, log_archive_dir)
    if directory.is_symlink():
        raise ValueError("invalid_backup_directory")
    path = directory / filename
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("invalid_backup_file")
    path.unlink()


def prune_backups(recovery_dir: Path, log_archive_dir: Path, days: int, now: datetime | None = None) -> int:
    if days <= 0:
        return 0
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=days)
    removed = 0
    for item in list_backups(recovery_dir, log_archive_dir):
        if item["created_at"] < cutoff:
            try:
                delete_backup(item["filename"], recovery_dir, log_archive_dir)
                removed += 1
            except FileNotFoundError:
                continue
    return removed
