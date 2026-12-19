"""Create a managed daily archive of rotated logs."""

import os
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from app.logging_setup import log_file_names
from app.services.backup_archive import create_encrypted_archive
from app.services.backup_recovery import _copy_log_snapshot, _copy_today_log
from app.tasks.log_rotation import _dated_log_file_name, rotate_log_files


def create_log_backup(config, destination: Path, password: str | None, level: int, staging_dir: Path) -> None:
    if not 0 <= level <= 9:
        raise ValueError("invalid_compression_level")
    label, rotated = rotate_log_files(config)
    with tempfile.TemporaryDirectory(prefix=".logs-", dir=staging_dir) as temp:
        staging = Path(temp)
        for path in rotated:
            _copy_log_snapshot(path, staging / path.name)
        (staging / "day.txt").write_text(f"Closed UTC day: {label}; delayed rotation can include newer records.\n", encoding="utf-8")
        if password:
            create_encrypted_archive(staging, destination, password, level)
        else:
            with tempfile.TemporaryDirectory(prefix=".archive-", dir=destination.parent) as temp_output:
                staged = Path(temp_output) / "logs.tar.gz"
                with tarfile.open(staged, "w:gz", compresslevel=level) as archive:
                    for item in staging.iterdir():
                        archive.add(item, arcname=item.name, recursive=False)
                os.chmod(staged, 0o600)
                os.link(staged, destination, follow_symlinks=False)
        # If rotation was delayed, a closed file can include today's records.
        # Copy those back before deleting the closed file so manual backups
        # still capture everything since midnight. A crash may duplicate lines.
        if config is not None:
            today = datetime.now(timezone.utc)
            names = tuple(log_file_names(config))
            for path in rotated:
                parsed = _dated_log_file_name(path.name, names)
                snapshot = staging / path.name
                if parsed is None or not snapshot.exists():
                    continue
                current = staging / (path.name + ".today")
                _copy_today_log(snapshot, current, today)
                if current.stat().st_size:
                    target = Path(config.log_dir) / parsed[0]
                    fd = os.open(target, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
                    with os.fdopen(fd, "ab") as writer, current.open("rb") as reader:
                        while chunk := reader.read(1024 * 1024):
                            writer.write(chunk)
    # Rotation files remain available if archiving fails.
    for path in rotated:
        path.unlink(missing_ok=True)
