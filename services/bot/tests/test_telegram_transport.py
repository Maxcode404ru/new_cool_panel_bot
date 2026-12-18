import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.exceptions import TelegramNetworkError
from aiogram.types import Update

from handlers.stars_flow import send_topup_stars_invoice
from main import _handle_telegram_network_error
from middlewares.i18n import get_translations
from services.telegram_session import ResilientTelegramSession
from utils.emoji import e
from utils.helpers import answer_telegram_unavailable


class _Method:
    __api_method__ = "sendMessage"


class _UnsafeMethod:
    __api_method__ = "sendInvoice"


class _EditMethod:
    __api_method__ = "editMessageText"


class _DeleteMethod:
    __api_method__ = "deleteMessage"


class _CallbackMethod:
    __api_method__ = "answerCallbackQuery"


class _PollingMethod:
    __api_method__ = "getUpdates"


class _Bot:
    pass


def _network_error(method, message: str = "connection reset") -> TelegramNetworkError:
    return TelegramNetworkError(method, message)


async def test_duplicate_safe_method_retries_once(monkeypatch):
    session = ResilientTelegramSession()
    calls = 0

    async def fake_make_request(self, bot, method, timeout=None):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise _network_error(method)
        return "delivered"

    monkeypatch.setattr(AiohttpSession, "make_request", fake_make_request)
    monkeypatch.setattr("services.telegram_session.asyncio.sleep", AsyncMock())

    assert await session.make_request(_Bot(), _Method()) == "delivered"
    assert calls == 2
    await session.close()


@pytest.mark.parametrize(
    "method",
    [_UnsafeMethod(), _EditMethod(), _DeleteMethod(), _CallbackMethod()],
    ids=["sendInvoice", "editMessageText", "deleteMessage", "answerCallbackQuery"],
)
async def test_unsafe_method_is_not_retried(monkeypatch, method):
    session = ResilientTelegramSession()
    calls = 0

    async def fake_make_request(self, bot, request_method, timeout=None):
        nonlocal calls
        calls += 1
        raise _network_error(request_method)

    monkeypatch.setattr(AiohttpSession, "make_request", fake_make_request)

    with pytest.raises(TelegramNetworkError) as raised:
        await session.make_request(_Bot(), method)

    assert calls == 1
    assert raised.value._ttxvpn_telegram_logged is True
    await session.close()


async def test_polling_method_keeps_dispatcher_retry_rules(monkeypatch, caplog):
    session = ResilientTelegramSession()
    calls = 0

    async def fake_make_request(self, bot, method, timeout=None):
        nonlocal calls
        calls += 1
        raise _network_error(method)

    monkeypatch.setattr(AiohttpSession, "make_request", fake_make_request)

    with caplog.at_level(logging.INFO, logger="bot.telegram"):
        with pytest.raises(TelegramNetworkError) as raised:
            await session.make_request(_Bot(), _PollingMethod())

    assert calls == 1
    assert getattr(raised.value, "_ttxvpn_telegram_logged", False) is False
    assert [record for record in caplog.records if record.name == "bot.telegram"] == []
    await session.close()


async def test_final_retry_failure_logs_once_and_marks_exception(monkeypatch, caplog):
    session = ResilientTelegramSession()
    calls = 0

    async def fake_make_request(self, bot, method, timeout=None):
        nonlocal calls
        calls += 1
        raise _network_error(method)

    monkeypatch.setattr(AiohttpSession, "make_request", fake_make_request)
    monkeypatch.setattr("services.telegram_session.asyncio.sleep", AsyncMock())

    with caplog.at_level(logging.INFO, logger="bot.telegram"):
        with pytest.raises(TelegramNetworkError) as raised:
            await session.make_request(_Bot(), _Method())

    records = [record for record in caplog.records if record.name == "bot.telegram"]
    assert [record.levelno for record in records] == [logging.INFO, logging.WARNING]
    assert "sendMessage" in records[-1].message
    assert "TelegramNetworkError" in records[-1].message
    assert raised.value._ttxvpn_telegram_logged is True
    await session.close()


async def test_final_failure_handler_is_bounded_and_does_not_duplicate(caplog):
    exc = _network_error(_Method())
    exc._ttxvpn_telegram_logged = True

    with caplog.at_level(logging.WARNING, logger="main"):
        await _handle_telegram_network_error(
            type("_Event", (), {"exception": exc, "update": Update(update_id=1)})()
        )

    assert [record for record in caplog.records if record.name == "main"] == []


async def test_unlogged_final_failure_handler_reports_method_and_kind(caplog):
    exc = _network_error(_Method(), "ConnectionResetError")

    with caplog.at_level(logging.WARNING, logger="main"):
        await _handle_telegram_network_error(
            type("_Event", (), {"exception": exc, "update": Update(update_id=1)})()
        )

    records = [record for record in caplog.records if record.name == "main"]
    assert len(records) == 1
    assert records[0].levelno == logging.WARNING
    assert "method=_Method" in records[0].message
    assert "error=TelegramNetworkError" in records[0].message
    assert "777" not in records[0].message


async def test_final_invoice_failure_uses_existing_localized_notice():
    message = type("_Message", (), {"answer": AsyncMock()})()
    t = get_translations("en")

    await answer_telegram_unavailable(message, t)

    message.answer.assert_awaited_once_with(
        t["error_backend_unavailable"].format(e_warn=e("warning")),
        parse_mode="HTML",
    )


async def test_stars_topup_invoice_network_failure_sends_notice(monkeypatch):
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=777),
        answer_invoice=AsyncMock(side_effect=TelegramNetworkError(_Method(), "reset")),
        answer=AsyncMock(),
    )
    t = get_translations("en")

    async def reserved(*_args, **_kwargs):
        return {
            "reservation_id": "5a6d22c9-cc6d-49a7-af6f-4dc765ec57f1",
            "stars_amount": 50,
            "amount_rub": "100.00",
            "expires_at": "2099-01-01T00:00:00+00:00",
            "status": "stars_reserved",
        }

    monkeypatch.setattr("handlers.stars_flow.reserve_topup_stars", reserved)

    await send_topup_stars_invoice(message, t, 777, 100, brand_name="Brand")

    message.answer.assert_awaited_once_with(
        t["error_backend_unavailable"].format(e_warn=e("warning")),
        parse_mode="HTML",
    )
