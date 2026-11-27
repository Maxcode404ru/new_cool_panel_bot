import logging

import pytest
from aiogram.exceptions import (
    TelegramConflictError,
    TelegramNetworkError,
    TelegramRetryAfter,
    TelegramServerError,
)
from aiogram.methods import GetUpdates

from main import ResilientDispatcher, _POLLING_BACKOFF_CONFIG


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


async def test_get_updates_retry_after_is_used_instead_of_generic_backoff(monkeypatch):
    delays = []

    async def fake_sleep(delay):
        delays.append(delay)

    monkeypatch.setattr("main.asyncio.sleep", fake_sleep)
    retry = TelegramRetryAfter(GetUpdates(timeout=10), "Too Many Requests", retry_after=7)
    bot = _FakeBot(retry, [_Update(1)])

    updates = ResilientDispatcher._listen_updates(bot, polling_timeout=10)
    update = await updates.__anext__()

    assert update.update_id == 1
    assert delays == [7.0]
    assert bot.calls == 2
    await updates.aclose()


@pytest.mark.parametrize(
    "errors",
    [
        [_telegram_error(TelegramNetworkError, "ClientConnectorDNSError")],
        [_telegram_error(TelegramNetworkError, "Request timeout error")],
        [_telegram_error(TelegramServerError, "Bad Gateway")],
    ],
)
async def test_transient_polling_failures_use_bounded_backoff(monkeypatch, errors):
    delays = []

    async def fake_sleep(delay):
        delays.append(delay)

    monkeypatch.setattr("main.asyncio.sleep", fake_sleep)
    bot = _FakeBot(*errors, [_Update(1)])

    updates = ResilientDispatcher._listen_updates(bot, polling_timeout=10)
    update = await updates.__anext__()

    assert update.update_id == 1
    assert delays == [1.0]
    assert _POLLING_BACKOFF_CONFIG.max_delay == 60.0
    await updates.aclose()


async def test_repeated_polling_failures_stop_at_backoff_limit(monkeypatch):
    delays = []
    errors = [
        _telegram_error(TelegramNetworkError, "temporary failure")
        for _ in range(8)
    ]

    async def fake_sleep(delay):
        delays.append(delay)

    monkeypatch.setattr("main.asyncio.sleep", fake_sleep)
    bot = _FakeBot(*errors, [_Update(1)])

    updates = ResilientDispatcher._listen_updates(bot, polling_timeout=10)
    await updates.__anext__()

    assert delays == [1.0, 2.0, 4.0, 8.0, 16.0, 32.0, 60.0, 60.0]
    await updates.aclose()


async def test_duplicate_poller_conflict_stops_current_listener(caplog):
    conflict = TelegramConflictError(
        GetUpdates(timeout=10),
        "Conflict: terminated by other getUpdates request",
    )
    bot = _FakeBot(conflict)
    updates = ResilientDispatcher._listen_updates(bot, polling_timeout=10)

    with caplog.at_level(logging.CRITICAL, logger="main"), pytest.raises(TelegramConflictError):
        await updates.__anext__()

    assert "already polling" in caplog.text
