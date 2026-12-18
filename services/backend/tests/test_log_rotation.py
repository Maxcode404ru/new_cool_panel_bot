import gzip
import logging
import tarfile
from datetime import datetime, timezone
from logging.handlers import WatchedFileHandler
from types import SimpleNamespace

import pytest

from app import logging_setup
from app.services import telegram_notify
from app.tasks import log_rotation

NOW = datetime(2026, 10, 11, 0, 0, 5, tzinfo=timezone.utc)
CLOSED_DAY = "2026-10-10"


@pytest.fixture(autouse=True)
def _no_rotation_grace(monkeypatch):
    monkeypatch.setattr(log_rotation, "ROTATION_GRACE_SECONDS", 0)


def _settings(tmp_path, **overrides) -> SimpleNamespace:
    values = dict(
        log_rotation_enabled=True,
        log_rotation_time="00:00",
        log_rotation_keep_days=3,
        log_rotation_compress=True,
        log_rotation_send_telegram=True,
        log_rotation_chat_id="-1001",
        log_dir=str(tmp_path / "logs"),
        log_backup_dir=str(tmp_path / "archive"),
        log_info_file="info.log",
        log_warning_file="warning.log",
        log_error_file="error.log",
        log_payment_file="payment.log",
        log_frontend_file="frontend.log",
        log_bot_file="bot.log",
        s3_backup_enabled=False,
        s3_backup_bucket="",
    )
    values.update(overrides)
    (tmp_path / "logs").mkdir(exist_ok=True)
    return SimpleNamespace(**values)


def _process_logger(name: str, path) -> tuple[logging.Logger, WatchedFileHandler]:
    logger = logging.getLogger(f"test.log_rotation.{name}")
    logger.propagate = False
    logger.setLevel(logging.INFO)
    handler = logging_setup._make_handler(str(path), logging_setup._LevelFilter(logging.INFO, logging.WARNING))
    logger.addHandler(handler)
    return logger, handler


class _FrozenClock:
    @staticmethod
    def now(tz=None) -> datetime:
        return NOW


def _read_gz(path) -> str:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return handle.read()


async def test_rotation_keeps_lines_from_every_process(tmp_path):
    config = _settings(tmp_path, log_rotation_send_telegram=False)
    info_path = tmp_path / "logs" / "info.log"
    backend, backend_handler = _process_logger("backend", info_path)
    scheduler, scheduler_handler = _process_logger("scheduler", info_path)
    try:
        backend.info("backend before")
        scheduler.info("scheduler before")

        label, rotated = log_rotation.rotate_log_files(config, now=NOW)
        log_rotation.archive_rotated_files(config, label, rotated)

        backend.info("backend after")
        scheduler.info("scheduler after")
    finally:
        for logger, handler in ((backend, backend_handler), (scheduler, scheduler_handler)):
            logger.removeHandler(handler)
            handler.close()

    assert label == CLOSED_DAY
    archived = _read_gz(tmp_path / "archive" / f"info.log.{CLOSED_DAY}.gz")
    assert "backend before" in archived and "scheduler before" in archived
    assert "after" not in archived
    current = info_path.read_text(encoding="utf-8")
    assert "backend after" in current and "scheduler after" in current
    assert not (tmp_path / "logs" / f"info.log.{CLOSED_DAY}").exists()


async def test_rotation_is_idempotent_within_the_same_day(tmp_path):
    config = _settings(tmp_path)
    info_path = tmp_path / "logs" / "info.log"
    info_path.write_text("closed day\n", encoding="utf-8")

    label, rotated = log_rotation.rotate_log_files(config, now=NOW)
    log_rotation.archive_rotated_files(config, label, rotated)
    info_path.write_text("new day\n", encoding="utf-8")

    label, rotated = log_rotation.rotate_log_files(config, now=NOW)

    assert rotated == []
    assert info_path.read_text(encoding="utf-8") == "new day\n"
    assert _read_gz(tmp_path / "archive" / f"info.log.{CLOSED_DAY}.gz") == "closed day\n"


async def test_rotation_finishes_a_rename_left_by_an_interrupted_run(tmp_path):
    config = _settings(tmp_path)
    logs = tmp_path / "logs"
    (logs / f"warning.log.{CLOSED_DAY}").write_text("left behind\n", encoding="utf-8")
    (logs / "warning.log").write_text("new day\n", encoding="utf-8")

    label, rotated = log_rotation.rotate_log_files(config, now=NOW)
    log_rotation.archive_rotated_files(config, label, rotated)

    assert _read_gz(tmp_path / "archive" / f"warning.log.{CLOSED_DAY}.gz") == "left behind\n"
    assert (logs / "warning.log").read_text(encoding="utf-8") == "new day\n"


async def test_prune_removes_only_archives_older_than_retention(tmp_path):
    config = _settings(tmp_path, log_rotation_keep_days=2)
    archive = tmp_path / "archive"
    archive.mkdir()
    old = [
        archive / "info.log.2026-10-08.gz",
        archive / "warning.log.2026-10-07.gz.gz",
        archive / "logs_2026-10-08.tar.gz",
        archive / "logs_011500_08102026.tar.gz",
    ]
    kept = [
        archive / "info.log.2026-10-09.gz",
        archive / "info.log.2026-10-10.gz",
        archive / "logs_2026-10-10.tar.gz",
        archive / "notes.txt",
        archive / "logs_011500_09102026.tar.gz",
        archive / "logs_011500_99999999.tar.gz",
    ]
    for path in old + kept:
        path.write_bytes(b"x")

    removed = log_rotation.prune_old_archives(config, now=NOW)

    assert sorted(removed) == sorted(old)
    assert all(path.exists() for path in kept)


async def test_prune_preserves_old_archives_with_unlimited_or_invalid_retention(tmp_path):
    archive = tmp_path / "archive"
    archive.mkdir()
    old = archive / "logs_2026-10-01.tar.gz"
    old.write_bytes(b"old")
    for keep_days in (0, -1):
        config = _settings(tmp_path, log_rotation_keep_days=keep_days)
        assert log_rotation.prune_old_archives(config, now=NOW) == []
        assert old.exists()


async def test_run_log_rotation_sends_the_closed_day_bundle(tmp_path, monkeypatch):
    config = _settings(tmp_path)
    logs = tmp_path / "logs"
    (logs / "info.log").write_text("info of the closed day\n", encoding="utf-8")
    (logs / "error.log").write_text("error of the closed day\n", encoding="utf-8")
    monkeypatch.setattr(log_rotation, "datetime", _FrozenClock)
    sent = []

    async def fake_send(raw_target, caption, path):
        sent.append((raw_target, path))
        return True

    monkeypatch.setattr(telegram_notify, "send_file_to_chat", fake_send)

    await log_rotation.run_log_rotation(config)

    assert len(sent) == 1
    target, bundle = sent[0]
    assert target == "-1001"
    assert bundle.name == f"logs_backend_{CLOSED_DAY}.tar.gz"
    with tarfile.open(bundle) as archive:
        assert sorted(archive.getnames()) == ["error.log", "info.log"]
        info = archive.extractfile("info.log").read().decode()
    assert info == "info of the closed day\n"
    assert _read_gz(tmp_path / "archive" / f"info.log.{CLOSED_DAY}.gz") == "info of the closed day\n"


async def test_run_log_rotation_without_telegram_builds_no_bundle(tmp_path, monkeypatch):
    config = _settings(tmp_path, log_rotation_send_telegram=False)
    (tmp_path / "logs" / "info.log").write_text("line\n", encoding="utf-8")
    monkeypatch.setattr(log_rotation, "datetime", _FrozenClock)

    async def fail_send(*args, **kwargs):
        raise AssertionError("bundle must not be sent")

    monkeypatch.setattr(telegram_notify, "send_file_to_chat", fail_send)

    await log_rotation.run_log_rotation(config)

    assert not list((tmp_path / "archive").glob("logs_*.tar.gz"))
    assert (tmp_path / "archive" / f"info.log.{CLOSED_DAY}.gz").exists()


async def test_run_log_rotation_sends_a_separate_bundle_per_service(tmp_path, monkeypatch):
    config = _settings(tmp_path)
    logs = tmp_path / "logs"
    (logs / "info.log").write_text("backend line\n", encoding="utf-8")
    (logs / "frontend.log").write_text("service=frontend | level=ERROR | frontend line\n", encoding="utf-8")
    (logs / "bot.log").write_text("service=bot | level=ERROR | bot line\n", encoding="utf-8")
    monkeypatch.setattr(log_rotation, "datetime", _FrozenClock)
    sent = []

    async def fake_send(raw_target, caption, path):
        sent.append(path.name)
        return True

    monkeypatch.setattr(telegram_notify, "send_file_to_chat", fake_send)

    await log_rotation.run_log_rotation(config)

    assert sorted(sent) == sorted([
        f"logs_backend_{CLOSED_DAY}.tar.gz",
        f"logs_frontend_{CLOSED_DAY}.tar.gz",
        f"logs_bot_{CLOSED_DAY}.tar.gz",
    ])
    with tarfile.open(tmp_path / "archive" / f"logs_frontend_{CLOSED_DAY}.tar.gz") as archive:
        assert archive.getnames() == ["frontend.log"]


def test_remote_service_logs_include_the_service_name(tmp_path):
    config = _settings(tmp_path)
    logging_setup.write_service_log(config, "frontend", "WARNING", ["warning line"])
    body = (tmp_path / "logs" / "frontend.log").read_text(encoding="utf-8")
    assert " | WARNING | frontend | remote | - | warning line\n" in body


def test_remote_service_logs_include_the_error_number(tmp_path):
    config = _settings(tmp_path)
    logging_setup.write_service_log(config, "bot", "ERROR", ["request failed: remnawave_unavailable"])
    body = (tmp_path / "logs" / "bot.log").read_text(encoding="utf-8")
    assert " | ERROR | bot | remote | E3001 | request failed: remnawave_unavailable\n" in body


def test_file_handlers_never_rotate_by_themselves(tmp_path):
    config = _settings(tmp_path)
    root = logging.getLogger()
    before = list(root.handlers)
    try:
        logging_setup.setup_file_logging(config)
        added = [handler for handler in root.handlers if handler not in before]
    finally:
        for handler in root.handlers[:]:
            if handler not in before:
                root.removeHandler(handler)
                handler.close()

    assert len(added) == 4
    assert all(type(handler) is WatchedFileHandler for handler in added)


def test_rotation_time_parser_defaults_to_midnight():
    assert logging_setup.parse_rotation_time("03:30").hour == 3
    assert logging_setup.parse_rotation_time("midnight") == datetime.min.time()


async def test_rotation_picks_up_orphaned_dated_files_from_older_days(tmp_path):
    config = _settings(tmp_path)
    logs = tmp_path / "logs"
    (logs / "info.log.2026-10-08").write_text("orphan one\n", encoding="utf-8")
    (logs / "info.log.2026-10-09").write_text("orphan two\n", encoding="utf-8")
    (logs / "info.log").write_text("closed day\n", encoding="utf-8")

    label, rotated = log_rotation.rotate_log_files(config, now=NOW)
    log_rotation.archive_rotated_files(config, label, rotated)

    assert sorted(path.name for path in rotated) == [
        "info.log.2026-10-08",
        "info.log.2026-10-09",
        f"info.log.{CLOSED_DAY}",
    ]
    assert _read_gz(tmp_path / "archive" / "info.log.2026-10-08.gz") == "orphan one\n"
    assert _read_gz(tmp_path / "archive" / "info.log.2026-10-09.gz") == "orphan two\n"
    assert not (logs / "info.log.2026-10-08").exists()
    assert not (logs / "info.log.2026-10-09").exists()


async def test_rotation_ignores_dated_files_from_the_future_and_unknown_names(tmp_path):
    config = _settings(tmp_path)
    logs = tmp_path / "logs"
    (logs / "info.log.2026-10-12").write_text("future\n", encoding="utf-8")
    (logs / "notes.log.2026-10-09").write_text("unknown base\n", encoding="utf-8")

    label, rotated = log_rotation.rotate_log_files(config, now=NOW)

    assert rotated == []
    assert (logs / "info.log.2026-10-12").exists()
    assert (logs / "notes.log.2026-10-09").exists()


async def test_prune_removes_old_dated_files_from_the_log_dir(tmp_path):
    config = _settings(tmp_path, log_rotation_keep_days=2)
    logs = tmp_path / "logs"
    old = logs / "info.log.2026-10-07"
    kept = logs / "info.log.2026-10-09"
    old.write_text("old\n", encoding="utf-8")
    kept.write_text("kept\n", encoding="utf-8")
    (logs / "info.log").write_text("active\n", encoding="utf-8")

    removed = log_rotation.prune_old_archives(config, now=NOW)

    assert removed == [old]
    assert not old.exists()
    assert kept.exists()
    assert (logs / "info.log").exists()


async def test_archive_step_keeps_going_when_one_file_fails(tmp_path, monkeypatch):
    config = _settings(tmp_path)
    logs = tmp_path / "logs"
    (logs / f"info.log.{CLOSED_DAY}").write_text("good\n", encoding="utf-8")
    (logs / f"error.log.{CLOSED_DAY}").write_text("locked\n", encoding="utf-8")

    real_open = open

    def _fail_error_log(path, *args, **kwargs):
        if str(path).endswith(f"error.log.{CLOSED_DAY}"):
            raise OSError("permission denied")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr("builtins.open", _fail_error_log)

    label, rotated = log_rotation.rotate_log_files(config, now=NOW)
    log_rotation.archive_rotated_files(config, label, rotated)

    assert _read_gz(tmp_path / "archive" / f"info.log.{CLOSED_DAY}.gz") == "good\n"
    assert (logs / f"error.log.{CLOSED_DAY}").exists()


async def test_bundles_are_built_per_actual_day(tmp_path, monkeypatch):
    config = _settings(tmp_path)
    logs = tmp_path / "logs"
    (tmp_path / "archive").mkdir(exist_ok=True)
    (logs / f"info.log.{CLOSED_DAY}").write_text("yesterday\n", encoding="utf-8")
    (logs / "info.log.2026-10-08").write_text("older day\n", encoding="utf-8")
    monkeypatch.setattr(log_rotation, "datetime", _FrozenClock)

    bundles = log_rotation.build_service_bundles(
        config, CLOSED_DAY, list(logs.iterdir())
    )

    assert sorted(path.name for _, path in bundles) == [
        "logs_backend_2026-10-08.tar.gz",
        f"logs_backend_{CLOSED_DAY}.tar.gz",
    ]


def test_retry_bundle_keeps_the_original_and_obeys_retention(tmp_path):
    config = _settings(tmp_path, log_rotation_keep_days=2)
    logs = tmp_path / "logs"
    (tmp_path / "archive").mkdir(exist_ok=True)
    day = "2026-10-06"
    info = logs / f"info.log.{day}"
    error = logs / f"error.log.{day}"
    info.write_text("info\n", encoding="utf-8")
    error.write_text("error\n", encoding="utf-8")

    [(_, original)] = log_rotation.build_service_bundles(config, day, [info, error])
    saved = original.read_bytes()
    [(_, retry)] = log_rotation.build_service_bundles(config, day, [error])

    assert original.read_bytes() == saved
    assert retry.name.startswith(f"logs_backend_{day}_retry_")
    with tarfile.open(retry) as bundle:
        assert bundle.getnames() == ["error.log"]
    assert {original, retry}.issubset(log_rotation.prune_old_archives(config, now=NOW))
