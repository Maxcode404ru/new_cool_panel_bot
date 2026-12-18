from decimal import Decimal

import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

from handlers.payment import common as payment_common
from handlers.payment import providers, topup
from keyboards.inline import payment_methods_keyboard, topup_methods_keyboard
from middlewares.i18n import get_translations
from services import api, payment_methods as pm
from services.api import ApiHttpError

INVOICE = {
    "payment_id": 812,
    "payment_uuid": "fbc4dbb0-7c2a-4c19-8b4a-b3aca2fbc67e",
    "payment_url": "https://checkout.cispay.app/pay/812",
    "transaction_id": "cis_tx_812",
    "order_id": "ttx_812",
    "method_key": "card_mir",
    "rub_amount": "100.00",
    "display_amount": "105.00",
    "display_currency": "RUB",
    "markup_percent": "5.00",
    "recreate_after_seconds": 30,
}


def _method(provider, key, min_amount=100):
    return {
        "provider": provider,
        "method_key": key,
        "min_amount_rub": min_amount,
        "display_name": key.replace("_", " ").upper(),
        "display_name_ru": f"{provider}-{key}-ru",
        "display_name_en": f"{provider}-{key}-en",
    }


def _state() -> FSMContext:
    return FSMContext(storage=MemoryStorage(), key=StorageKey(bot_id=1, chat_id=1, user_id=1))


class _Message:
    def __init__(self):
        self.edits = []
        self.answers = []
        self.photos = []

    async def edit_text(self, text, **kwargs):
        self.edits.append((text, kwargs))

    async def answer(self, text, **kwargs):
        self.answers.append((text, kwargs))

    async def answer_photo(self, **kwargs):
        self.photos.append(kwargs)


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


async def _allow(*args, **kwargs):
    return True


def _patch_guards(monkeypatch, module):
    monkeypatch.setattr(module, "get_user_or_error", _allow)
    monkeypatch.setattr(module, "maintenance_guard", _allow)


def test_cispay_catalog_preserves_enabled_methods_names_and_order():
    methods = [
        _method("cispay", "sbp", 50),
        _method("cispay", "card_mir", 250),
        _method("cispay", "crypto", 300),
    ]

    flat_ru = pm.flat_methods(methods, "ru")
    flat_en = pm.flat_methods(methods, "en")
    pay = payment_methods_keyboard(5, flat_ru, get_translations("ru")).inline_keyboard
    topup_kb = topup_methods_keyboard(get_translations("en"), flat_en, "ui:close").inline_keyboard

    assert [(item["kind"], item["method_key"]) for item in flat_ru] == [
        ("cispay", "sbp"), ("cispay", "card_mir"), ("cispay", "crypto"),
    ]
    assert [row[0].callback_data for row in pay[:3]] == [
        "pay:cispay:m:sbp:5", "pay:cispay:m:card_mir:5", "pay:cispay:m:crypto:5",
    ]
    assert pay[0][0].text == "cispay-sbp-ru"
    assert [row[0].callback_data for row in topup_kb[:3]] == [
        "topup:method:cispay:sbp",
        "topup:method:cispay:card_mir",
        "topup:method:cispay:crypto",
    ]
    assert topup_kb[1][0].text == "cispay-card_mir-en — from 250.00 ₽"
    assert topup_kb[2][0].text == "cispay-crypto-en — from 300.00 ₽"
    assert pm.cispay_min_amount(methods, "card_mir") == 250
    assert pm.cispay_min_amount(methods, "crypto") == 300


def test_flat_methods_accepts_cispay_crypto_and_skips_legacy_card_keys():
    assert pm.flat_methods([_method("cispay", "crypto")]) != []
    for legacy in ("mir_card", "card"):
        assert pm.flat_methods([_method("cispay", legacy)]) == []


async def test_api_sends_cispay_contract_bodies_and_check_path(monkeypatch):
    calls = []

    async def fake_post(path, data, **kwargs):
        kwargs.pop("timeout", None)
        calls.append((path, data, kwargs))
        return INVOICE

    monkeypatch.setattr(api, "_post", fake_post)

    await api.create_cispay_invoice(
        telegram_id=1, plan_id=2, period_id=3, method_key="card_mir",
    )
    await api.create_cispay_invoice(
        telegram_id=1, plan_id=4, period_id=None, method_key="sbp",
    )
    await api.create_cispay_invoice(
        telegram_id=1, plan_id=5, period_id=None, method_key="crypto",
    )
    await api.create_cispay_topup(telegram_id=1, amount_rub=Decimal("500"), method_key="sbp")
    await api.check_payment("cispay", 812, telegram_id=1)

    assert calls == [
        ("/api/payments/cispay/create", {
            "telegram_id": 1, "plan_id": 2, "payment_method": "card_mir", "period_id": 3,
        }, {}),
        ("/api/payments/cispay/create", {
            "telegram_id": 1, "plan_id": 4, "payment_method": "sbp",
        }, {}),
        ("/api/payments/cispay/create", {
            "telegram_id": 1, "plan_id": 5, "payment_method": "crypto",
        }, {}),
        ("/api/payments/cispay/topup", {
            "telegram_id": 1, "amount_rub": "500.00", "payment_method": "sbp",
        }, {}),
        ("/api/payments/cispay/check/812", {}, {"params": {"telegram_id": 1}}),
    ]
    assert "cispay" in api.PAYMENT_CHECK_PROVIDERS


def test_cispay_amount_line_and_configuration_errors():
    t = get_translations("en")

    assert payment_common._cispay_amount_line(INVOICE, t) == "105.00 ₽ (markup 5%)"
    usd = {**INVOICE, "display_amount": "12.34", "display_currency": "USD"}
    assert payment_common._cispay_amount_line(usd, t) == "12.34 USD (markup 5%)"
    for detail in ("cispay_not_configured", "cispay_configuration_error"):
        text = payment_common._invoice_error_text(
            ApiHttpError(503, "/api/payments/cispay/create", detail), t,
        )
        assert "payment service is temporarily unavailable" in text


async def test_subscription_invoice_preserves_selected_cispay_method_and_period(monkeypatch):
    _patch_guards(monkeypatch, providers)
    state = _state()
    await state.update_data(plan={"id": 5, "name": "Pro", "periods": [{"id": 9}]}, period_id=9)
    created = []

    async def fake_create(**kwargs):
        created.append(kwargs)
        return INVOICE

    monkeypatch.setattr(providers.api, "create_cispay_invoice", fake_create)
    call = _Call("pay:cispay:m:card_mir:5")

    await providers.cb_pay_cispay_method(call, state, get_translations("en"), "en")

    assert created == [{
        "telegram_id": 777,
        "plan_id": 5,
        "period_id": 9,
        "method_key": "card_mir",
    }]
    text, kwargs = call.message.edits[-1]
    assert "cisPay (CARD MIR)" in text
    assert "105.00 ₽" in text
    buttons = kwargs["reply_markup"].inline_keyboard
    assert buttons[0][0].url == INVOICE["payment_url"]
    assert buttons[1][0].callback_data == "pay:check:cispay:812:777"


async def test_legacy_cispay_card_callback_is_normalized(monkeypatch):
    _patch_guards(monkeypatch, providers)
    state = _state()
    await state.update_data(plan={"id": 5, "name": "Pro", "periods": []})
    created = []

    async def fake_create(**kwargs):
        created.append(kwargs)
        return INVOICE

    monkeypatch.setattr(providers.api, "create_cispay_invoice", fake_create)

    for legacy_key in ("mir_card", "card"):
        call = _Call(f"pay:cispay:m:{legacy_key}:5")
        await providers.cb_pay_cispay_method(call, state, get_translations("ru"), "ru")

    assert [item["method_key"] for item in created] == ["card_mir", "card_mir"]


async def test_subscription_invoice_rejects_unknown_cispay_method(monkeypatch):
    _patch_guards(monkeypatch, providers)

    async def fail(**kwargs):
        raise AssertionError("must not create an invoice")

    monkeypatch.setattr(providers.api, "create_cispay_invoice", fail)
    call = _Call("pay:cispay:m:google_pay:5")

    await providers.cb_pay_cispay_method(call, _state(), get_translations("ru"), "ru")

    assert call.alerts and call.alerts[-1][1] is True


async def test_topup_prefill_creates_cispay_invoice_with_selected_method(monkeypatch):
    _patch_guards(monkeypatch, topup)
    state = _state()
    await state.update_data(payment_methods=[_method("cispay", "card_mir", 250)], prefill_amount=180)
    created = []

    async def fake_topup(**kwargs):
        created.append(kwargs)
        return {**INVOICE, "rub_amount": "250.00", "display_amount": "262.50"}

    monkeypatch.setattr(topup.api, "create_cispay_topup", fake_topup)
    call = _Call("topup:method:cispay:card_mir")

    await topup.cb_topup_method(call, state, get_translations("en"), "en")

    assert created == [{
        "telegram_id": 777,
        "amount_rub": Decimal(250),
        "method_key": "card_mir",
    }]
    assert "minimum" in call.message.answers[0][0]
    text, kwargs = call.message.answers[-1]
    assert "cisPay (CARD MIR)" in text
    assert "262.50 ₽" in text
    assert kwargs["reply_markup"].inline_keyboard[1][0].callback_data == "pay:check:cispay:812:777"


async def test_legacy_cispay_topup_callback_is_normalized(monkeypatch):
    _patch_guards(monkeypatch, topup)
    state = _state()
    await state.update_data(payment_methods=[_method("cispay", "card_mir", 250)], prefill_amount=250)
    created = []

    async def fake_topup(**kwargs):
        created.append(kwargs)
        return INVOICE

    monkeypatch.setattr(topup.api, "create_cispay_topup", fake_topup)
    call = _Call("topup:method:cispay:mir_card")

    await topup.cb_topup_method(call, state, get_translations("en"), "en")

    assert created == [{
        "telegram_id": 777,
        "amount_rub": Decimal(250),
        "method_key": "card_mir",
    }]


async def test_cispay_crypto_invoice_shows_usd_display_amount(monkeypatch):
    _patch_guards(monkeypatch, providers)
    state = _state()
    await state.update_data(plan={"id": 5, "name": "Pro", "periods": []})
    created = []

    async def fake_create(**kwargs):
        created.append(kwargs)
        return {
            **INVOICE,
            "method_key": "crypto",
            "display_amount": "5.50",
            "display_currency": "USD",
            "markup_percent": "0",
        }

    monkeypatch.setattr(providers.api, "create_cispay_invoice", fake_create)
    call = _Call("pay:cispay:m:crypto:5")

    await providers.cb_pay_cispay_method(call, state, get_translations("en"), "en")

    assert created == [{
        "telegram_id": 777,
        "plan_id": 5,
        "period_id": None,
        "method_key": "crypto",
    }]
    text, _ = call.message.edits[-1]
    assert "cisPay (CRYPTO)" in text
    assert "5.50 USD" in text


async def test_topup_prefill_creates_cispay_crypto_invoice(monkeypatch):
    _patch_guards(monkeypatch, topup)
    state = _state()
    await state.update_data(payment_methods=[_method("cispay", "crypto", 300)], prefill_amount=180)
    created = []

    async def fake_topup(**kwargs):
        created.append(kwargs)
        return {
            **INVOICE,
            "method_key": "crypto",
            "display_amount": "3.30",
            "display_currency": "USD",
        }

    monkeypatch.setattr(topup.api, "create_cispay_topup", fake_topup)
    call = _Call("topup:method:cispay:crypto")

    await topup.cb_topup_method(call, state, get_translations("en"), "en")

    assert created == [{
        "telegram_id": 777,
        "amount_rub": Decimal(300),
        "method_key": "crypto",
    }]
    text, _ = call.message.answers[-1]
    assert "cisPay (CRYPTO)" in text
    assert "3.30 USD" in text


async def test_cispay_payment_check_shows_success_failure_and_refund(monkeypatch):
    _patch_guards(monkeypatch, providers)
    checked = []

    async def check(provider, payment_id, telegram_id):
        checked.append((provider, payment_id, telegram_id))
        return {"status": "completed", "retry_after": None, "payment_type": "balance"}

    async def get_user(telegram_id):
        return {"balance": "275.00", "subscription_expires_at": None}

    monkeypatch.setattr(providers.api, "check_payment", check)
    monkeypatch.setattr(providers.api, "get_user", get_user)
    success_call = _Call("pay:check:cispay:812:777")

    await providers.cb_check_payment(success_call, _state(), get_translations("en"))

    assert checked[-1] == ("cispay", 812, 777)
    assert "Balance topped up successfully" in success_call.message.edits[-1][0]
    assert "275.00 ₽" in success_call.message.edits[-1][0]

    async def failed(provider, payment_id, telegram_id):
        return {"status": "failed", "retry_after": None, "payment_type": "subscription"}

    monkeypatch.setattr(providers.api, "check_payment", failed)
    failed_call = _Call("pay:check:cispay:812:777")

    await providers.cb_check_payment(failed_call, _state(), get_translations("en"))

    assert "Payment was not completed" in failed_call.message.edits[-1][0]

    async def refunded(provider, payment_id, telegram_id):
        return {"status": "refunded", "retry_after": None, "payment_type": "balance"}

    async def must_not_reload_user(telegram_id):
        raise AssertionError("a refunded payment must not render a success screen")

    monkeypatch.setattr(providers.api, "check_payment", refunded)
    monkeypatch.setattr(providers.api, "get_user", must_not_reload_user)
    refunded_call = _Call("pay:check:cispay:812:777")

    await providers.cb_check_payment(refunded_call, _state(), get_translations("en"))

    assert "payment was refunded by the provider" in refunded_call.message.edits[-1][0]
