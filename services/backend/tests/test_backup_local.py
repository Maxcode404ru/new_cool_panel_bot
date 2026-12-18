import os
from datetime import datetime, timedelta, timezone

import pytest

from app.services.backup_local import delete_backup, list_backups, open_backup, prune_backups


def test_local_backups_are_scoped_and_retained_safely(tmp_path):
    recovery = tmp_path / "backups"
    logs = tmp_path / "logs"
    recovery.mkdir()
    logs.mkdir()
    name = "recovery_20261201T040000Z_" + "a" * 32 + ".7z"
    log_name = "logs_20261210T000000Z_" + "b" * 32 + ".tar.gz"
    old = recovery / name
    old.write_bytes(b"data")
    (logs / log_name).write_bytes(b"logs")
    unrelated = recovery / "unrelated.txt"
    unrelated.write_bytes(b"keep")
    link = recovery / ("recovery_20261201T050000Z_" + "c" * 32 + ".7z")
    link.symlink_to(unrelated)
    now = datetime.now(timezone.utc)
    timestamp = (now - timedelta(days=10)).timestamp()
    os.utime(old, (timestamp, timestamp))
    assert {item["filename"] for item in list_backups(recovery, logs)} == {name, log_name}
    with open_backup(name, recovery, logs) as handle:
        assert handle.read() == b"data"
    with pytest.raises(OSError):
        open_backup(link.name, recovery, logs)
    with pytest.raises(ValueError):
        delete_backup("../unrelated.txt", recovery, logs)
    assert prune_backups(recovery, logs, 0, now) == 0
    assert prune_backups(recovery, logs, 3, now) == 1
    assert unrelated.exists() and link.is_symlink() and (logs / log_name).exists()
