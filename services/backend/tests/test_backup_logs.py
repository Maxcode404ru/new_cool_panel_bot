import subprocess
import tarfile
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.services import backup_logs


@pytest.mark.parametrize("password", [None, "synthetic-password"])
def test_log_backup_is_created_with_optional_encryption(tmp_path, monkeypatch, password):
    rotated = tmp_path / "info.log.2026-12-10"
    rotated.write_text("sample log\n")
    monkeypatch.setattr(backup_logs, "rotate_log_files", lambda config: ("2026-12-10", [rotated]))
    destination = tmp_path / ("logs.7z" if password else "logs.tar.gz")
    backup_logs.create_log_backup(None, destination, password, 6, tmp_path)
    assert not rotated.exists()
    if password:
        extracted = tmp_path / "extracted"
        result = subprocess.run(["7z", "x", "-y", f"-o{extracted}", "-psynthetic-password", str(destination)],
                                capture_output=True, check=False)
        assert result.returncode == 0
        assert (extracted / rotated.name).read_text() == "sample log\n"
    else:
        with tarfile.open(destination, "r:gz") as archive:
            assert archive.extractfile(rotated.name).read() == b"sample log\n"


def test_log_archive_failure_keeps_rotated_files(tmp_path, monkeypatch):
    rotated = tmp_path / "info.log.2026-12-10"
    rotated.write_text("sample log\n")
    monkeypatch.setattr(backup_logs, "rotate_log_files", lambda config: ("2026-12-10", [rotated]))
    def fail(*args):
        raise RuntimeError("synthetic failure")
    monkeypatch.setattr(backup_logs, "create_encrypted_archive", fail)
    with pytest.raises(RuntimeError):
        backup_logs.create_log_backup(None, tmp_path / "logs.7z", "password", 6, tmp_path)
    assert rotated.read_text() == "sample log\n"


def test_delayed_rotation_keeps_current_day_records_in_active_log(tmp_path, monkeypatch):
    now = datetime.now(timezone.utc)
    previous = (now - timedelta(days=1)).strftime("%H:%M:%S %d.%m.%Y")
    current = now.strftime("%H:%M:%S %d.%m.%Y")
    rotated = tmp_path / "info.log.2026-12-10"
    rotated.write_text(f"{previous} | previous\n{current} | current\n")
    monkeypatch.setattr(backup_logs, "rotate_log_files", lambda config: ("2026-12-10", [rotated]))
    config = SimpleNamespace(log_dir=str(tmp_path), log_info_file="info.log", log_warning_file="warning.log",
                             log_error_file="error.log", log_payment_file="payment.log",
                             log_frontend_file="frontend.log", log_bot_file="bot.log")
    destination = tmp_path / "logs.tar.gz"
    backup_logs.create_log_backup(config, destination, None, 6, tmp_path)
    assert (tmp_path / "info.log").read_text() == f"{current} | current\n"
    assert not rotated.exists()
