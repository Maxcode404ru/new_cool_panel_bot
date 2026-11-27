import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

from handlers.payment import providers, topup
from keyboards.inline import payment_methods_keyboard, topup_methods_keyboard
from middlewares.i18n import get_translations
from services import payment_methods as pm


def _method(provider, key="sbp", min_amount=100, **extra):
    base = {
        "provider": provider,
        "method_key": key,
        "min_amount_rub": min_amount,
        "display_name_en": f"{provider}-en",
        "display_name_ru": f"{provider}-ru",
    }
    base.update(extra)
    return base


def test_flat_methods_keeps_backend_priority_order():
    methods = [
        _method("platega", "sbp", 10),
        _method("heleket", "crypto", 100, options=[{"option_key": "USDT", "enabled": True, "min_amount_rub": 150}]),
        _method("stars", "stars", 50),
    ]
    assert [item["kind"] for item in pm.flat_methods(methods)] == ["platega", "heleket", "stars"]


def test_flat_methods_uses_configured_name_for_language():
    methods = [_method("platega", "card_mir", display_name="CARD MIR")]

    assert pm.flat_methods(methods, "ru")[0]["name"] == "platega-ru"
    assert pm.flat_methods(methods, "en")[0]["name"] == "platega-en"


def test_display_name_prefers_configured_language_name():
    method = {
        "display_name": "CARD MIR",
        "display_name_ru": "Карта МИР",
        "display_name_en": "MIR card",
    }

    assert pm.display_name(method, "ru") == "Карта МИР"
    assert pm.display_name(method, "en") == "MIR card"


def test_display_name_falls_back_to_other_language_then_canonical_then_key():
    assert pm.display_name({"display_name_ru": "СБП"}, "en") == "СБП"
    assert pm.display_name({"display_name_en": "SBP"}, "ru") == "SBP"
    assert pm.display_name({"display_name": "CARD MIR"}, "ru") == "CARD MIR"
    assert pm.display_name({"display_name": "CARD MIR"}) == "CARD MIR"
    assert pm.display_name({"method_key": "card_mir"}, "en") == "CARD MIR"


def test_flat_methods_skips_unknown_platega_method_key():
    assert pm.flat_methods([_method("platega", "unknown_key")]) == []


def test_flat_methods_skips_removed_platega_methods():
    for removed in ("erip", "ru_card", "world_card"):
        assert pm.flat_methods([_method("platega", removed)]) == []


def test_flat_methods_keeps_only_mir_only_platega_ids():
    methods = [
        _method("platega", "sbp"),
        _method("platega", "card_mir"),
        _method("platega", "crypto"),
    ]

    flat = pm.flat_methods(methods)

    assert [item["method_id"] for item in flat] == [2, 11, 13]


def test_heleket_currency_prefers_usdt():
    methods = [_method("heleket", "crypto", options=[
        {"option_key": "TON", "min_amount_rub": 200},
        {"option_key": "USDT", "min_amount_rub": 150},
    ])]
    assert pm.heleket_currency(methods) == "USDT"


def test_heleket_currency_falls_back_to_first_option_when_usdt_absent():
    methods = [_method("heleket", "crypto", options=[{"option_key": "TON", "min_amount_rub": 200}])]
    assert pm.heleket_currency(methods) == "TON"
    assert pm.heleket_min_amount(methods) == 200


def test_heleket_min_amount_uses_selected_option():
    methods = [_method("heleket", "crypto", 100, options=[
        {"option_key": "USDT", "min_amount_rub": 150},
        {"option_key": "TON", "min_amount_rub": 200},
    ])]
    assert pm.heleket_min_amount(methods) == 150


def test_heleket_without_options_is_not_offered():
    methods = [_method("heleket", "crypto", options=[])]
    assert pm.heleket_currency(methods) is None
    assert pm.flat_methods(methods) == []


def test_stars_helpers_read_backend_catalog():
    methods = [_method("stars", "stars", 60, rate_to_rub="1.6")]
    assert pm.stars_enabled(methods) is True
    assert pm.stars_rate_to_rub(methods) == 1.6
    assert pm.stars_topup_min_amount(methods) == 60


def test_stars_helpers_fall_back_when_row_missing():
    assert pm.stars_enabled([]) is False
    assert pm.stars_rate_to_rub([]) == 1.0
    assert pm.stars_topup_min_amount([]) == 100


def test_platega_min_amount_falls_back_to_default():
    assert pm.platega_min_amount([], 2) == 100
    assert pm.platega_min_amount([_method("platega", "card_mir", 250)], 11) == 250


def test_keyboards_use_configured_method_name_for_interface_language():
    methods = [_method("stars", "stars", 50, display_name="STARS")]

    ru = pm.flat_methods(methods, "ru")
    en = pm.flat_methods(methods, "en")

    assert topup_methods_keyboard(get_translations("ru"), ru, "ui:close").inline_keyboard[0][0].text == (
        "stars-ru — от 50.00 ₽"
    )
    assert topup_methods_keyboard(get_translations("en"), en, "ui:close").inline_keyboard[0][0].text == (
        "stars-en — from 50.00 ₽"
    )


def test_stars_button_uses_configured_name_instead_of_canonical_key():
    methods = [{
        "provider": "stars",
        "method_key": "stars",
        "min_amount_rub": 100,
        "display_name": "STARS",
        "display_name_ru": "Telegram Stars",
        "display_name_en": "Telegram Stars",
    }]

    flat = pm.flat_methods(methods, "ru")
    button = topup_methods_keyboard(get_translations("ru"), flat, "ui:close").inline_keyboard[0][0]

    assert button.text == "Telegram Stars — от 100.00 ₽"


def test_platega_keyboards_expose_only_mir_only_methods():
    t = get_translations("en")
    methods = [
        _method("platega", "sbp", display_name="SBP"),
        _method("platega", "card_mir", display_name="CARD MIR"),
        _method("platega", "crypto", display_name="CRYPTO"),
        _method("platega", "erip", display_name="ERIP"),
        _method("platega", "world_card", display_name="WORLD CARD"),
    ]
    flat = pm.flat_methods(methods)

    pay = payment_methods_keyboard(5, flat, t).inline_keyboard
    top = topup_methods_keyboard(t, flat, "ui:close").inline_keyboard

    assert [row[0].text for row in pay[:3]] == ["SBP", "CARD MIR", "CRYPTO"]
    assert [row[0].callback_data for row in pay[:3]] == [
        "pay:platega:m:2:5", "pay:platega:m:11:5", "pay:platega:m:13:5",
    ]
    assert [row[0].callback_data for row in top[:3]] == [
        "topup:method:platega:2", "topup:method:platega:11", "topup:method:platega:13",
    ]
    assert all("ERIP" not in row[0].text and "WORLD" not in row[0].text for row in pay)


class _Message:
    def __init__(self):
        self.edits = []

    async def edit_text(self, text, **kwargs):
        self.edits.append((text, kwargs))


class _User:
    id = 777


class _Call:
    def __init__(self, data):
        self.data = data
        self.from_user = _User()
        self.message = _Message()
        self.alerts = []

    async def answer(self, text=None, show_alert=False, **kwargs):
        self.alerts.append((text, show_alert))


def _state() -> FSMContext:
    return FSMContext(storage=MemoryStorage(), key=StorageKey(bot_id=1, chat_id=1, user_id=1))


async def _allow(*args, **kwargs):
    return True


@pytest.mark.parametrize("method_id", [3, 12])
async def test_removed_platega_ids_are_rejected(monkeypatch, method_id):
    monkeypatch.setattr(providers, "get_user_or_error", _allow)
    monkeypatch.setattr(providers, "maintenance_guard", _allow)

    async def fail(**kwargs):
        raise AssertionError("must not create an invoice")

    monkeypatch.setattr(providers.api, "create_platega_invoice", fail)
    call = _Call(f"pay:platega:m:{method_id}:5")

    await providers.cb_pay_platega_method(call, _state(), get_translations("ru"), "ru")

    assert call.alerts and call.alerts[-1][1] is True
    assert "больше не поддерживается" in call.alerts[-1][0]


@pytest.mark.parametrize("method_id", [3, 12])
async def test_removed_platega_topup_ids_are_rejected(monkeypatch, method_id):
    monkeypatch.setattr(topup, "get_user_or_error", _allow)
    monkeypatch.setattr(topup, "maintenance_guard", _allow)

    state = _state()
    await state.update_data(payment_methods=[_method("platega", "sbp", display_name="SBP")])
    call = _Call(f"topup:method:platega:{method_id}")

    await topup.cb_topup_method(call, state, get_translations("ru"), "ru")

    assert call.alerts and "больше не поддерживается" in call.alerts[-1][0]
