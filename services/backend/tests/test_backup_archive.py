import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services.backup_archive import ArchiveCreationError, create_encrypted_archive


def test_archive_encrypts_contents_and_headers_and_restores(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / ".env").write_text("synthetic-secret", encoding="utf-8")
    (source / "dump.sql").write_text("synthetic-dump", encoding="utf-8")
    destination = tmp_path / "backup.7z"
    create_encrypted_archive(source, destination, "synthetic-password", 6)
    assert destination.stat().st_mode & 0o777 == 0o600
    data = destination.read_bytes()
    assert b"synthetic-secret" not in data and b"dump.sql" not in data

    result = subprocess.run(
        ["7z", "x", "-y", "-osynthetic", "-psynthetic-password", str(destination)],
        cwd=tmp_path, capture_output=True, check=False,
    )
    assert result.returncode == 0
    assert (tmp_path / "synthetic" / ".env").read_text() == "synthetic-secret"
    assert (tmp_path / "synthetic" / "dump.sql").read_text() == "synthetic-dump"
    wrong = subprocess.run(["7z", "t", "-pwrong", str(destination)], capture_output=True)
    assert wrong.returncode != 0


@pytest.mark.parametrize("password", ["", "hello\nworld", "hello\rworld", "hello\0world"])
def test_rejects_invalid_password_without_creating_archive(tmp_path, password):
    with pytest.raises(ValueError):
        create_encrypted_archive(tmp_path, tmp_path / "result.7z", password, 6)
    assert not (tmp_path / "result.7z").exists()


def test_failed_archiver_does_not_publish(tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        raise OSError("synthetic failure")
    monkeypatch.setattr(subprocess, "run", fail)
    with pytest.raises(ArchiveCreationError):
        create_encrypted_archive(tmp_path, tmp_path / "result.7z", "secret", 6)
    assert list(tmp_path.iterdir()) == []


def test_failed_integrity_check_does_not_publish(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    def fake_run(args, **kwargs):
        if args[1] == "a":
            Path(args[-2]).write_bytes(b"corrupt")
            return SimpleNamespace(returncode=0)
        return SimpleNamespace(returncode=2)
    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(ArchiveCreationError, match="archive_verification_failed"):
        create_encrypted_archive(source, tmp_path / "backup.7z", "secret", 6)
    assert not (tmp_path / "backup.7z").exists()
