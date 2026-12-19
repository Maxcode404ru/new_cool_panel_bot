import logging

import pytest
from aiogram.exceptions import (
    TelegramConflictError,
    TelegramNetworkError,
    TelegramRetryAfter,
    TelegramServerError,
    TelegramUnauthorizedError,
)
from aiogram.methods import GetUpdates

from main import (
    ResilientDispatcher,
    _POLLING_ALERT_AFTER_SECONDS,
    _POLLING_ALERT_COOLDOWN_SECONDS,
    _POLLING_BACKOFF_CONFIG,
)
from utils import error_log


class _Session:
    timeout = 30


class _Update:
    def __init__(self, update_id: int):
        self.update_id = update_id


class _FakeBot:
    id = 77
    session = _Session()

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = 0

    async def __call__(self, method, **kwargs):
        assert isinstance(method, GetUpdates)
        self.calls += 1
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response


def _telegram_error(error_type, message: str):
    return error_type(GetUpdates(timeout=10), message)


def _polling_records(caplog):
    return [record for record in caplog.records if record.name == "bot.polling"]


@pytest.fixture
def clock(monkeypatch):
    state = {"now": 1000.0}
    monkeypatch.setattr("main.time.monotonic", lambda: state["now"])
    return state


@pytest.fixture
def sleeps(monkeypatch, clock):
    delays = []

    async def fake_sleep(delay):
        delays.append(float(delay))
        clock["now"] += float(delay)

    monkeypatch.setattr("main.asyncio.sleep", fake_sleep)
    return delays


async def test_get_updates_retry_after_is_used_instead_of_generic_backoff(
    sleeps, caplog
):
    retry = TelegramRetryAfter(GetUpdates(timeout=10), "Too Many Requests", retry_after=7)
    bot = _FakeBot(retry, [_Update(1)])

    updates = ResilientDispatcher._listen_updates(bot, polling_timeout=10)
    with caplog.at_level(logging.INFO, logger="bot.polling"):
        update = await updates.__anext__()

    assert update.update_id == 1
    assert sleeps == [7.0]
    assert bot.calls == 2
    assert any("TelegramRetryAfter" in record.message for record in _polling_records(caplog))
    assert all(record.levelno == logging.INFO for record in _polling_records(caplog))
    await updates.aclose()


@pytest.mark.parametrize(
    "errors",
    [
        [_telegram_error(TelegramNetworkError, "ClientConnectorDNSError")],
        [_telegram_error(TelegramNetworkError, "Request timeout error")],
        [_telegram_error(TelegramServerError, "Bad Gateway")],
    ],
)
async def test_transient_polling_failures_use_bounded_backoff(
    sleeps, caplog, errors
):
    bot = _FakeBot(*errors, [_Update(1)])

    updates = ResilientDispatcher._listen_updates(bot, polling_timeout=10)
    with caplog.at_level(logging.INFO, logger="bot.polling"):
        update = await updates.__anext__()

    assert update.update_id == 1
    assert sleeps == [1.0]
    assert _POLLING_BACKOFF_CONFIG.max_delay == 60.0
    assert all(record.levelno == logging.INFO for record in _polling_records(caplog))
    assert "Retrying Telegram polling" not in caplog.text
    await updates.aclose()


async def test_short_polling_failures_do_not_enter_error_reports(sleeps):
    error_log._buffer.clear()
    error_log._warning_buffer.clear()
    reporter = error_log.ErrorReporter()
    reporter.start()
    try:
        bot = _FakeBot(
            _telegram_error(TelegramServerError, "Bad Gateway"),
            [_Update(1)],
        )
        updates = ResilientDispatcher._listen_updates(bot, polling_timeout=10)
        await updates.__anext__()
        assert error_log._buffer.snapshot() == ([], 0)
        assert error_log._warning_buffer.snapshot() == ([], 0)
        await updates.aclose()
    finally:
        reporter.stop()
        error_log._buffer.clear()
        error_log._warning_buffer.clear()


async def test_sustained_polling_failure_enters_one_error_report(sleeps):
    error_log._buffer.clear()
    error_log._warning_buffer.clear()
    reporter = error_log.ErrorReporter()
    reporter.start()
    try:
        errors = [
            _telegram_error(TelegramServerError, "Bad Gateway")
            for _ in range(11)
        ]
        bot = _FakeBot(*errors, [_Update(1)])
        updates = ResilientDispatcher._listen_updates(bot, polling_timeout=10)
        await updates.__anext__()

        items, dropped = error_log._buffer.snapshot()
        assert dropped == 0
        assert len(items) == 1
        assert "Telegram polling unavailable" in items[0].text
        assert error_log._warning_buffer.snapshot() == ([], 0)
        await updates.aclose()
    finally:
        reporter.stop()
        error_log._buffer.clear()
        error_log._warning_buffer.clear()


async def test_repeated_polling_failures_stop_at_backoff_limit_without_alert(
    sleeps, caplog
):
    errors = [
        _telegram_error(TelegramNetworkError, "temporary failure")
        for _ in range(8)
    ]
    bot = _FakeBot(*errors, [_Update(1)])

    updates = ResilientDispatcher._listen_updates(bot, polling_timeout=10)
    with caplog.at_level(logging.INFO, logger="bot.polling"):
        await updates.__anext__()

    assert sleeps == [1.0, 2.0, 4.0, 8.0, 16.0, 32.0, 60.0, 60.0]
    assert all(record.levelno == logging.INFO for record in _polling_records(caplog))
    assert "unavailable" not in caplog.text
    await updates.aclose()


async def test_sustained_outage_emits_one_error_after_threshold(sleeps, caplog):
    errors = [
        _telegram_error(TelegramServerError, "Bad Gateway")
        for _ in range(11)
    ]
    bot = _FakeBot(*errors, [_Update(1)])

    updates = ResilientDispatcher._listen_updates(bot, polling_timeout=10)
    with caplog.at_level(logging.INFO, logger="bot.polling"):
        await updates.__anext__()

    alerts = [
        record for record in _polling_records(caplog)
        if record.levelno == logging.ERROR
    ]
    assert _POLLING_ALERT_AFTER_SECONDS == 300.0
    assert _POLLING_ALERT_COOLDOWN_SECONDS == 900.0
    assert len(alerts) == 1
    assert "Telegram polling unavailable" in alerts[0].message
    assert "bot=@" in alerts[0].message
    assert len(sleeps) == 11
    await updates.aclose()


async def test_sustained_outage_alert_respects_cooldown(
    sleeps, caplog, monkeypatch
):
    monkeypatch.setattr("main._POLLING_ALERT_COOLDOWN_SECONDS", 120.0)
    errors = [
        _telegram_error(TelegramNetworkError, "temporary failure")
        for _ in range(13)
    ]
    bot = _FakeBot(*errors, [_Update(1)])

    updates = ResilientDispatcher._listen_updates(bot, polling_timeout=10)
    with caplog.at_level(logging.INFO, logger="bot.polling"):
        await updates.__anext__()

    alerts = [
        record for record in _polling_records(caplog)
        if record.levelno == logging.ERROR
    ]
    assert len(alerts) == 2
    await updates.aclose()


async def test_recovery_resets_outage_but_retains_alert_cooldown(sleeps, caplog):
    errors = [
        _telegram_error(TelegramNetworkError, "temporary failure")
        for _ in range(16)
    ]
    bot = _FakeBot(
        *errors[:11],
        [_Update(1)],
        *errors[11:],
        [_Update(2)],
    )

    updates = ResilientDispatcher._listen_updates(bot, polling_timeout=10)
    with caplog.at_level(logging.INFO, logger="bot.polling"):
        first = await updates.__anext__()
        second = await updates.__anext__()

    assert (first.update_id, second.update_id) == (1, 2)
    alerts = [
        record for record in _polling_records(caplog)
        if record.levelno == logging.ERROR
    ]
    assert len(alerts) == 1
    assert "Telegram polling restored" in caplog.text
    await updates.aclose()


async def test_long_retry_after_alerts_immediately(sleeps, caplog):
    retry = TelegramRetryAfter(
        GetUpdates(timeout=10), "Too Many Requests", retry_after=600
    )
    bot = _FakeBot(retry, [_Update(1)])

    updates = ResilientDispatcher._listen_updates(bot, polling_timeout=10)
    with caplog.at_level(logging.INFO, logger="bot.polling"):
        await updates.__anext__()

    alerts = [
        record for record in _polling_records(caplog)
        if record.levelno == logging.ERROR
    ]
    assert sleeps == [600.0]
    assert len(alerts) == 1
    assert "next_retry=600.0s" in alerts[0].message
    await updates.aclose()


async def test_duplicate_poller_conflict_stops_current_listener(caplog, monkeypatch):
    flushes = []

    async def fake_flush():
        flushes.append(True)
        return True

    monkeypatch.setattr("main.error_reporter.flush_once", fake_flush)
    conflict = TelegramConflictError(
        GetUpdates(timeout=10),
        "Conflict: terminated by other getUpdates request",
    )
    bot = _FakeBot(conflict)
    updates = ResilientDispatcher._listen_updates(bot, polling_timeout=10)

    with caplog.at_level(logging.CRITICAL, logger="bot.polling"), pytest.raises(TelegramConflictError):
        await updates.__anext__()

    assert "already polling" in caplog.text
    assert flushes == [True]


async def test_non_retryable_api_error_stops_current_listener(caplog, monkeypatch):
    flushes = []

    async def fake_flush():
        flushes.append(True)
        return True

    monkeypatch.setattr("main.error_reporter.flush_once", fake_flush)
    error = TelegramUnauthorizedError(GetUpdates(timeout=10), "Unauthorized")
    bot = _FakeBot(error)
    updates = ResilientDispatcher._listen_updates(bot, polling_timeout=10)

    with caplog.at_level(logging.CRITICAL, logger="bot.polling"), pytest.raises(TelegramUnauthorizedError):
        await updates.__anext__()

    assert "non-retryable API error" in caplog.text
    assert "TelegramUnauthorizedError" in caplog.text
    assert flushes == [True]


async def test_unexpected_polling_errors_are_throttled(sleeps, caplog):
    bot = _FakeBot(
        RuntimeError("unexpected"),
        RuntimeError("unexpected"),
        [_Update(1)],
    )
    updates = ResilientDispatcher._listen_updates(bot, polling_timeout=10)

    with caplog.at_level(logging.INFO, logger="bot.polling"):
        await updates.__anext__()

    records = _polling_records(caplog)
    alerts = [record for record in records if record.levelno == logging.ERROR]
    infos = [record for record in records if record.levelno == logging.INFO]
    assert len(alerts) == 1
    assert "Unexpected Telegram polling error" in alerts[0].message
    assert any("Unexpected Telegram polling error" in record.message for record in infos)
    assert sleeps == [1.0, 2.0]
    await updates.aclose()
