import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

from handlers import promo
from middlewares.i18n import get_translations
from services.api import ApiHttpError

USER = {"telegram_id": 777, "subscription_status": "active"}

GIFT = {
    "code": "GIFT-AB12CD34EF56GH",
    "plan_id": 2,
    "plan_name": "PLUS",
    "plan_name_ru": "ПЛЮС",
    "plan_name_en": "PLUS",
    "duration_days": 30,
    "device_addon_quantity": 1,
}

CHANGE = {
    "mode": "switch",
    "current_plan_name": "BASE",
    "current_plan_expires_at": "2026-12-10T12:00:00+00:00",
    "new_plan_name": "PLUS",
    "new_expires_at": "2027-01-09T12:00:00+00:00",
    "converted_days": 3,
    "duration_days": 30,
    "device_addon_quantity": 1,
    "resulting_device_addon_count": 2,
}

CONFIRMATION = {
    "status": "confirmation_required",
    "promo_type": "gift",
    "gift": GIFT,
    "change": CHANGE,
}

SUCCESS = {
    "status": "success",
    "promo_type": "gift",
    "gift": GIFT,
    "change": {**CHANGE, "new_expires_at": "2027-01-09T12:00:00+00:00"},
}


def _state() -> FSMContext:
    return FSMContext(
        storage=MemoryStorage(),
        key=StorageKey(bot_id=1, chat_id=777, user_id=777),
    )


def _call(data: str):
    return SimpleNamespace(
        data=data,
        from_user=SimpleNamespace(id=777),
        message=SimpleNamespace(edit_text=AsyncMock()),
        answer=AsyncMock(),
    )


async def _allow(*args, **kwargs):
    return True


def test_gift_confirmation_renders_change_summary_and_confirm_button():
    t = get_translations("ru")

    text, keyboard = promo._promo_result(CONFIRMATION, t, "ru")

    assert "Активация подарка" in text
    assert "BASE" in text
    assert "ПЛЮС" in text
    assert "09.01.2027" in text
    assert "+3 дн." in text
    assert "Дополнительные устройства" in text
    assert "подарок активируется только после подтверждения" in text.lower()
    assert keyboard.inline_keyboard[0][0].callback_data == "promo:confirm:GIFT-AB12CD34EF56GH"


def test_gift_success_renders_activated_plan_and_expiry():
    t = get_translations("en")

    text, keyboard = promo._promo_result(SUCCESS, t, "en")

    assert keyboard is None
    assert "Gift activated" in text
    assert "PLUS" in text
    assert "09.01.2027" in text


def test_gift_confirmation_rejects_a_code_too_long_for_callback_data():
    result = {
        **CONFIRMATION,
        "gift": {**GIFT, "code": "GIFT-" + "A" * 50},
    }
    t = get_translations("ru")

    text, keyboard = promo._promo_result(result, t, "ru")

    assert "Активация подарка" not in text
    assert keyboard.inline_keyboard[0][0].callback_data == "menu:promo"


def test_gift_ineligible_reasons_have_specific_messages():
    t = get_translations("ru")

    messages = {}
    for reason in ("already_used", "activation_in_progress", "revoked"):
        text, keyboard = promo._promo_result(
            {"status": "ineligible", "promo_type": "gift", "reason": reason},
            t,
            "ru",
        )
        assert keyboard is not None
        messages[reason] = text

    assert len(set(messages.values())) == 3
    assert "другим пользователем" in messages["already_used"]
    assert "уже выполняется" in messages["activation_in_progress"]
    assert "возвращена" in messages["revoked"]


def test_gift_statuses_are_not_logged_as_unknown_promo_types(caplog):
    t = get_translations("ru")

    with caplog.at_level(logging.ERROR, logger="handlers.promo"):
        promo._promo_result(CONFIRMATION, t, "ru")
        promo._promo_result(SUCCESS, t, "ru")

    assert "unknown promo_type" not in caplog.text


async def test_promo_first_response_does_not_apply_gift(monkeypatch):
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=777),
        answer=AsyncMock(),
    )
    monkeypatch.setattr(promo, "get_user_or_error_message", AsyncMock(return_value=USER))
    monkeypatch.setattr(promo, "maintenance_guard", _allow)
    apply_promo = AsyncMock(return_value=CONFIRMATION)
    monkeypatch.setattr(promo.api, "apply_promo", apply_promo)
    t = get_translations("ru")

    await promo._activate_promo_code(message, "GIFT-AB12CD34EF56GH", t, "ru")

    apply_promo.assert_awaited_once_with(777, "GIFT-AB12CD34EF56GH", confirm=False)
    keyboard = message.answer.await_args.kwargs["reply_markup"]
    assert keyboard.inline_keyboard[0][0].callback_data == "promo:confirm:GIFT-AB12CD34EF56GH"


async def test_confirm_button_retries_with_confirm_true(monkeypatch):
    call = _call("promo:confirm:GIFT-AB12CD34EF56GH")
    monkeypatch.setattr(promo, "get_user_or_error", AsyncMock(return_value=USER))
    monkeypatch.setattr(promo, "maintenance_guard", _allow)
    apply_promo = AsyncMock(return_value=SUCCESS)
    monkeypatch.setattr(promo.api, "apply_promo", apply_promo)
    t = get_translations("ru")

    await promo.cb_promo_confirm(call, _state(), t, "ru")

    apply_promo.assert_awaited_once_with(777, "GIFT-AB12CD34EF56GH", confirm=True)
    text = call.message.edit_text.call_args.args[0]
    assert "Подарок активирован" in text
    assert call.message.edit_text.call_args.kwargs["reply_markup"] is None
    call.answer.assert_awaited_once()


async def test_confirm_button_rejects_malformed_code(monkeypatch):
    call = _call("promo:confirm:BAD CODE")
    apply_promo = AsyncMock()
    monkeypatch.setattr(promo.api, "apply_promo", apply_promo)
    t = get_translations("ru")

    await promo.cb_promo_confirm(call, _state(), t, "ru")

    apply_promo.assert_not_awaited()
    assert call.answer.await_args.kwargs["show_alert"] is True


def test_gift_confirmation_without_period_renders_saved_duration_and_devices():
    """A retired catalog period leaves period_id null; the saved duration and
    purchased devices still have to be shown."""
    t = get_translations("ru")
    result = {
        **CONFIRMATION,
        "gift": {**GIFT, "period_id": None, "device_addon_quantity": 2},
        "change": {**CHANGE, "duration_days": None, "device_addon_quantity": None},
    }

    text, keyboard = promo._promo_result(result, t, "ru")

    assert "30 дн." in text
    assert "Дополнительные устройства: <b>2</b>" in text
    assert keyboard.inline_keyboard[0][0].callback_data == "promo:confirm:GIFT-AB12CD34EF56GH"


def test_gift_success_shows_devices_from_gift_when_change_omits_them():
    t = get_translations("en")
    result = {
        **SUCCESS,
        "gift": {**GIFT, "period_id": None, "device_addon_quantity": 3},
        "change": {**CHANGE, "device_addon_quantity": None},
    }

    text, _ = promo._promo_result(result, t, "en")

    assert "Additional devices: <b>3</b>" in text


def test_gift_review_required_is_support_notice_not_success():
    t = get_translations("ru")

    text = promo._promo_error_text(
        ApiHttpError(503, "/api/promo/apply", "gift_review_required"), t,
    )

    assert "проверки поддержкой" in text
    assert "активирован" in text
    assert "не отменён" in text


def test_account_changed_retry_is_retry_notice_not_success():
    t = get_translations("ru")

    text = promo._promo_error_text(
        ApiHttpError(409, "/api/promo/apply", "account_changed_retry"), t,
    )

    assert "Повторите попытку" in text
    assert "Подарок активирован" not in text
