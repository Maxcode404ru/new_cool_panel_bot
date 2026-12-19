from types import SimpleNamespace
from unittest.mock import AsyncMock

from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

from handlers import menu
from handlers.payment import gifts, providers, stars
from keyboards.inline import payment_methods_keyboard
from middlewares.i18n import get_translations
from services import api, payment_methods as pm, stars_receipts
from services.api import ApiHttpError
from utils.emoji import e_plain
from utils.helpers import is_giftable_plan
from utils.stars_payload import build_subscription_stars_payload, parse_stars_invoice_payload

USER = {
    "telegram_id": 777,
    "balance": "500.00",
    "subscription_status": "active",
    "subscription_expires_at": "2026-12-01T00:00:00Z",
    "current_plan_name": "STANDARD",
}

PLAN = {
    "id": 1,
    "name": "STANDARD",
    "display_name": "PLUS",
    "plan_type": "periodic",
    "description": "Optimal plan for travel",
    "price": "149.00",
    "traffic_limit_bytes": None,
    "device_limit": 5,
    "periods": [
        {"id": 11, "duration_days": 30, "price": "149.00"},
        {"id": 12, "duration_days": 90, "price": "399.00"},
    ],
}

SINGLE_PERIOD_PLAN = {**PLAN, "periods": [{"id": 11, "duration_days": 30, "price": "149.00"}]}
NO_PERIOD_PLAN = {**PLAN, "id": 2, "name": "NO_PERIOD", "periods": []}
ONE_TIME_PLAN = {
    **PLAN,
    "id": 3,
    "name": "ONE_TIME",
    "plan_type": "one_time",
    "periods": [{"id": 31, "duration_days": 30, "price": "99.00"}],
}
PRIVATE_PLAN = {
    **PLAN, "id": 4, "name": "PRIVATE", "display_name": "PRIVATE", "is_public": False,
}

GIFT_QUOTE = {
    "mode": "gift",
    "total": "149.00",
    "plan_price": "149.00",
    "discount_percent": 10,
    "discount_amount": "16.56",
    "explicit_addon_price": "0",
    "auto_renew_addon_price": "0",
    "switch_addon_surcharge": "0",
    "converted_days": 0,
    "promo_code": None,
    "error_code": None,
}

METHODS = [{
    "provider": "platega",
    "method_key": "sbp",
    "min_amount_rub": 100,
    "display_name_ru": "СБП",
    "display_name_en": "SBP",
}]

INVOICE = {
    "payment_id": 812,
    "payment_uuid": "fbc4dbb0-7c2a-4c19-8b4a-b3aca2fbc67e",
    "payment_url": "https://pay.example/1",
    "transaction_id": "t-1",
    "qr_data": None,
    "method_id": 2,
    "method_name": "SBP",
    "rub_amount": "149.00",
    "display_amount": "149.00",
    "display_currency": "RUB",
    "markup_percent": "0",
    "recreate_after_seconds": 60,
}


def _state() -> FSMContext:
    return FSMContext(
        storage=MemoryStorage(),
        key=StorageKey(bot_id=1, chat_id=777, user_id=777),
    )


def _call(data: str = ""):
    return SimpleNamespace(
        data=data,
        from_user=SimpleNamespace(id=777),
        message=SimpleNamespace(edit_text=AsyncMock(), answer=AsyncMock()),
        answer=AsyncMock(),
    )


async def _allow(*args, **kwargs):
    return True


def _patch_guards(monkeypatch, module):
    monkeypatch.setattr(module, "get_user_or_error", AsyncMock(return_value=USER))
    monkeypatch.setattr(module, "maintenance_guard", _allow)


# ─── Catalog / plan / period ────────────────────────────────────────────────

def test_gift_payment_keyboard_uses_gift_callbacks_for_every_provider():
    methods = [
        {"provider": "platega", "method_key": "sbp", "min_amount_rub": 100},
        {"provider": "heleket", "method_key": "crypto", "min_amount_rub": 100,
         "options": [{"option_key": "USDT", "min_amount_rub": 100}]},
        {"provider": "moxin", "method_key": "sbp", "min_amount_rub": 100},
        {"provider": "2328pay", "method_key": "crypto", "min_amount_rub": 100},
        {"provider": "cispay", "method_key": "sbp", "min_amount_rub": 100},
        {"provider": "anore", "method_key": "card_mir", "min_amount_rub": 100},
        {"provider": "stars", "min_amount_rub": 1, "rate_to_rub": 1},
    ]
    t = get_translations("ru")

    keyboard = payment_methods_keyboard(
        5, pm.flat_methods(methods, "ru"), t, gift=True,
    )

    callbacks = [row[0].callback_data for row in keyboard.inline_keyboard]
    assert callbacks[:7] == [
        "gift:pay:platega:m:2:5",
        "gift:pay:heleket:m:USDT:5",
        "gift:pay:moxin:m:sbp:5",
        "gift:pay:2328pay:m:crypto:5",
        "gift:pay:cispay:m:sbp:5",
        "gift:pay:anore:m:card_mir:5",
        "gift:pay:stars:5",
    ]


def test_is_giftable_plan_requires_public_periodic_plan_with_periods():
    assert is_giftable_plan(PLAN) is True
    assert is_giftable_plan({**PLAN, "is_public": True}) is True
    assert is_giftable_plan(PRIVATE_PLAN) is False
    assert is_giftable_plan(NO_PERIOD_PLAN) is False
    assert is_giftable_plan(ONE_TIME_PLAN) is False
    assert is_giftable_plan(None) is False


async def test_gift_catalog_hides_plans_without_periods_or_public_access(monkeypatch):
    state = _state()
    call = _call()
    monkeypatch.setattr(menu, "get_user_or_error", AsyncMock(return_value=USER))
    monkeypatch.setattr(menu, "maintenance_guard", _allow)
    monkeypatch.setattr(menu.api, "get_system_status", AsyncMock(return_value={"remnawave_online": True}))
    monkeypatch.setattr(
        menu.api, "get_plans",
        AsyncMock(return_value=[PLAN, NO_PERIOD_PLAN, ONE_TIME_PLAN, PRIVATE_PLAN]),
    )
    t = get_translations("ru")

    await menu.show_plan_catalog(call, state, t, "ru", "gift")

    kwargs = call.message.edit_text.call_args.kwargs
    assert "rich_message" in kwargs
    assert "PLUS" in kwargs["rich_message"].html
    assert "NO_PERIOD" not in kwargs["rich_message"].html
    assert "ONE_TIME" not in kwargs["rich_message"].html
    assert "PRIVATE" not in kwargs["rich_message"].html
    buttons = kwargs["reply_markup"].inline_keyboard
    assert [row[0].callback_data for row in buttons] == ["gift:plan:1", "menu:back"]


async def test_gift_plan_rejects_a_private_plan(monkeypatch):
    state = _state()
    call = _call("gift:plan:4")
    _patch_guards(monkeypatch, gifts)
    monkeypatch.setattr(gifts.api, "get_plans", AsyncMock(return_value=[PRIVATE_PLAN]))
    monkeypatch.setattr(gifts.api, "quote_subscription", AsyncMock())
    t = get_translations("ru")

    await gifts.cb_gift_plan(call, state, t, "ru")

    gifts.api.quote_subscription.assert_not_awaited()
    assert call.answer.await_args.args[0] == t["gift_unavailable"].format(
        e_error=e_plain("error"),
    )
    assert (await state.get_data()) == {}


async def test_normal_catalog_keeps_private_plans_for_privilege_members(monkeypatch):
    state = _state()
    call = _call()
    monkeypatch.setattr(menu, "get_user_or_error", AsyncMock(return_value=USER))
    monkeypatch.setattr(menu, "maintenance_guard", _allow)
    monkeypatch.setattr(menu.api, "get_system_status", AsyncMock(return_value={"remnawave_online": True}))
    monkeypatch.setattr(
        menu.api, "get_plans", AsyncMock(return_value=[PLAN, PRIVATE_PLAN]),
    )
    t = get_translations("ru")

    await menu.show_plan_catalog(call, state, t, "ru", "subscribe")

    kwargs = call.message.edit_text.call_args.kwargs
    assert "PLUS" in kwargs["rich_message"].html
    assert "PRIVATE" in kwargs["rich_message"].html
    buttons = kwargs["reply_markup"].inline_keyboard
    assert [row[0].callback_data for row in buttons[:2]] == ["plan:1", "plan:4"]


async def test_gift_plan_rejects_a_non_periodic_plan_even_with_periods(monkeypatch):
    state = _state()
    call = _call("gift:plan:3")
    _patch_guards(monkeypatch, gifts)
    monkeypatch.setattr(gifts.api, "get_plans", AsyncMock(return_value=[ONE_TIME_PLAN]))
    monkeypatch.setattr(gifts.api, "quote_subscription", AsyncMock())
    t = get_translations("ru")

    await gifts.cb_gift_plan(call, state, t, "ru")

    gifts.api.quote_subscription.assert_not_awaited()
    assert call.answer.await_args.args[0] == t["gift_unavailable"].format(
        e_error=e_plain("error"),
    )
    assert (await state.get_data()) == {}


async def test_gift_plan_ignores_stale_cached_periodic_metadata(monkeypatch):
    state = _state()
    await state.update_data(plans=[PLAN], plan_language="ru", plan_telegram_id=777)
    call = _call("gift:plan:1")
    _patch_guards(monkeypatch, gifts)
    monkeypatch.setattr(gifts.api, "get_plans", AsyncMock(return_value=[ONE_TIME_PLAN]))
    monkeypatch.setattr(gifts.api, "quote_subscription", AsyncMock())
    t = get_translations("ru")

    await gifts.cb_gift_plan(call, state, t, "ru")

    gifts.api.quote_subscription.assert_not_awaited()
    assert call.answer.await_args.args[0] == t["gift_unavailable"].format(
        e_error=e_plain("error"),
    )


async def test_gift_period_rejects_a_private_plan(monkeypatch):
    state = _state()
    await state.update_data(gift_flow=True, plan=PLAN)
    call = _call("gift:period:4:11")
    _patch_guards(monkeypatch, gifts)
    monkeypatch.setattr(gifts.api, "get_plans", AsyncMock(return_value=[PRIVATE_PLAN]))
    monkeypatch.setattr(gifts.api, "quote_subscription", AsyncMock())
    t = get_translations("ru")

    await gifts.cb_gift_period(call, state, t, "ru")

    gifts.api.quote_subscription.assert_not_awaited()
    assert call.answer.await_args.args[0] == t["gift_unavailable"].format(
        e_error=e_plain("error"),
    )


async def test_gift_period_requires_an_active_gift_flow(monkeypatch):
    state = _state()
    call = _call("gift:period:1:11")
    _patch_guards(monkeypatch, gifts)
    monkeypatch.setattr(gifts.api, "quote_subscription", AsyncMock())
    t = get_translations("ru")

    await gifts.cb_gift_period(call, state, t, "ru")

    gifts.api.quote_subscription.assert_not_awaited()
    assert call.answer.await_args.args[0] == t["gift_expired"]
    assert call.answer.await_args.kwargs["show_alert"] is True


async def test_gift_confirm_rejects_a_private_plan(monkeypatch):
    state = _state()
    await state.update_data(gift_flow=True, plan=PLAN, period_id=11)
    call = _call("gift:confirm:1:11")
    _patch_guards(monkeypatch, gifts)
    monkeypatch.setattr(
        gifts.api, "get_plans", AsyncMock(return_value=[{**PLAN, "is_public": False}]),
    )
    monkeypatch.setattr(gifts.api, "quote_subscription", AsyncMock())
    t = get_translations("ru")

    await gifts.cb_gift_confirm(call, state, t, "ru")

    gifts.api.quote_subscription.assert_not_awaited()
    assert call.answer.await_args.args[0] == t["gift_unavailable"].format(
        e_error=e_plain("error"),
    )


async def test_gift_payment_with_cached_private_plan_uses_gift_notice(monkeypatch):
    state = _state()
    await state.update_data(gift_flow=True, plan=PRIVATE_PLAN, period_id=11)
    call = _call("gift:balance:4")
    _patch_guards(monkeypatch, gifts)
    monkeypatch.setattr(providers.api, "purchase_balance", AsyncMock())
    t = get_translations("ru")

    await gifts.cb_gift_balance(call, state, t, "ru")

    providers.api.purchase_balance.assert_not_awaited()
    assert call.answer.await_args.args[0] == t["gift_unavailable"].format(
        e_error=e_plain("error"),
    )


async def test_gift_confirmation_rejects_a_different_period(monkeypatch):
    state = _state()
    await state.update_data(gift_flow=True, plan=PLAN, period_id=11)
    call = _call("gift:confirm:1:12")
    _patch_guards(monkeypatch, gifts)
    monkeypatch.setattr(gifts.api, "quote_subscription", AsyncMock())
    t = get_translations("ru")

    await gifts.cb_gift_confirm(call, state, t, "ru")

    gifts.api.quote_subscription.assert_not_awaited()
    assert call.answer.await_args.args[0] == t["gift_expired"]
    assert call.answer.await_args.kwargs["show_alert"] is True


async def test_gift_quote_http_error_maps_to_unavailable(monkeypatch):
    state = _state()
    call = _call("gift:plan:1")
    _patch_guards(monkeypatch, gifts)
    monkeypatch.setattr(gifts.api, "get_plans", AsyncMock(return_value=[SINGLE_PERIOD_PLAN]))
    monkeypatch.setattr(
        gifts.api, "quote_subscription",
        AsyncMock(side_effect=ApiHttpError(400, "/api/payments/subscription/quote", "gift_period_required")),
    )
    t = get_translations("ru")

    await gifts.cb_gift_plan(call, state, t, "ru")

    assert call.message.edit_text.call_args.args[0] == t["gift_unavailable"].format(
        e_error=gifts.e("error"),
    )


async def test_gift_quote_private_plan_error_maps_to_unavailable(monkeypatch):
    state = _state()
    call = _call("gift:plan:1")
    _patch_guards(monkeypatch, gifts)
    monkeypatch.setattr(gifts.api, "get_plans", AsyncMock(return_value=[SINGLE_PERIOD_PLAN]))
    monkeypatch.setattr(
        gifts.api, "quote_subscription",
        AsyncMock(side_effect=ApiHttpError(400, "/api/payments/subscription/quote", "gift_plan_not_public")),
    )
    t = get_translations("ru")

    await gifts.cb_gift_plan(call, state, t, "ru")

    assert call.message.edit_text.call_args.args[0] == t["gift_unavailable"].format(
        e_error=gifts.e("error"),
    )


async def test_gift_quote_private_plan_error_code_maps_to_unavailable(monkeypatch):
    state = _state()
    call = _call("gift:plan:1")
    _patch_guards(monkeypatch, gifts)
    monkeypatch.setattr(gifts.api, "get_plans", AsyncMock(return_value=[SINGLE_PERIOD_PLAN]))
    monkeypatch.setattr(
        gifts.api, "quote_subscription",
        AsyncMock(return_value={**GIFT_QUOTE, "error_code": "gift_plan_not_public"}),
    )
    t = get_translations("ru")

    await gifts.cb_gift_plan(call, state, t, "ru")

    assert call.message.edit_text.call_args.args[0] == t["gift_unavailable"].format(
        e_error=gifts.e("error"),
    )


async def test_gift_plan_opens_period_selection_with_gift_callbacks(monkeypatch):
    state = _state()
    call = _call("gift:plan:1")
    _patch_guards(monkeypatch, gifts)
    monkeypatch.setattr(gifts.api, "get_plans", AsyncMock(return_value=[PLAN]))
    t = get_translations("ru")

    await gifts.cb_gift_plan(call, state, t, "ru")

    text = call.message.edit_text.call_args.args[0]
    assert text == t["gift_period_header"].format(
        e_gift=gifts.e("promo"),
        plan_name="PLUS",
        description=menu._plan_description_block(PLAN, t),
    )
    assert "Optimal plan for travel" in text
    buttons = call.message.edit_text.call_args.kwargs["reply_markup"].inline_keyboard
    assert [row[0].callback_data for row in buttons] == [
        "gift:period:1:11",
        "gift:period:1:12",
        "menu:gift",
    ]
    assert (await state.get_data())["gift_flow"] is True


async def test_gift_period_selection_quotes_the_chosen_period(monkeypatch):
    state = _state()
    await state.update_data(plan=PLAN, gift_flow=True)
    call = _call("gift:period:1:12")
    _patch_guards(monkeypatch, gifts)
    monkeypatch.setattr(gifts.api, "get_plans", AsyncMock(return_value=[PLAN]))
    monkeypatch.setattr(gifts.api, "quote_subscription", AsyncMock(return_value=GIFT_QUOTE))
    t = get_translations("ru")

    await gifts.cb_gift_period(call, state, t, "ru")

    gifts.api.quote_subscription.assert_awaited_once_with(
        777, 1, 12, is_gift=True, device_addon_quantity=0,
    )
    assert "Оформление подарка" in call.message.edit_text.call_args.args[0]
    buttons = call.message.edit_text.call_args.kwargs["reply_markup"].inline_keyboard
    assert buttons[0][0].callback_data == "gift:confirm:1:12"
    assert (await state.get_data())["period_id"] == 12


async def test_gift_single_period_quotes_gift_and_asks_for_confirmation(monkeypatch):
    state = _state()
    call = _call("gift:plan:1")
    _patch_guards(monkeypatch, gifts)
    monkeypatch.setattr(gifts.api, "get_plans", AsyncMock(return_value=[SINGLE_PERIOD_PLAN]))
    monkeypatch.setattr(gifts.api, "quote_subscription", AsyncMock(return_value=GIFT_QUOTE))
    t = get_translations("ru")

    await gifts.cb_gift_plan(call, state, t, "ru")

    gifts.api.quote_subscription.assert_awaited_once_with(
        777, 1, 11, is_gift=True, device_addon_quantity=0,
    )
    text = call.message.edit_text.call_args.args[0]
    assert "Оформление подарка" in text
    assert "149.00" in text
    assert "Скидка 10%" in text
    buttons = call.message.edit_text.call_args.kwargs["reply_markup"].inline_keyboard
    assert buttons[0][0].callback_data == "gift:confirm:1:11"
    assert buttons[-1][0].callback_data == "menu:gift"
    data = await state.get_data()
    assert data["gift_flow"] is True
    assert data["period_id"] == 11
    assert data["payment_back_callback"] == "gift:plan:1"


async def test_gift_confirmation_rejects_a_non_gift_quote(monkeypatch):
    state = _state()
    call = _call("gift:plan:1")
    _patch_guards(monkeypatch, gifts)
    monkeypatch.setattr(gifts.api, "get_plans", AsyncMock(return_value=[SINGLE_PERIOD_PLAN]))
    monkeypatch.setattr(
        gifts.api, "quote_subscription",
        AsyncMock(return_value={**GIFT_QUOTE, "mode": "renewal"}),
    )
    t = get_translations("ru")

    await gifts.cb_gift_plan(call, state, t, "ru")

    text = call.message.edit_text.call_args.args[0]
    assert t["gift_unavailable"].format(e_error=gifts.e("error")) == text
    buttons = call.message.edit_text.call_args.kwargs["reply_markup"].inline_keyboard
    assert [row[0].callback_data for row in buttons] == ["menu:gift"]


async def test_gift_confirm_private_plan_quote_error_uses_gift_notice(monkeypatch):
    state = _state()
    await state.update_data(gift_flow=True, plan=PLAN, period_id=11, plan_back_callback="menu:back")
    call = _call("gift:confirm:1:11")
    _patch_guards(monkeypatch, gifts)
    monkeypatch.setattr(gifts.api, "get_plans", AsyncMock(return_value=[PLAN]))
    monkeypatch.setattr(
        menu.api, "quote_subscription",
        AsyncMock(side_effect=ApiHttpError(400, "/api/payments/subscription/quote", "gift_plan_not_public")),
    )
    t = get_translations("ru")

    await gifts.cb_gift_confirm(call, state, t, "ru")

    assert call.message.edit_text.call_args.args[0] == t["gift_unavailable"].format(
        e_error=gifts.e("error"),
    )
    buttons = call.message.edit_text.call_args.kwargs["reply_markup"].inline_keyboard
    assert [row[0].callback_data for row in buttons] == ["gift:plan:1"]


async def test_gift_confirm_private_plan_error_code_uses_gift_notice(monkeypatch):
    state = _state()
    await state.update_data(gift_flow=True, plan=PLAN, period_id=11, plan_back_callback="menu:back")
    call = _call("gift:confirm:1:11")
    _patch_guards(monkeypatch, gifts)
    monkeypatch.setattr(gifts.api, "get_plans", AsyncMock(return_value=[PLAN]))
    monkeypatch.setattr(
        menu.api, "quote_subscription",
        AsyncMock(return_value={**GIFT_QUOTE, "error_code": "gift_plan_not_public"}),
    )
    t = get_translations("ru")

    await gifts.cb_gift_confirm(call, state, t, "ru")

    assert call.message.edit_text.call_args.args[0] == t["gift_unavailable"].format(
        e_error=gifts.e("error"),
    )
    buttons = call.message.edit_text.call_args.kwargs["reply_markup"].inline_keyboard
    assert [row[0].callback_data for row in buttons] == ["gift:plan:1"]


async def test_gift_confirm_uses_gift_payment_callbacks(monkeypatch):
    state = _state()
    await state.update_data(gift_flow=True, plan=PLAN, period_id=11, plan_back_callback="menu:back")
    call = _call("gift:confirm:1:11")
    _patch_guards(monkeypatch, gifts)
    monkeypatch.setattr(gifts.api, "get_plans", AsyncMock(return_value=[PLAN]))
    monkeypatch.setattr(menu.api, "quote_subscription", AsyncMock(return_value=GIFT_QUOTE))
    monkeypatch.setattr(menu.api, "get_payment_methods", AsyncMock(return_value=METHODS))
    monkeypatch.setattr(
        gifts, "get_user_or_error",
        AsyncMock(return_value={**USER, "balance": "0.00"}),
    )
    t = get_translations("ru")

    await gifts.cb_gift_confirm(call, state, t, "ru")

    menu.api.quote_subscription.assert_awaited_once_with(
        777, 1, 11, is_gift=True, device_addon_quantity=0,
    )
    text = call.message.edit_text.call_args.args[0]
    assert text.startswith(t["gift_marker"].format(e_gift=gifts.e("promo")))
    buttons = call.message.edit_text.call_args.kwargs["reply_markup"].inline_keyboard
    assert [row[0].callback_data for row in buttons] == [
        "gift:pay:platega:m:2:1",
        "gift:plan:1",
    ]


# ─── Purchases ──────────────────────────────────────────────────────────────

async def test_gift_confirm_uses_gift_balance_callback(monkeypatch):
    state = _state()
    await state.update_data(gift_flow=True, plan=PLAN, period_id=11, plan_back_callback="menu:back")
    call = _call("gift:confirm:1:11")
    _patch_guards(monkeypatch, gifts)
    monkeypatch.setattr(gifts.api, "get_plans", AsyncMock(return_value=[PLAN]))
    monkeypatch.setattr(menu.api, "quote_subscription", AsyncMock(return_value=GIFT_QUOTE))
    monkeypatch.setattr(menu.api, "get_payment_methods", AsyncMock(return_value=METHODS))
    t = get_translations("ru")

    await gifts.cb_gift_confirm(call, state, t, "ru")

    buttons = call.message.edit_text.call_args.kwargs["reply_markup"].inline_keyboard
    assert buttons[0][0].callback_data == "gift:balance:1"
    assert buttons[-1][0].callback_data == "gift:plan:1"


async def test_gift_balance_purchase_sends_gift_fields_and_forwards_code(monkeypatch):
    state = _state()
    await state.update_data(gift_flow=True, plan=PLAN, period_id=11)
    call = _call("gift:balance:1")
    _patch_guards(monkeypatch, gifts)
    _patch_guards(monkeypatch, providers)
    monkeypatch.setattr(providers.api, "purchase_balance", AsyncMock(return_value=USER))
    t = get_translations("ru")

    await gifts.cb_gift_balance(call, state, t, "ru")

    providers.api.purchase_balance.assert_awaited_once_with(
        telegram_id=777, plan_id=1, period_id=11,
        is_gift=True, device_addon_quantity=0,
    )
    assert call.message.edit_text.call_args.args[0] == t["gift_payment_success"].format(
        e_ok=providers.e("success"),
    )
    buttons = call.message.edit_text.call_args.kwargs["reply_markup"].inline_keyboard
    assert buttons[0][0].callback_data == "menu:gift"
    assert await state.get_data() == {}


async def test_gift_balance_private_plan_error_uses_gift_notice(monkeypatch):
    state = _state()
    await state.update_data(gift_flow=True, plan=PLAN, period_id=11)
    call = _call("gift:balance:1")
    _patch_guards(monkeypatch, gifts)
    _patch_guards(monkeypatch, providers)
    monkeypatch.setattr(
        providers.api, "purchase_balance",
        AsyncMock(side_effect=ApiHttpError(400, "/api/payments/balance/purchase", "gift_plan_not_public")),
    )
    t = get_translations("ru")

    await gifts.cb_gift_balance(call, state, t, "ru")

    assert call.answer.await_args.args[0] == t["gift_unavailable"].format(
        e_error=e_plain("error"),
    )
    assert call.answer.await_args.kwargs["show_alert"] is True


async def test_gift_provider_invoice_sends_gift_fields_and_marks_screen(monkeypatch):
    state = _state()
    await state.update_data(
        gift_flow=True, plan=PLAN, period_id=11, payment_back_callback="gift:plan:1",
    )
    call = _call("gift:pay:platega:m:2:1")
    _patch_guards(monkeypatch, gifts)
    _patch_guards(monkeypatch, providers)
    monkeypatch.setattr(providers.api, "create_platega_invoice", AsyncMock(return_value=INVOICE))
    t = get_translations("ru")

    await gifts.cb_gift_platega(call, state, t, "ru")

    providers.api.create_platega_invoice.assert_awaited_once_with(
        telegram_id=777, plan_id=1, method_id=2, period_id=11,
        is_gift=True, device_addon_quantity=0,
    )
    text = call.message.edit_text.call_args.args[0]
    assert text.startswith(t["gift_marker"].format(e_gift=providers.e("promo")))
    buttons = call.message.edit_text.call_args.kwargs["reply_markup"].inline_keyboard
    assert buttons[1][0].callback_data == "pay:check:platega:812:777"


async def test_gift_payment_check_shows_gift_success_without_profile(monkeypatch):
    state = _state()
    call = _call("pay:check:platega:812:777")
    _patch_guards(monkeypatch, providers)
    monkeypatch.setattr(
        providers.api, "check_payment",
        AsyncMock(return_value={"status": "completed", "payment_type": "gift"}),
    )
    monkeypatch.setattr(
        providers.api, "get_user",
        AsyncMock(side_effect=AssertionError("gift check must not load the buyer profile")),
    )
    t = get_translations("ru")

    await providers.cb_check_payment(call, state, t)

    assert call.message.edit_text.call_args.args[0] == t["gift_payment_success"].format(
        e_ok=providers.e("success"),
    )
    buttons = call.message.edit_text.call_args.kwargs["reply_markup"].inline_keyboard
    assert buttons[0][0].callback_data == "menu:gift"


async def test_gift_payment_without_menu_state_is_rejected(monkeypatch):
    state = _state()
    call = _call("gift:balance:1")
    _patch_guards(monkeypatch, gifts)
    monkeypatch.setattr(providers.api, "purchase_balance", AsyncMock())
    t = get_translations("ru")

    await gifts.cb_gift_balance(call, state, t, "ru")

    providers.api.purchase_balance.assert_not_awaited()
    assert call.answer.await_args.args[0] == t["gift_expired"]


# ─── Stars ──────────────────────────────────────────────────────────────────

def test_gift_stars_payload_round_trip():
    payload = build_subscription_stars_payload(
        plan_id=1,
        period_id=11,
        telegram_id=777,
        quoted_plan_price_rub="149.00",
        promo_code="SPRING",
        is_gift=True,
        device_addon_quantity=0,
        quoted_total_rub="149.00",
    )

    parsed = parse_stars_invoice_payload(payload)

    assert parsed["is_gift"] is True
    assert parsed["device_addon_quantity"] == 0
    assert parsed["quoted_total_rub"] == "149.00"
    assert parsed["plan_id"] == 1
    assert parsed["period_id"] == 11
    assert parsed["user_id"] == 777


async def test_gift_stars_invoice_uses_reservation_and_gift_copy(monkeypatch, tmp_path):
    state = _state()
    await state.update_data(gift_flow=True, plan=PLAN, period_id=11)
    call = _call("gift:pay:stars:1")
    call.message.answer_invoice = AsyncMock()
    monkeypatch.setattr(stars, "get_user_or_error", AsyncMock(return_value=USER))
    monkeypatch.setattr(stars, "maintenance_guard", _allow)
    monkeypatch.setattr(
        stars.api, "get_payment_methods",
        AsyncMock(return_value=[{"provider": "stars", "rate_to_rub": "1", "min_amount_rub": 1}]),
    )
    reserve = AsyncMock(return_value={
        "reservation_id": "5a6d22c9-cc6d-49a7-af6f-4dc765ec57f1",
        "stars_amount": 149,
        "amount_rub": "149.00",
        "expires_at": "2099-01-01T00:00:00+00:00",
        "status": "stars_reserved",
    })
    monkeypatch.setattr(stars, "reserve_plan_stars", reserve)
    monkeypatch.setattr(stars.api, "get_branding_name", AsyncMock(return_value="TTXVPN"))
    t = get_translations("ru")

    await stars._create_stars_invoice(call, state, t, "ru", 1, gift=True)

    reserve.assert_awaited_once_with(state, 777, 1, 11, gift=True)
    invoice = call.message.answer_invoice.await_args.kwargs
    assert invoice["prices"][0].amount == 149
    assert "Подарочная" in invoice["description"]
    parsed = parse_stars_invoice_payload(invoice["payload"])
    assert parsed["kind"] == "gift"
    assert parsed["reservation_id"] == "5a6d22c9-cc6d-49a7-af6f-4dc765ec57f1"
    assert "Оплата подарка Stars" in call.message.edit_text.call_args.args[0]


async def test_gift_stars_reservation_error_uses_gift_notice(monkeypatch):
    state = _state()
    await state.update_data(gift_flow=True, plan=PLAN, period_id=11)
    call = _call("gift:pay:stars:1")
    monkeypatch.setattr(stars, "get_user_or_error", AsyncMock(return_value=USER))
    monkeypatch.setattr(stars, "maintenance_guard", _allow)
    monkeypatch.setattr(
        stars.api, "get_payment_methods",
        AsyncMock(return_value=[{"provider": "stars", "rate_to_rub": "1", "min_amount_rub": 1}]),
    )
    monkeypatch.setattr(
        stars, "reserve_plan_stars",
        AsyncMock(side_effect=ApiHttpError(400, "/api/payments/stars/reserve", "gift_plan_not_public")),
    )
    t = get_translations("ru")

    await stars._create_stars_invoice(call, state, t, "ru", 1, gift=True)

    assert call.message.edit_text.call_args.args[0] == t["gift_unavailable"].format(
        e_error=stars.e("error"),
    )


async def test_gift_stars_pending_reservation_sends_no_invoice(monkeypatch):
    state = _state()
    await state.update_data(gift_flow=True, plan=PLAN, period_id=11)
    call = _call("gift:pay:stars:1")
    call.message.answer_invoice = AsyncMock()
    monkeypatch.setattr(stars, "get_user_or_error", AsyncMock(return_value=USER))
    monkeypatch.setattr(stars, "maintenance_guard", _allow)
    monkeypatch.setattr(
        stars.api, "get_payment_methods",
        AsyncMock(return_value=[{"provider": "stars", "rate_to_rub": "1", "min_amount_rub": 1}]),
    )
    monkeypatch.setattr(
        stars, "reserve_plan_stars",
        AsyncMock(return_value={
            "reservation_id": "5a6d22c9-cc6d-49a7-af6f-4dc765ec57f1",
            "stars_amount": 149,
            "expires_at": "2099-01-01T00:00:00+00:00",
            "status": "stars_approved",
        }),
    )
    t = get_translations("ru")

    await stars._create_stars_invoice(call, state, t, "ru", 1, gift=True)

    call.message.answer_invoice.assert_not_awaited()
    assert call.message.edit_text.call_args.args[0] == t["payment_stars_reservation_pending"].format(
        e_info=stars.e("info"),
    )


async def test_gift_stars_activation_uses_gift_fields_and_gift_success(monkeypatch, tmp_path):
    monkeypatch.setattr(stars_receipts, "SPOOL_PATH", tmp_path / "stars_receipts.json")
    payload = build_subscription_stars_payload(
        plan_id=1,
        period_id=11,
        telegram_id=777,
        quoted_plan_price_rub="149.00",
        promo_code=None,
        is_gift=True,
        device_addon_quantity=0,
        quoted_total_rub="149.00",
    )
    message = SimpleNamespace(
        chat=SimpleNamespace(type="private", id=777),
        from_user=SimpleNamespace(id=777),
        successful_payment=SimpleNamespace(
            invoice_payload=payload,
            telegram_payment_charge_id="charge-1",
            total_amount=100,
        ),
        answer=AsyncMock(),
    )
    activate = AsyncMock(return_value=USER)
    monkeypatch.setattr(stars.api, "activate_subscription_stars", activate)
    t = get_translations("ru")

    await stars.successful_payment(message, t)

    activate.assert_awaited_once_with(
        telegram_id=777,
        plan_id=1,
        telegram_charge_id="charge-1",
        stars_amount=100,
        period_id=11,
        quoted_plan_price_rub="149.00",
        promo_code=None,
        is_gift=True,
        device_addon_quantity=0,
        quoted_total_rub="149.00",
    )
    assert message.answer.await_args.args[0] == t["gift_payment_success"].format(
        e_ok=stars.e("success"),
    )


async def test_gift_stars_activation_private_plan_error_uses_gift_notice(monkeypatch, tmp_path):
    monkeypatch.setattr(stars_receipts, "SPOOL_PATH", tmp_path / "stars_receipts.json")
    payload = build_subscription_stars_payload(
        plan_id=1,
        period_id=11,
        telegram_id=777,
        quoted_plan_price_rub="149.00",
        promo_code=None,
        is_gift=True,
        device_addon_quantity=0,
        quoted_total_rub="149.00",
    )
    message = SimpleNamespace(
        chat=SimpleNamespace(type="private", id=777),
        from_user=SimpleNamespace(id=777),
        successful_payment=SimpleNamespace(
            invoice_payload=payload,
            telegram_payment_charge_id="charge-1",
            total_amount=100,
        ),
        answer=AsyncMock(),
    )
    monkeypatch.setattr(
        stars.api, "activate_subscription_stars",
        AsyncMock(side_effect=ApiHttpError(400, "/api/payments/stars/activate", "gift_plan_not_public")),
    )
    t = get_translations("ru")

    await stars.successful_payment(message, t)

    assert message.answer.await_args.args[0] == t["gift_unavailable"].format(
        e_error=stars.e("error"),
    )


# ─── API client ─────────────────────────────────────────────────────────────

async def test_api_client_sends_gift_fields(monkeypatch):
    calls = []

    async def fake_post(path, data, *, params=None, **_kwargs):
        calls.append((path, data))
        return {"payment_id": 1, "payment_url": "https://pay.example/1"}

    monkeypatch.setattr(api, "_post", fake_post)

    await api.quote_subscription(1, 2, 3, is_gift=True, device_addon_quantity=0)
    await api.purchase_balance(1, 2, 3, is_gift=True, device_addon_quantity=0)
    await api.create_heleket_invoice(1, 2, period_id=3, is_gift=True, device_addon_quantity=0)
    await api.create_platega_invoice(1, 2, 3, period_id=3, is_gift=True, device_addon_quantity=0)
    await api.create_moxin_invoice(1, 2, "sbp", 3, is_gift=True, device_addon_quantity=0)
    await api.create_pay2328_invoice(1, 2, 3, is_gift=True, device_addon_quantity=0)
    await api.create_cispay_invoice(1, 2, "sbp", 3, is_gift=True, device_addon_quantity=0)
    await api.create_anore_invoice(1, 2, "card_mir", 3, is_gift=True, device_addon_quantity=0)
    await api.activate_subscription_stars(
        1, 2, "charge", 100, period_id=3,
        is_gift=True, device_addon_quantity=0, quoted_total_rub="149.00",
        promo_code="SPRING",
    )
    await api.apply_promo(1, "GIFT-ABC", confirm=True)

    gift = {"is_gift": True, "device_addon_quantity": 0}
    assert calls == [
        ("/api/payments/subscription/quote", {"telegram_id": 1, "plan_id": 2, "period_id": 3, **gift}),
        ("/api/payments/balance/purchase", {"telegram_id": 1, "plan_id": 2, "period_id": 3, **gift}),
        ("/api/payments/heleket/create", {
            "telegram_id": 1, "plan_id": 2, "currency": "USDT", "period_id": 3, **gift,
        }),
        ("/api/payments/platega/create", {
            "telegram_id": 1, "plan_id": 2, "method_id": 3, "period_id": 3, **gift,
        }),
        ("/api/payments/moxin/create", {
            "telegram_id": 1, "plan_id": 2, "period_id": 3, "method_key": "sbp", **gift,
        }),
        ("/api/payments/2328pay/create", {"telegram_id": 1, "plan_id": 2, "period_id": 3, **gift}),
        ("/api/payments/cispay/create", {
            "telegram_id": 1, "plan_id": 2, "payment_method": "sbp", "period_id": 3, **gift,
        }),
        ("/api/payments/anore/create", {
            "telegram_id": 1, "plan_id": 2, "payment_method": "card_mir", "period_id": 3, **gift,
        }),
        ("/api/payments/stars/activate", {
            "telegram_id": 1, "plan_id": 2, "telegram_charge_id": "charge",
            "stars_amount": 100, "period_id": 3, **gift,
            "quoted_total_rub": "149.00", "promo_code": "SPRING",
        }),
        ("/api/promo/apply", {"telegram_id": 1, "code": "GIFT-ABC", "confirm": True}),
    ]
