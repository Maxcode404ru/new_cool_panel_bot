import hashlib
import os
import subprocess
import sys
import tarfile
from pathlib import Path

import httpx
import pytest

from app.config import settings
from app.services import file_parts, telegram_bots, telegram_notify

MAIN_TOKEN = "111111:main-token"
TECH_TOKEN = "222222:tech-token"
LOCAL_API = "http://telegram-bot-api:8081"
CHAT = "-1001234567890:7"


@pytest.fixture(autouse=True)
def _small_parts(monkeypatch):
    monkeypatch.setattr(settings, "bot_token", MAIN_TOKEN)
    monkeypatch.setattr(settings, "tech_bot_token", TECH_TOKEN)
    monkeypatch.setattr(settings, "tech_bot_api_url", "")
    monkeypatch.setattr(settings, "telegram_api_id", "")
    monkeypatch.setattr(settings, "telegram_api_hash", "")
    monkeypatch.setattr(telegram_bots, "CLOUD_UPLOAD_PART_BYTES", 10)
    monkeypatch.setattr(telegram_bots, "LOCAL_UPLOAD_PART_BYTES", 25)
    monkeypatch.setattr(telegram_notify, "UPLOAD_RETRY_DELAYS_SECONDS", (0, 0))


class _Response:
    def __init__(self, ok=True, status_code=200):
        self.status_code = status_code
        self._ok = ok
        self.text = ""

    def json(self):
        return {"ok": self._ok, "result": {}}


def _record(monkeypatch, fail=None):
    calls = []

    async def fake_post(self, url, *args, data=None, files=None, json=None, **kwargs):
        entry = {"url": str(url), "data": data, "json": json}
        if files:
            filename, reader = files["document"]
            entry["filename"] = filename
            entry["body"] = reader.read()
        calls.append(entry)
        if fail is not None and fail(entry, calls):
            return _Response(ok=False, status_code=500)
        return _Response()

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    return calls


def _file(tmp_path, size, name="database_dump.sql.gz"):
    path = tmp_path / name
    path.write_bytes(os.urandom(size))
    return path


# ─── Part planning and streaming ────────────────────────────────────────────


def test_parts_cover_the_file_without_gaps_or_overlap(tmp_path):
    path = tmp_path / "file.bin"
    path.write_bytes(b"x" * 23)
    parts = file_parts.plan_parts(path, 10)
    assert [(part.offset, part.length) for part in parts] == [(0, 10), (10, 10), (20, 3)]
    assert {part.total for part in parts} == {3}


def test_an_empty_file_is_a_single_part(tmp_path):
    path = tmp_path / "empty.bin"
    path.write_bytes(b"")
    assert [(part.length, part.filename) for part in file_parts.plan_parts(path, 10)] == [(0, "empty.bin")]


def test_the_bounded_reader_stays_inside_its_part(tmp_path):
    path = tmp_path / "data.bin"
    path.write_bytes(bytes(range(100)))
    with path.open("rb") as handle:
        reader = file_parts.BoundedFileReader(handle, 30, 20)
        assert reader.read(5) == bytes(range(30, 35))
        assert reader.tell() == 5
        assert reader.seek(0, os.SEEK_END) == 20
        reader.seek(0)
        assert reader.read() == bytes(range(30, 50))
        assert reader.read(1) == b""


def test_httpx_sends_an_exact_content_length_for_a_part(tmp_path):
    payload = os.urandom(300_000)
    path = tmp_path / "data.bin"
    path.write_bytes(payload)
    with path.open("rb") as handle:
        reader = file_parts.BoundedFileReader(handle, 1000, 200_000)
        request = httpx.Request("POST", "https://upload.invalid/", files={"document": ("data.bin", reader)})
        body = b"".join(request.stream)
    assert int(request.headers["Content-Length"]) == len(body)
    assert payload[1000:201_000] in body


# ─── Delivery ───────────────────────────────────────────────────────────────


async def test_a_file_within_one_part_is_sent_as_one_document(tmp_path, monkeypatch):
    path = _file(tmp_path, 10)
    calls = _record(monkeypatch)
    assert await telegram_notify.send_file_to_chat(CHAT, "caption", path) is True
    assert len(calls) == 1
    assert calls[0]["url"] == f"{telegram_bots.CLOUD_API_URL}/bot{TECH_TOKEN}/sendDocument"
    assert (calls[0]["filename"], calls[0]["data"]["caption"]) == (path.name, "caption")
    assert calls[0]["data"]["message_thread_id"] == "7"
    assert calls[0]["body"] == path.read_bytes()


async def test_a_larger_file_is_split_and_reassembles_exactly(tmp_path, monkeypatch):
    path = _file(tmp_path, 25)
    calls = _record(monkeypatch)
    assert await telegram_notify.send_file_to_chat(CHAT, "caption", path) is True
    documents = [call for call in calls if "filename" in call]
    assert [call["filename"] for call in documents] == [
        f"{path.name}.part001", f"{path.name}.part002", f"{path.name}.part003",
    ]
    assert [call["data"]["caption"] for call in documents] == [
        "caption\nЧасть 1/3", "caption\nЧасть 2/3", "caption\nЧасть 3/3",
    ]
    assert b"".join(call["body"] for call in documents) == path.read_bytes()
    assert calls[-1]["url"].endswith("/sendMessage")
    assert hashlib.sha256(path.read_bytes()).hexdigest() in calls[-1]["json"]["text"]


async def test_one_byte_over_the_part_size_makes_two_parts(tmp_path, monkeypatch):
    path = _file(tmp_path, 11)
    calls = _record(monkeypatch)
    assert await telegram_notify.send_file_to_chat(CHAT, "caption", path) is True
    assert [len(call["body"]) for call in calls if "filename" in call] == [10, 1]


async def test_the_local_bot_api_uses_the_larger_part_size(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "telegram_api_id", "123")
    monkeypatch.setattr(settings, "telegram_api_hash", "hash")
    monkeypatch.setattr(settings, "tech_bot_api_url", LOCAL_API)
    path = _file(tmp_path, 25)
    calls = _record(monkeypatch)
    assert await telegram_notify.send_file_to_chat(CHAT, "caption", path) is True
    assert [call["url"] for call in calls] == [f"{LOCAL_API}/bot{TECH_TOKEN}/sendDocument"]


async def test_a_failing_part_stops_the_upload_after_its_retries(tmp_path, monkeypatch):
    path = _file(tmp_path, 25)
    calls = _record(monkeypatch, fail=lambda entry, _: entry.get("filename", "").endswith("part002"))
    assert await telegram_notify.send_file_to_chat(CHAT, "caption", path) is False
    names = [call.get("filename") for call in calls]
    assert names.count(f"{path.name}.part002") == 3
    assert f"{path.name}.part003" not in names
    assert not any(call["url"].endswith("/sendMessage") for call in calls)


async def test_a_transient_failure_is_retried(tmp_path, monkeypatch):
    path = _file(tmp_path, 10)
    calls = _record(monkeypatch, fail=lambda entry, calls: len(calls) == 1)
    assert await telegram_notify.send_file_to_chat(CHAT, "caption", path) is True
    assert len(calls) == 2


async def test_nothing_is_sent_to_an_invalid_chat(tmp_path, monkeypatch):
    calls = _record(monkeypatch)
    assert await telegram_notify.send_file_to_chat("not-a-chat", "caption", _file(tmp_path, 5)) is False
    assert calls == []


async def test_the_file_is_never_loaded_whole(tmp_path, monkeypatch):
    path = _file(tmp_path, 25)
    _record(monkeypatch)

    def _forbidden(self):
        raise AssertionError("the whole file must not be read into memory")

    monkeypatch.setattr(Path, "read_bytes", _forbidden)
    assert await telegram_notify.send_file_to_chat(CHAT, "caption", path) is True


# ─── Callers ────────────────────────────────────────────────────────────────


async def test_database_backup_streams_the_dump_and_skips_rate_limit_counters(tmp_path, monkeypatch):
    from app.tasks import database_backup

    monkeypatch.setattr(settings, "database_backup_enabled", True)
    monkeypatch.setattr(settings, "database_backup_dir", str(tmp_path))
    monkeypatch.setattr(settings, "database_backup_compress", True)
    monkeypatch.setattr(settings, "database_backup_password", "")
    monkeypatch.setattr(settings, "database_backup_send_telegram", True)
    monkeypatch.setattr(settings, "database_backup_chat_id", CHAT)
    monkeypatch.setattr(settings, "s3_backup_enabled", False)

    pg_dump_args = []

    def fake_run(args, **kwargs):
        pg_dump_args.extend(args)
        Path(args[args.index("-f") + 1]).write_text("-- dump")
        return subprocess.CompletedProcess(args, 0, "", "")

    sent = []

    async def fake_send(raw_target, caption, path):
        sent.append((raw_target, path))
        return True

    monkeypatch.setattr(database_backup.subprocess, "run", fake_run)
    monkeypatch.setattr(telegram_notify, "send_file_to_chat", fake_send)
    await database_backup.run_database_backup()

    assert "--exclude-table-data=rate_limit_counters" in pg_dump_args
    assert len(sent) == 1
    target, path = sent[0]
    assert target == CHAT
    assert path.exists() and path.name.endswith(".sql.gz")


@pytest.mark.parametrize("failure", [None, "missing_dependency", "write_error"])
async def test_password_protects_database_backups_even_without_compression(
    tmp_path, monkeypatch, caplog, failure,
):
    import pyzipper

    from app.tasks import database_backup

    password = "synthetic-test-password"
    monkeypatch.setattr(settings, "database_backup_enabled", True)
    monkeypatch.setattr(settings, "database_backup_dir", str(tmp_path))
    monkeypatch.setattr(settings, "database_backup_compress", False)
    monkeypatch.setattr(settings, "database_backup_password", password)
    monkeypatch.setattr(settings, "database_backup_send_telegram", True)
    monkeypatch.setattr(settings, "database_backup_chat_id", CHAT)
    monkeypatch.setattr(settings, "s3_backup_enabled", True)
    monkeypatch.setattr(settings, "s3_backup_bucket", "synthetic-bucket")

    def fake_dump(args, **kwargs):
        Path(args[args.index("-f") + 1]).write_bytes(b"-- synthetic dump")
        return subprocess.CompletedProcess(args, 0, "", "")

    sent = []

    async def fake_telegram(target, caption, path):
        sent.append(path)
        return True

    def fake_s3(settings, path, telegram_sent):
        sent.append(path)

    def failed_write(self, *args, **kwargs):
        raise OSError(password)

    monkeypatch.setattr(database_backup.subprocess, "run", fake_dump)
    monkeypatch.setattr(telegram_notify, "send_file_to_chat", fake_telegram)
    monkeypatch.setattr(database_backup, "_upload_to_s3_sync", fake_s3)
    if failure == "missing_dependency":
        monkeypatch.setitem(sys.modules, "pyzipper", None)
    elif failure == "write_error":
        monkeypatch.setattr(pyzipper.AESZipFile, "write", failed_write)

    await database_backup.run_database_backup()

    remaining = list((tmp_path / "scheduled").iterdir())
    if failure:
        assert remaining == sent == []
        assert "Database backup encryption failed" in caplog.text
        assert password not in caplog.text
    else:
        assert len(remaining) == 1
        assert sent == remaining * 2
        path = remaining[0]
        assert path.suffix == ".zip"
        with pyzipper.AESZipFile(path) as archive:
            assert archive.infolist()[0].flag_bits & 1
            archive.setpassword(password.encode())
            assert archive.read(archive.namelist()[0]) == b"-- synthetic dump"


def test_database_backup_retention_removes_only_scheduled_artifacts(tmp_path):
    from app.tasks.database_backup import _cleanup_old

    scheduled = tmp_path / "scheduled"
    scheduled.mkdir()
    old = scheduled / "database_030000_23112026.zip"
    manual = tmp_path / "database_030000_23112026.zip"
    restore = scheduled / "restore.sql"
    new = scheduled / "database_030000_24112026.sql.gz"
    for path in (old, manual, restore, new):
        path.touch()
    for path in (old, manual, restore):
        os.utime(path, (1, 1))
    link = scheduled / "database_020000_23112026.sql"
    link.symlink_to(manual)

    _cleanup_old(scheduled, 1)

    assert not old.exists()
    assert all(path.exists() for path in (manual, restore, new, link))


@pytest.mark.parametrize("keep_days", [0, -1])
def test_database_backup_unlimited_or_invalid_retention_preserves_old_files(tmp_path, keep_days):
    from app.tasks.database_backup import _cleanup_old

    old = tmp_path / "database_030000_23112026.zip"
    old.touch()
    os.utime(old, (1, 1))
    _cleanup_old(tmp_path, keep_days)
    assert old.exists()


async def test_log_rotation_builds_the_archive_on_disk_and_streams_it(tmp_path, monkeypatch):
    from app.tasks import log_rotation

    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    (log_dir / "info.log").write_text("line")

    class _Settings:
        log_info_file = "info.log"
        log_warning_file = "warning.log"
        log_error_file = "error.log"
        log_payment_file = "payment.log"
        log_frontend_file = "frontend.log"
        log_bot_file = "bot.log"
        log_rotation_send_telegram = True
        log_rotation_chat_id = CHAT
        log_rotation_keep_days = 7
        log_rotation_compress = True
        s3_backup_enabled = False
        s3_backup_bucket = ""

    rotation_settings = _Settings()
    rotation_settings.log_dir = str(log_dir)
    rotation_settings.log_backup_dir = str(tmp_path / "archive")

    sent = []

    async def fake_send(raw_target, caption, path):
        sent.append(path)
        return True

    monkeypatch.setattr(log_rotation, "ROTATION_GRACE_SECONDS", 0)
    monkeypatch.setattr(telegram_notify, "send_file_to_chat", fake_send)
    await log_rotation.run_log_rotation(rotation_settings)

    assert len(sent) == 1 and sent[0].exists()
    with tarfile.open(sent[0]) as archive:
        assert archive.getnames() == ["info.log"]
