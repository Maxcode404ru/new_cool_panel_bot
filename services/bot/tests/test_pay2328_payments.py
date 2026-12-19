from decimal import Decimal
import logging

from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

from handlers.payment import common as payment_common
from handlers.payment import providers, topup
from keyboards.inline import payment_methods_keyboard, topup_methods_keyboard
from middlewares.i18n import get_translations
from services import api, payment_methods as pm
from services.api import ApiCooldownError, ApiHttpError
from utils import error_log

INVOICE = {
    "payment_id": 812,
    "payment_uuid": "fbc4dbb0-7c2a-4c19-8b4a-b3aca2fbc67e",
    "payment_url": "https://2328.io/pay/7b3eeea4-9ca6-4a64-a7b4-19c16939a1c6",
    "provider_uuid": "7b3eeea4-9ca6-4a64-a7b4-19c16939a1c6",
    "qr_data": None,
    "provider": "2328pay",
    "method_key": "crypto",
    "rub_amount": "100.00",
    "display_amount": None,
    "display_currency": None,
    "markup_percent": "2.50",
    "recreate_after_seconds": 60,
    "expires_at": None,
}


def _method(provider, key, min_amount=100):
    return {
        "provider": provider,
        "method_key": key,
        "min_amount_rub": min_amount,
        "display_name": key.upper(),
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


# ─── Catalog ─────────────────────────────────────────────────────────────────

def test_flat_methods_keeps_pay2328_row_in_backend_order():
    methods = [_method("platega", "sbp", 10), _method("2328pay", "crypto", 300), _method("moxin", "sbp")]

    flat = pm.flat_methods(methods)

    assert [(m["kind"], m.get("method_key")) for m in flat] == [
        ("platega", None), ("2328pay", "crypto"), ("moxin", "sbp"),
    ]
    assert flat[1]["min_amount_rub"] == 300


def test_flat_methods_skips_unsupported_pay2328_method_key():
    assert pm.flat_methods([_method("2328pay", "sbp")]) == []


def test_pay2328_min_amount_reads_crypto_row():
    assert pm.pay2328_min_amount([_method("2328pay", "crypto", 250)]) == 250
    assert pm.pay2328_min_amount([_method("moxin", "crypto", 250)]) == 0


# ─── Keyboards ───────────────────────────────────────────────────────────────

def test_keyboards_carry_pay2328_callbacks():
    t = get_translations("ru")
    flat = pm.flat_methods([_method("2328pay", "crypto")], "ru")

    pay = payment_methods_keyboard(5, flat, t).inline_keyboard
    top = topup_methods_keyboard(t, flat, "ui:close").inline_keyboard

    assert pay[0][0].callback_data == "pay:2328pay:m:crypto:5"
    assert top[0][0].callback_data == "topup:method:2328pay:crypto"
    assert pay[0][0].text == "2328pay-crypto-ru"


# ─── API client ──────────────────────────────────────────────────────────────

async def test_api_sends_pay2328_bot_contract_bodies(monkeypatch):
    calls = []

    async def fake_post(path, data, *, params=None, **_kwargs):
        calls.append((path, data, params))
        return INVOICE

    monkeypatch.setattr(api, "_post", fake_post)

    await api.create_pay2328_invoice(telegram_id=1, plan_id=2, period_id=None)
    await api.create_pay2328_invoice(telegram_id=1, plan_id=2, period_id=3)
    await api.create_pay2328_topup(telegram_id=1, amount_rub=Decimal(500))
    await api.check_payment("2328pay", 812, telegram_id=1)

    assert calls == [
        ("/api/payments/2328pay/create", {"telegram_id": 1, "plan_id": 2}, None),
        ("/api/payments/2328pay/create", {"telegram_id": 1, "plan_id": 2, "period_id": 3}, None),
        ("/api/payments/2328pay/topup", {"telegram_id": 1, "amount_rub": "500.00"}, None),
        ("/api/payments/2328pay/check/812", {}, {"telegram_id": 1}),
    ]


# ─── Formatting and errors ───────────────────────────────────────────────────

def test_pay2328_amount_line_hides_missing_crypto_estimate():
    t = get_translations("ru")

    assert payment_common._pay2328_amount_line(INVOICE, t) == "100.00 ₽ (наценка 2.5%)"
    assert payment_common._pay2328_amount_line(
        {**INVOICE, "display_amount": "1.31", "display_currency": None, "markup_percent": "0"}, t
    ) == "100.00 ₽"


def test_pay2328_amount_line_shows_selected_direction():
    t = get_translations("en")
    result = {**INVOICE, "display_amount": "1.31", "display_currency": "USDT"}

    assert payment_common._pay2328_amount_line(result, t) == "100.00 ₽ → 1.31 USDT (markup 2.5%)"


def test_pay2328_specific_errors_get_their_own_message():
    t = get_translations("en")

    def text(detail, status=503):
        return payment_common._invoice_error_text(ApiHttpError(status, "/api/payments/2328pay/create", detail), t)

    assert "payment service is temporarily unavailable" in text("2328pay_not_configured")
    assert "payment service is temporarily unavailable" in text("2328pay_configuration_error")
    assert "payment method is currently unavailable" in text("payment_provider_disabled")
    assert "payment method is currently unavailable" in text("payment_method_disabled")
    assert "below the minimum" in text("payment_amount_below_minimum", 400)
    assert "exceeds the maximum" in text("payment_amount_above_maximum", 400)


# ─── Subscription flow ───────────────────────────────────────────────────────

async def test_subscription_invoice_uses_selected_period(monkeypatch):
    _patch_guards(monkeypatch, providers)
    state = _state()
    await state.update_data(plan={"id": 5, "name": "Pro", "periods": [{"id": 9}]}, period_id=9)
    created = []

    async def fake_create(**kwargs):
        created.append(kwargs)
        return INVOICE

    monkeypatch.setattr(providers.api, "create_pay2328_invoice", fake_create)
    call = _Call("pay:2328pay:m:crypto:5")

    await providers.cb_pay_pay2328_method(call, state, get_translations("ru"), "ru")

    assert created == [{"telegram_id": 777, "plan_id": 5, "period_id": 9}]
    text, kwargs = call.message.edits[-1]
    assert "2328 Pay (CRYPTO)" in text
    assert "100.00 ₽" in text
    buttons = kwargs["reply_markup"].inline_keyboard
    assert buttons[0][0].url == INVOICE["payment_url"]
    assert buttons[1][0].callback_data == "pay:check:2328pay:812:777"
    assert call.message.photos == []


async def test_subscription_invoice_rejects_unknown_method_key(monkeypatch):
    _patch_guards(monkeypatch, providers)

    async def fail(**kwargs):
        raise AssertionError("must not create an invoice")

    monkeypatch.setattr(providers.api, "create_pay2328_invoice", fail)
    call = _Call("pay:2328pay:m:sbp:5")

    await providers.cb_pay_pay2328_method(call, _state(), get_translations("ru"), "ru")

    assert call.alerts and call.alerts[0][1] is True


async def test_disabled_provider_shows_method_unavailable(monkeypatch):
    _patch_guards(monkeypatch, providers)
    state = _state()
    await state.update_data(plan={"id": 5, "name": "Pro", "periods": []})

    async def disabled(**kwargs):
        raise ApiHttpError(503, "/api/payments/2328pay/create", "payment_provider_disabled")

    monkeypatch.setattr(providers.api, "create_pay2328_invoice", disabled)
    call = _Call("pay:2328pay:m:crypto:5")

    await providers.cb_pay_pay2328_method(call, state, get_translations("en"), "en")

    text, kwargs = call.message.edits[-1]
    assert "payment method is currently unavailable" in text
    assert kwargs["reply_markup"].inline_keyboard[0][0].callback_data == "plan:5"


async def test_provider_502_logs_one_warning_and_keeps_provider_notice(monkeypatch, caplog):
    _patch_guards(monkeypatch, providers)
    state = _state()
    await state.update_data(plan={"id": 5, "name": "Pro", "periods": []})
    error_log._buffer.clear()
    error_log._warning_buffer.clear()
    reporter = error_log.ErrorReporter()
    reporter.start()

    async def provider_failure(**kwargs):
        raise ApiHttpError(
            502,
            "/api/payments/2328pay/create",
            "payment_provider_error",
            "E2023",
        )

    monkeypatch.setattr(providers.api, "create_pay2328_invoice", provider_failure)
    call = _Call("pay:2328pay:m:crypto:5")
    try:
        with caplog.at_level(logging.WARNING, logger="handlers.payment.common"):
            await providers.cb_pay_pay2328_method(
                call, state, get_translations("en"), "en",
            )

        records = [
            record for record in caplog.records
            if record.name == "handlers.payment.common"
            and record.levelno == logging.WARNING
        ]
        assert len(records) == 1
        assert "provider=2328pay" in records[0].message
        assert "E2023" in records[0].message

        text, _ = call.message.edits[-1]
        assert "payment service is temporarily unavailable" in text
        assert error_log._buffer.snapshot() == ([], 0)
        warnings, _ = error_log._warning_buffer.snapshot()
        assert any("payment provider failure" in item.text for item in warnings)
    finally:
        reporter.stop()
        error_log._buffer.clear()
        error_log._warning_buffer.clear()


async def test_subscription_invoice_cooldown_shows_wait(monkeypatch):
    _patch_guards(monkeypatch, providers)
    state = _state()
    await state.update_data(plan={"id": 5, "name": "Pro", "periods": []})

    async def cooldown(**kwargs):
        raise ApiCooldownError(45)

    monkeypatch.setattr(providers.api, "create_pay2328_invoice", cooldown)
    call = _Call("pay:2328pay:m:crypto:5")

    await providers.cb_pay_pay2328_method(call, state, get_translations("ru"), "ru")

    assert call.alerts[-1] == (get_translations("ru")["payment_recreate_cooldown"].format(seconds=45), True)
    assert call.message.edits == []


# ─── Top-up flow ─────────────────────────────────────────────────────────────

async def test_topup_amount_entry_uses_pay2328_minimum(monkeypatch):
    _patch_guards(monkeypatch, topup)
    state = _state()
    await state.update_data(payment_methods=[_method("2328pay", "crypto", 250)])
    call = _Call("topup:method:2328pay:crypto")

    await topup.cb_topup_method(call, state, get_translations("ru"), "ru")

    data = await state.get_data()
    assert (data["provider"], data["method"], data["min_amount"]) == ("2328pay", "crypto", 250)
    assert "250" in call.message.edits[-1][0]


async def test_topup_prefill_creates_pay2328_topup_invoice(monkeypatch):
    _patch_guards(monkeypatch, topup)
    state = _state()
    await state.update_data(payment_methods=[_method("2328pay", "crypto", 100)], prefill_amount=180)
    created = []

    async def fake_topup(**kwargs):
        created.append(kwargs)
        return {**INVOICE, "rub_amount": "180.00"}

    monkeypatch.setattr(topup.api, "create_pay2328_topup", fake_topup)
    call = _Call("topup:method:2328pay:crypto")

    await topup.cb_topup_method(call, state, get_translations("en"), "en")

    assert created == [{"telegram_id": 777, "amount_rub": Decimal(180)}]
    text, kwargs = call.message.answers[-1]
    assert "2328 Pay (CRYPTO)" in text
    assert "180.00 ₽" in text
    assert kwargs["reply_markup"].inline_keyboard[1][0].callback_data == "pay:check:2328pay:812:777"


async def test_topup_disabled_pay2328_method_is_rejected(monkeypatch):
    _patch_guards(monkeypatch, topup)
    state = _state()
    await state.update_data(payment_methods=[_method("moxin", "crypto")])

    async def fail(**kwargs):
        raise AssertionError("a method missing from the catalog must not create an invoice")

    monkeypatch.setattr(topup.api, "create_pay2328_topup", fail)
    call = _Call("topup:method:2328pay:crypto")

    await topup.cb_topup_method(call, state, get_translations("ru"), "ru")

    assert call.message.edits == []
    assert call.alerts[-1][1] is True


# ─── Payment check ───────────────────────────────────────────────────────────

async def test_completed_pay2328_subscription_check(monkeypatch):
    _patch_guards(monkeypatch, providers)

    async def completed(provider, payment_id, telegram_id):
        assert (provider, payment_id, telegram_id) == ("2328pay", 812, 777)
        return {"status": "completed", "retry_after": None, "payment_type": "subscription"}

    async def user(telegram_id):
        return {"balance": "0.00", "subscription_expires_at": "2026-11-21T12:00:00+00:00"}

    monkeypatch.setattr(providers.api, "check_payment", completed)
    monkeypatch.setattr(providers.api, "get_user", user)
    call = _Call("pay:check:2328pay:812:777")

    await providers.cb_check_payment(call, _state(), get_translations("ru"))

    assert "21.11.2026" in call.message.edits[-1][0]


async def test_wrong_amount_pay2328_check_does_not_activate(monkeypatch):
    _patch_guards(monkeypatch, providers)

    async def underpaid(provider, payment_id, telegram_id):
        return {"status": "wrong_amount", "retry_after": None, "payment_type": "subscription"}

    async def must_not_load_user(telegram_id):
        raise AssertionError("an underpaid invoice must not render a success screen")

    monkeypatch.setattr(providers.api, "check_payment", underpaid)
    monkeypatch.setattr(providers.api, "get_user", must_not_load_user)
    call = _Call("pay:check:2328pay:812:777")
    t = get_translations("en")

    await providers.cb_check_payment(call, _state(), t)

    assert call.message.edits[-1][0] == t["payment_wrong_amount"].format(e_warn=payment_common.e("error"))


async def test_pay2328_check_cooldown_shows_retry_after(monkeypatch):
    _patch_guards(monkeypatch, providers)

    async def cooldown(provider, payment_id, telegram_id):
        return {"status": "cooldown", "retry_after": 12, "payment_type": None}

    monkeypatch.setattr(providers.api, "check_payment", cooldown)
    call = _Call("pay:check:2328pay:812:777")
    t = get_translations("ru")

    await providers.cb_check_payment(call, _state(), t)

    assert call.alerts == [(t["payment_check_cooldown"].format(seconds=12), True)]
    assert call.message.edits == []


# ─── Legacy pay2328 buttons ──────────────────────────────────────────────────

async def test_legacy_pay2328_subscription_button_creates_2328pay_invoice(monkeypatch):
    _patch_guards(monkeypatch, providers)
    state = _state()
    await state.update_data(plan={"id": 5, "name": "Pro", "periods": []})

    async def fake_create(**kwargs):
        return INVOICE

    monkeypatch.setattr(providers.api, "create_pay2328_invoice", fake_create)
    call = _Call("pay:pay2328:m:crypto:5")

    await providers.cb_pay_pay2328_method(call, state, get_translations("ru"), "ru")

    buttons = call.message.edits[-1][1]["reply_markup"].inline_keyboard
    assert buttons[1][0].callback_data == "pay:check:2328pay:812:777"


async def test_legacy_pay2328_topup_button_uses_2328pay_method(monkeypatch):
    _patch_guards(monkeypatch, topup)
    state = _state()
    await state.update_data(payment_methods=[_method("2328pay", "crypto", 250)])
    call = _Call("topup:method:pay2328:crypto")

    await topup.cb_topup_method(call, state, get_translations("ru"), "ru")

    data = await state.get_data()
    assert (data["provider"], data["min_amount"]) == ("2328pay", 250)


async def test_legacy_pay2328_check_button_checks_2328pay(monkeypatch):
    _patch_guards(monkeypatch, providers)
    checked = []

    async def pending(provider, payment_id, telegram_id):
        checked.append(provider)
        return {"status": "pending", "retry_after": None, "payment_type": "subscription"}

    monkeypatch.setattr(providers.api, "check_payment", pending)
    call = _Call("pay:check:pay2328:812:777")

    await providers.cb_check_payment(call, _state(), get_translations("ru"))

    assert checked == ["2328pay"]


def test_check_payment_rejects_removed_pay2328_route():
    assert "pay2328" not in api.PAYMENT_CHECK_PROVIDERS
    assert "2328pay" in api.PAYMENT_CHECK_PROVIDERS
