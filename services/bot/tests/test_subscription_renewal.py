from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

from handlers import menu
from middlewares.i18n import get_translations


USER = {
    "telegram_id": 777,
    "first_name": "Ann",
    "balance": "500.00",
    "subscription_status": "active",
    "subscription_expires_at": "2026-12-01T00:00:00Z",
    "current_plan_name": "STANDARD",
    "current_plan_display_name": "PLUS",
    "created_at": "2026-01-01T00:00:00Z",
}

PLAN = {
    "id": 1,
    "name": "STANDARD",
    "display_name": "PLUS",
    "price": "100.00",
    "traffic_limit_bytes": None,
    "device_limit": 5,
    "periods": [
        {"id": 11, "duration_days": 30, "price": "100.00"},
        {"id": 12, "duration_days": 90, "price": "270.00"},
    ],
}

SINGLE_PERIOD_PLAN = {
    **PLAN,
    "periods": [{"id": 11, "duration_days": 30, "price": "100.00"}],
}

QUOTE = {
    "total": "125.00",
    "plan_price": "100.00",
    "auto_renew_addon_price": "25.00",
    "switch_addon_surcharge": "0",
    "converted_days": 0,
}

METHODS = [{
    "provider": "platega",
    "method_key": "sbp",
    "min_amount_rub": 100,
    "display_name_ru": "СБП",
    "display_name_en": "SBP",
}]


def _state() -> FSMContext:
    return FSMContext(
        storage=MemoryStorage(),
        key=StorageKey(bot_id=1, chat_id=777, user_id=777),
    )


@pytest.fixture
def renewal_flow(monkeypatch):
    monkeypatch.setattr(menu, "get_user_or_error", AsyncMock(return_value=USER))
    monkeypatch.setattr(menu, "maintenance_guard", AsyncMock(return_value=True))
    monkeypatch.setattr(
        menu.api, "get_system_status", AsyncMock(return_value={"remnawave_online": True})
    )
    monkeypatch.setattr(menu.api, "get_plans", AsyncMock(return_value=[PLAN]))
    monkeypatch.setattr(menu.api, "quote_subscription", AsyncMock(return_value=QUOTE))
    monkeypatch.setattr(menu.api, "get_payment_methods", AsyncMock(return_value=METHODS))
    state = _state()
    call = SimpleNamespace(
        data="menu:subscribe",
        from_user=SimpleNamespace(id=777),
        message=SimpleNamespace(edit_text=AsyncMock()),
        answer=AsyncMock(),
    )
    return state, call


async def test_active_subscription_opens_current_plan_periods(renewal_flow):
    state, call = renewal_flow
    t = get_translations("ru")

    await menu.cb_subscribe(call, state, t, "ru")

    text = call.message.edit_text.call_args.args[0]
    assert t["renewal_period_header"].format(
        e_subscribe=menu.e("subscribe"),
        plan_name="PLUS",
        description="",
    ) == text
    buttons = call.message.edit_text.call_args.kwargs["reply_markup"].inline_keyboard
    assert [row[0].callback_data for row in buttons] == [
        "period:1:11",
        "period:1:12",
        "menu:back",
    ]
    data = await state.get_data()
    assert data["plan"]["id"] == 1
    assert data["plan_back_callback"] == "menu:back"
    assert data["renewal_flow"] is True
    menu.api.quote_subscription.assert_not_awaited()
    call.answer.assert_awaited_once()


async def test_single_period_renewal_uses_quote_total_for_balance(renewal_flow, monkeypatch):
    state, call = renewal_flow
    monkeypatch.setattr(menu.api, "get_plans", AsyncMock(return_value=[SINGLE_PERIOD_PLAN]))
    t = get_translations("en")

    await menu.cb_subscribe(call, state, t, "en")

    menu.api.quote_subscription.assert_awaited_once_with(777, 1, 11)
    text = call.message.edit_text.call_args.args[0]
    assert "125.00" in text
    assert "25.00" in text
    buttons = call.message.edit_text.call_args.kwargs["reply_markup"].inline_keyboard
    assert buttons[0][0].callback_data == "pay:balance:1"
    assert buttons[-1][0].callback_data == "menu:back"
    data = await state.get_data()
    assert data["period_id"] == 11
    assert data["quote_total"] == 125.0
    assert data["payment_back_callback"] == "menu:back"
    menu.api.get_payment_methods.assert_not_awaited()


async def test_renewal_uses_live_methods_when_balance_is_insufficient(renewal_flow, monkeypatch):
    state, call = renewal_flow
    monkeypatch.setattr(menu.api, "get_plans", AsyncMock(return_value=[SINGLE_PERIOD_PLAN]))
    monkeypatch.setattr(
        menu,
        "get_user_or_error",
        AsyncMock(return_value={**USER, "balance": "50.00"}),
    )
    t = get_translations("ru")

    await menu.cb_subscribe(call, state, t, "ru")

    menu.api.quote_subscription.assert_awaited_once_with(777, 1, 11)
    menu.api.get_payment_methods.assert_awaited_once()
    text = call.message.edit_text.call_args.args[0]
    assert "125.00" in text
    buttons = call.message.edit_text.call_args.kwargs["reply_markup"].inline_keyboard
    assert [row[0].callback_data for row in buttons] == [
        "pay:platega:m:2:1",
        "menu:back",
    ]
    assert "СБП" in buttons[0][0].text


async def test_inactive_user_still_gets_full_catalog(renewal_flow, monkeypatch):
    state, call = renewal_flow
    monkeypatch.setattr(
        menu,
        "get_user_or_error",
        AsyncMock(return_value={**USER, "subscription_status": "inactive"}),
    )

    await menu.cb_subscribe(call, state, get_translations("en"), "en")

    kwargs = call.message.edit_text.call_args.kwargs
    assert "rich_message" in kwargs
    assert kwargs["reply_markup"].inline_keyboard[0][0].callback_data == "plan:1"
    menu.api.quote_subscription.assert_not_awaited()


async def test_active_user_without_current_plan_gets_full_catalog(renewal_flow, monkeypatch):
    state, call = renewal_flow
    monkeypatch.setattr(
        menu.api,
        "get_plans",
        AsyncMock(return_value=[{**PLAN, "id": 2, "name": "OTHER"}]),
    )

    await menu.cb_subscribe(call, state, get_translations("en"), "en")

    kwargs = call.message.edit_text.call_args.kwargs
    assert "rich_message" in kwargs
    assert kwargs["reply_markup"].inline_keyboard[0][0].callback_data == "plan:2"
    menu.api.quote_subscription.assert_not_awaited()


async def test_change_plan_keeps_full_catalog_for_active_user(renewal_flow):
    state, call = renewal_flow
    call.data = "menu:change_plan"

    await menu.cb_change_plan(call, state, get_translations("en"), "en")

    kwargs = call.message.edit_text.call_args.kwargs
    assert "rich_message" in kwargs
    assert kwargs["reply_markup"].inline_keyboard[0][0].callback_data == "plan:1"
    menu.api.quote_subscription.assert_not_awaited()


async def test_period_and_back_keep_renewal_context(renewal_flow):
    state, call = renewal_flow
    t = get_translations("en")

    await menu.cb_subscribe(call, state, t, "en")
    call.data = "period:1:12"
    await menu.cb_period_selected(call, state, t, "en")

    menu.api.quote_subscription.assert_awaited_once_with(777, 1, 12)
    buttons = call.message.edit_text.call_args.kwargs["reply_markup"].inline_keyboard
    assert buttons[-1][0].callback_data == "plan:1"

    call.data = "plan:1"
    await menu.cb_plan_selected(call, state, t, "en")

    assert t["renewal_period_header"].format(
        e_subscribe=menu.e("subscribe"),
        plan_name="PLUS",
        description="",
    ) == call.message.edit_text.call_args.args[0]
    buttons = call.message.edit_text.call_args.kwargs["reply_markup"].inline_keyboard
    assert [row[0].callback_data for row in buttons] == [
        "period:1:11",
        "period:1:12",
        "menu:back",
    ]
