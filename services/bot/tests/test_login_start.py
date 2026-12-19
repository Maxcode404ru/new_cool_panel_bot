import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, call

import pytest

from handlers import login, start
from middlewares.i18n import get_translations
from services import api
from utils.emoji import e
from utils.helpers import format_ban_message


class _Message:
    def __init__(self, text: str):
        self.text = text
        self.from_user = SimpleNamespace(
            id=123456,
            username="tester",
            first_name="Test",
            last_name="User",
            language_code="en",
        )
        self.answer = AsyncMock()


def _login_message(payload: str) -> _Message:
    return _Message(f"/start {payload}")


def _patch_terms(monkeypatch) -> AsyncMock:
    terms = AsyncMock(side_effect=AssertionError("terms status must not be read"))
    monkeypatch.setattr(api, "get_bot_terms_status", terms)
    monkeypatch.setattr(api, "accept_bot_terms", AsyncMock(side_effect=AssertionError(
        "login must not create a user"
    )))
    return terms


@pytest.mark.parametrize("lang", ["ru", "en"])
@pytest.mark.parametrize(
    ("payload", "expected_code"),
    [
        ("loginAB12CD34", "AB12CD34"),
        ("loginab12cd34", "AB12CD34"),
        ("login", None),
        ("loginAB12CD34X", None),
        ("loginAB12CD3", None),
        ("loginABC-DEFG", None),
        ("login_", None),
        ("login_AB12CD34", None),
        ("login_ab12cd34", None),
        ("login_AB12CD34X", None),
        ("login__AB12CD34", None),
        ("login_ABC-DEFG", None),
        ("LOGINAB12CD34", None),
        ("LOGIN_AB12CD34", None),
        ("LoginAB12CD34", None),
        ("login AB12CD34", None),
        ("loginAB12CD34 ", None),
    ],
)
async def test_start_login_payload_is_confirmed_before_terms(
    monkeypatch, lang, payload, expected_code,
):
    t = get_translations(lang)
    terms = _patch_terms(monkeypatch)
    confirm = AsyncMock(return_value={"status": "confirmed"})
    monkeypatch.setattr(api, "confirm_telegram_login_code", confirm)
    message = _login_message(payload)

    await start.cmd_start(message, t)

    terms.assert_not_awaited()
    if expected_code is None:
        confirm.assert_not_awaited()
        message.answer.assert_awaited_once_with(
            t["login_invalid"].format(e_no=e("error")),
            parse_mode="HTML",
        )
        return

    confirm.assert_awaited_once_with(123456, expected_code)
    message.answer.assert_awaited_once_with(
        t["login_success"].format(e_ok=e("success")),
        parse_mode="HTML",
    )


@pytest.mark.parametrize("payload", ["loginAB12CD34"])
@pytest.mark.parametrize(
    ("result", "locale_key"),
    [
        ({"status": "error", "reason": "code_expired"}, "login_expired"),
        ({"status": "error", "reason": "code_already_used"}, "login_invalid"),
        ({"status": "error", "reason": "code_not_found"}, "login_invalid"),
        ({"status": "error", "reason": "terms_required"}, "login_invalid"),
        ({"status": "error", "reason": "unknown_user"}, "login_unknown_user"),
        ({"status": "error", "reason": "no_username"}, "login_unknown_user"),
        ({"status": "error", "reason": "unexpected_reason"}, "login_invalid"),
        ({"status": "unexpected"}, "login_invalid"),
    ],
)
async def test_start_login_outcomes_match_command_semantics(
    monkeypatch, payload, result, locale_key,
):
    t = get_translations("en")
    _patch_terms(monkeypatch)
    monkeypatch.setattr(api, "confirm_telegram_login_code", AsyncMock(return_value=result))
    message = _login_message(payload)

    await start.cmd_start(message, t)

    message.answer.assert_awaited_once_with(
        t[locale_key].format(e_no=e("error")),
        parse_mode="HTML",
    )


async def test_repeated_login_start_reports_used_after_first_confirmation(monkeypatch):
    t = get_translations("en")
    _patch_terms(monkeypatch)
    confirm = AsyncMock(side_effect=[
        {"status": "confirmed"},
        {"status": "error", "reason": "code_already_used"},
    ])
    monkeypatch.setattr(api, "confirm_telegram_login_code", confirm)
    first = _login_message("loginAB12CD34")
    repeated = _login_message("loginAB12CD34")

    await start.cmd_start(first, t)
    await start.cmd_start(repeated, t)

    assert confirm.await_args_list == [
        call(123456, "AB12CD34"),
        call(123456, "AB12CD34"),
    ]
    first.answer.assert_awaited_once_with(
        t["login_success"].format(e_ok=e("success")),
        parse_mode="HTML",
    )
    repeated.answer.assert_awaited_once_with(
        t["login_invalid"].format(e_no=e("error")),
        parse_mode="HTML",
    )


async def test_start_login_banned_outcome_uses_localized_ban_message(monkeypatch):
    t = get_translations("en")
    _patch_terms(monkeypatch)
    result = {
        "status": "error",
        "reason": "banned",
        "ban_reason": "spam",
        "ban_until": "2027-01-02T03:04:05+00:00",
    }
    monkeypatch.setattr(api, "confirm_telegram_login_code", AsyncMock(return_value=result))
    message = _login_message("loginAB12CD34")

    await start.cmd_start(message, t)

    message.answer.assert_awaited_once_with(format_ban_message(t, result))


async def test_start_login_backend_failure_is_localized(monkeypatch):
    t = get_translations("en")
    _patch_terms(monkeypatch)
    exc = api.ApiHttpError(503, "/api/internal/auth/telegram/login-code/confirm", "service_unavailable")
    monkeypatch.setattr(api, "confirm_telegram_login_code", AsyncMock(side_effect=exc))
    message = _login_message("loginAB12CD34")

    await start.cmd_start(message, t)

    message.answer.assert_awaited_once_with(
        t["error_backend_unavailable"].format(e_warn=e("warning")),
        parse_mode="HTML",
    )


@pytest.mark.parametrize("payload", [None, "ABC234", "c_spring-2026", "topup_250", "pay_3_4"])
async def test_start_without_login_payload_keeps_terms_gate(monkeypatch, payload):
    t = get_translations("en")
    terms = AsyncMock(return_value={
        "user_exists": False,
        "terms_accepted": False,
        "language_code": None,
    })
    gate = AsyncMock()
    monkeypatch.setattr(api, "get_bot_terms_status", terms)
    monkeypatch.setattr(api, "confirm_telegram_login_code", AsyncMock(
        side_effect=AssertionError("ordinary start must not confirm a login code")
    ))
    monkeypatch.setattr(start, "_show_terms_gate", gate)
    monkeypatch.setattr(start, "remember_language", lambda *_: None)
    message = _Message("/start" if payload is None else f"/start {payload}")

    await start.cmd_start(message, t)

    terms.assert_awaited_once_with(123456)
    gate.assert_awaited_once()
    assert gate.await_args.kwargs["is_new_user"] is True


async def test_login_command_keeps_usage_and_confirmation_paths(monkeypatch):
    t = get_translations("en")
    confirm = AsyncMock(return_value={"status": "confirmed"})
    monkeypatch.setattr(api, "confirm_telegram_login_code", confirm)

    malformed = _Message("/login nope")
    await login.cmd_login(malformed, t, SimpleNamespace(args="nope"))
    confirm.assert_not_awaited()
    malformed.answer.assert_awaited_once_with(
        t["login_usage"].format(e_info=e("info")),
        parse_mode="HTML",
    )

    valid = _Message("/login ab12cd34")
    await login.cmd_login(valid, t, SimpleNamespace(args=" ab12cd34 "))
    confirm.assert_awaited_once_with(123456, "AB12CD34")
    valid.answer.assert_awaited_once_with(
        t["login_success"].format(e_ok=e("success")),
        parse_mode="HTML",
    )


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (None, (False, None)),
        ("ABC234", (False, None)),
        ("c_spring", (False, None)),
        ("topup_250", (False, None)),
        ("pay_1_2", (False, None)),
        ("login", (True, None)),
        ("login_", (True, None)),
        ("loginAB12CD34", (True, "AB12CD34")),
        ("loginab12cd34", (True, "AB12CD34")),
        ("login_AB12CD34", (True, None)),
        ("login_ab12cd34", (True, None)),
        ("loginAB12CD34X", (True, None)),
        ("loginAB12CD3", (True, None)),
        ("login_AB12CD34X", (True, None)),
        ("login__AB12CD34", (True, None)),
        ("LOGINAB12CD34", (True, None)),
        ("LOGIN_AB12CD34", (True, None)),
        ("LoginAB12CD34", (True, None)),
        ("loginAB12CD34 ", (True, None)),
        ("login AB12CD34", (True, None)),
    ],
)
def test_parse_start_login_payload(payload, expected):
    assert login.parse_start_login_payload(payload) == expected


@pytest.mark.parametrize("payload", ["loginAB12CD34"])
async def test_login_start_code_never_appears_in_logs(monkeypatch, caplog, payload):
    t = get_translations("en")
    _patch_terms(monkeypatch)
    monkeypatch.setattr(api, "confirm_telegram_login_code", AsyncMock(
        return_value={"status": "confirmed"}
    ))

    with caplog.at_level("INFO"):
        await start.cmd_start(_login_message(payload), t)

    assert "AB12CD34" not in caplog.text


async def test_login_failure_log_does_not_expose_the_code(monkeypatch, caplog):
    t = get_translations("en")
    _patch_terms(monkeypatch)
    exc = RuntimeError("confirmation failed for AB12CD34")
    monkeypatch.setattr(api, "confirm_telegram_login_code", AsyncMock(side_effect=exc))

    with caplog.at_level("INFO"):
        await start.cmd_start(_login_message("loginAB12CD34"), t)

    assert "AB12CD34" not in caplog.text
    assert "RuntimeError" in caplog.text


async def test_login_backend_outage_logs_warning_not_error(monkeypatch, caplog):
    t = get_translations("en")
    _patch_terms(monkeypatch)
    exc = api.ApiHttpError(
        503,
        "/api/internal/auth/telegram/login-code/confirm",
        "service_unavailable",
    )
    monkeypatch.setattr(api, "confirm_telegram_login_code", AsyncMock(side_effect=exc))

    with caplog.at_level(logging.WARNING, logger="handlers.login"):
        await start.cmd_start(_login_message("loginAB12CD34"), t)

    records = [record for record in caplog.records if record.name == "handlers.login"]
    assert [record.levelno for record in records] == [logging.WARNING]
    assert "AB12CD34" not in caplog.text
