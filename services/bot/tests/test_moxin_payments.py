from decimal import Decimal

from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

from handlers.payment import common as payment_common
from handlers.payment import providers, topup
from keyboards.inline import payment_methods_keyboard, topup_methods_keyboard
from middlewares.i18n import get_translations
from services import api, payment_methods as pm
from services.api import ApiCooldownError, ApiHttpError

INVOICE = {
    "payment_id": 42,
    "payment_url": "https://moxin.io/pay/9c0526fe",
    "payment_link_id": "9c0526fe",
    "qr_data": None,
    "provider": "moxin",
    "method_key": "sbp",
    "rub_amount": "100.00",
    "display_amount": "105.00",
    "display_currency": "RUB",
    "markup_percent": "2.50",
    "recreate_after_seconds": 30,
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

def test_flat_methods_keeps_moxin_rows_in_backend_order():
    methods = [
        _method("moxin", "crypto", 300),
        _method("platega", "sbp", 10),
        _method("moxin", "sbp", 150),
    ]

    flat = pm.flat_methods(methods)

    assert [(m["kind"], m.get("method_key")) for m in flat] == [
        ("moxin", "crypto"), ("platega", None), ("moxin", "sbp"),
    ]
    assert flat[0]["min_amount_rub"] == 300


def test_flat_methods_skips_unsupported_moxin_method_key():
    assert pm.flat_methods([_method("moxin", "ru_card")]) == []


def test_moxin_min_amount_reads_selected_row():
    methods = [_method("moxin", "sbp", 150), _method("moxin", "crypto", 300)]

    assert pm.moxin_min_amount(methods, "crypto") == 300
    assert pm.moxin_min_amount(methods, "sbp") == 150
    assert pm.moxin_min_amount([], "sbp") == 0


def test_moxin_rows_do_not_merge_with_platega_for_same_method_key():
    methods = [_method("platega", "sbp", 10), _method("moxin", "sbp", 150)]

    assert pm.moxin_method(methods, "sbp")["provider"] == "moxin"
    assert pm.platega_min_amount(methods, 2) == 10


# ─── Keyboards ───────────────────────────────────────────────────────────────

def test_keyboards_preserve_provider_and_method_key():
    t = get_translations("ru")
    flat = pm.flat_methods([_method("moxin", "sbp"), _method("moxin", "crypto")], "ru")

    pay = payment_methods_keyboard(5, flat, t).inline_keyboard
    top = topup_methods_keyboard(t, flat, "ui:close").inline_keyboard

    assert [row[0].callback_data for row in pay[:2]] == ["pay:moxin:m:sbp:5", "pay:moxin:m:crypto:5"]
    assert [row[0].callback_data for row in top[:2]] == ["topup:method:moxin:sbp", "topup:method:moxin:crypto"]
    assert pay[0][0].text == "moxin-sbp-ru"


# ─── API client ──────────────────────────────────────────────────────────────

async def test_api_sends_bot_contract_bodies(monkeypatch):
    calls = []

    async def fake_post(path, data, **_kwargs):
        calls.append((path, data))
        return INVOICE

    monkeypatch.setattr(api, "_post", fake_post)

    await api.create_moxin_invoice(telegram_id=1, plan_id=2, method_key="crypto", period_id=None)
    await api.create_moxin_topup(telegram_id=1, amount_rub=Decimal(500), method_key="sbp")

    assert calls == [
        ("/api/payments/moxin/create", {"telegram_id": 1, "plan_id": 2, "period_id": None, "method_key": "crypto"}),
        ("/api/payments/moxin/topup", {"telegram_id": 1, "amount_rub": "500.00", "method_key": "sbp"}),
    ]


# ─── Formatting and errors ───────────────────────────────────────────────────

def test_moxin_amount_line_uses_rub_display_amount():
    t = get_translations("ru")
    assert payment_common._moxin_amount_line(INVOICE, t) == "105.00 ₽ (наценка 2.5%)"
    assert payment_common._moxin_amount_line(
        {**INVOICE, "display_amount": "100.00", "markup_percent": "0.00"}, t
    ) == "100.00 ₽"


def test_moxin_specific_errors_get_their_own_message():
    t = get_translations("en")
    disabled = payment_common._invoice_error_text(
        ApiHttpError(503, "/api/payments/moxin/create", "payment_method_disabled"), t,
    )
    not_configured = payment_common._invoice_error_text(
        ApiHttpError(503, "/api/payments/moxin/create", "moxin_not_configured"), t,
    )
    above_max = payment_common._invoice_error_text(
        ApiHttpError(400, "/api/payments/moxin/topup", "payment_amount_above_maximum"), t,
    )

    assert "payment method is currently unavailable" in disabled
    assert "payment service is temporarily unavailable" in not_configured
    assert "exceeds the maximum" in above_max


# ─── Subscription flow ───────────────────────────────────────────────────────

async def test_subscription_invoice_uses_selected_method_and_period(monkeypatch):
    _patch_guards(monkeypatch, providers)
    state = _state()
    await state.update_data(
        plan={"id": 5, "name": "Pro", "periods": [{"id": 9}]}, period_id=9,
    )
    created = []

    async def fake_create(**kwargs):
        created.append(kwargs)
        return INVOICE

    monkeypatch.setattr(providers.api, "create_moxin_invoice", fake_create)
    call = _Call("pay:moxin:m:crypto:5")

    await providers.cb_pay_moxin_method(call, state, get_translations("ru"), "ru")

    assert created == [{"telegram_id": 777, "plan_id": 5, "method_key": "crypto", "period_id": 9}]
    text, kwargs = call.message.edits[-1]
    assert "Moxin (CRYPTO)" in text
    assert "105.00 ₽" in text
    buttons = kwargs["reply_markup"].inline_keyboard
    assert buttons[0][0].url == INVOICE["payment_url"]
    assert buttons[1][0].callback_data == "pay:check:moxin:42:777"


async def test_subscription_invoice_rejects_unknown_method_key(monkeypatch):
    _patch_guards(monkeypatch, providers)

    async def fail(**kwargs):
        raise AssertionError("must not create an invoice")

    monkeypatch.setattr(providers.api, "create_moxin_invoice", fail)
    call = _Call("pay:moxin:m:ru_card:5")

    await providers.cb_pay_moxin_method(call, _state(), get_translations("ru"), "ru")

    assert call.alerts and call.alerts[0][1] is True


async def test_subscription_invoice_timeout_is_not_retried_or_rerouted(monkeypatch):
    _patch_guards(monkeypatch, providers)
    state = _state()
    await state.update_data(plan={"id": 5, "name": "Pro", "periods": []})
    attempts = []

    async def timeout(**kwargs):
        attempts.append(kwargs)
        raise TimeoutError()

    async def fail(**kwargs):
        raise AssertionError("must not fall through to another provider")

    monkeypatch.setattr(providers.api, "create_moxin_invoice", timeout)
    monkeypatch.setattr(providers.api, "create_platega_invoice", fail)
    monkeypatch.setattr(providers.api, "create_heleket_invoice", fail)
    call = _Call("pay:moxin:m:sbp:5")

    await providers.cb_pay_moxin_method(call, state, get_translations("en"), "en")

    assert len(attempts) == 1
    text, kwargs = call.message.edits[-1]
    assert "temporarily unavailable" in text
    assert kwargs["reply_markup"].inline_keyboard[0][0].callback_data == "plan:5"


async def test_subscription_invoice_cooldown_shows_wait(monkeypatch):
    _patch_guards(monkeypatch, providers)
    state = _state()
    await state.update_data(plan={"id": 5, "name": "Pro", "periods": []})

    async def cooldown(**kwargs):
        raise ApiCooldownError(30)

    monkeypatch.setattr(providers.api, "create_moxin_invoice", cooldown)
    call = _Call("pay:moxin:m:sbp:5")

    await providers.cb_pay_moxin_method(call, state, get_translations("ru"), "ru")

    assert call.alerts[-1] == (get_translations("ru")["payment_recreate_cooldown"].format(seconds=30), True)
    assert call.message.edits == []


# ─── Top-up flow ─────────────────────────────────────────────────────────────

async def test_topup_amount_entry_uses_moxin_minimum(monkeypatch):
    _patch_guards(monkeypatch, topup)
    state = _state()
    await state.update_data(payment_methods=[_method("moxin", "sbp", 250)])
    call = _Call("topup:method:moxin:sbp")

    await topup.cb_topup_method(call, state, get_translations("ru"), "ru")

    data = await state.get_data()
    assert (data["provider"], data["method"], data["min_amount"]) == ("moxin", "sbp", 250)
    assert "250" in call.message.edits[-1][0]


async def test_topup_prefill_creates_moxin_topup_invoice(monkeypatch):
    _patch_guards(monkeypatch, topup)
    state = _state()
    await state.update_data(
        payment_methods=[_method("moxin", "crypto", 100)], prefill_amount=180,
    )
    created = []

    async def fake_topup(**kwargs):
        created.append(kwargs)
        return {**INVOICE, "method_key": "crypto"}

    monkeypatch.setattr(topup.api, "create_moxin_topup", fake_topup)
    call = _Call("topup:method:moxin:crypto")

    await topup.cb_topup_method(call, state, get_translations("en"), "en")

    assert created == [{"telegram_id": 777, "amount_rub": Decimal(180), "method_key": "crypto"}]
    text, kwargs = call.message.answers[-1]
    assert "Moxin (CRYPTO)" in text
    assert kwargs["reply_markup"].inline_keyboard[1][0].callback_data == "pay:check:moxin:42:777"


async def test_topup_unknown_moxin_method_is_rejected(monkeypatch):
    _patch_guards(monkeypatch, topup)
    state = _state()
    await state.update_data(payment_methods=[_method("moxin", "sbp")])
    call = _Call("topup:method:moxin:crypto")

    await topup.cb_topup_method(call, state, get_translations("ru"), "ru")

    assert call.message.edits == []
    assert call.alerts[-1][1] is True


# ─── Payment check ───────────────────────────────────────────────────────────

async def test_processing_status_tells_user_not_to_pay_again(monkeypatch):
    _patch_guards(monkeypatch, providers)

    async def processing(provider, payment_id, telegram_id):
        assert (provider, payment_id, telegram_id) == ("moxin", 42, 777)
        return {"status": "processing", "retry_after": None, "payment_type": "balance"}

    monkeypatch.setattr(providers.api, "check_payment", processing)
    call = _Call("pay:check:moxin:42:777")
    t = get_translations("ru")

    await providers.cb_check_payment(call, _state(), t)

    assert call.alerts == [(t["payment_check_processing"], True)]
    assert call.message.edits == []


async def test_completed_moxin_topup_refreshes_user_balance(monkeypatch):
    _patch_guards(monkeypatch, providers)

    async def completed(provider, payment_id, telegram_id):
        assert (provider, payment_id, telegram_id) == ("moxin", 42, 777)
        return {"status": "completed", "retry_after": None, "payment_type": "balance"}

    async def user(telegram_id):
        return {"balance": "600.00", "subscription_expires_at": None}

    monkeypatch.setattr(providers.api, "check_payment", completed)
    monkeypatch.setattr(providers.api, "get_user", user)
    call = _Call("pay:check:moxin:42:777")

    await providers.cb_check_payment(call, _state(), get_translations("ru"))

    assert "600.00" in call.message.edits[-1][0]


async def test_payment_check_rejects_another_account_callback(monkeypatch):
    async def must_not_check(*args, **kwargs):
        raise AssertionError("a foreign payment callback must not reach the backend")

    monkeypatch.setattr(providers.api, "check_payment", must_not_check)
    call = _Call("pay:check:moxin:42:999")
    translations = get_translations("en")

    await providers.cb_check_payment(call, _state(), translations)

    assert call.alerts == [(translations["payment_check_other_user"], True)]
    assert call.message.edits == []


async def test_payment_check_rejects_legacy_callback_without_owner(monkeypatch):
    async def must_not_check(*args, **kwargs):
        raise AssertionError("an ownerless legacy callback must not reach the backend")

    monkeypatch.setattr(providers.api, "check_payment", must_not_check)
    call = _Call("pay:check:moxin:42")

    await providers.cb_check_payment(call, _state(), get_translations("ru"))

    assert call.message.edits == []


async def test_payment_check_rejects_banned_user_before_backend_call(monkeypatch):
    async def reject_user(*args, **kwargs):
        return False

    async def must_not_check(*args, **kwargs):
        raise AssertionError("a banned user must not reach the settlement-capable endpoint")

    monkeypatch.setattr(providers, "get_user_or_error", reject_user)
    monkeypatch.setattr(providers.api, "check_payment", must_not_check)
    call = _Call("pay:check:moxin:42:777")

    await providers.cb_check_payment(call, _state(), get_translations("ru"))

    assert call.message.edits == []


# ─── Legacy datagio buttons ───────────────────────────────────────────────────

async def test_legacy_datagio_subscription_button_creates_moxin_invoice(monkeypatch):
    _patch_guards(monkeypatch, providers)
    state = _state()
    await state.update_data(plan={"id": 5, "name": "Pro", "periods": []})

    async def fake_create(**kwargs):
        return INVOICE

    monkeypatch.setattr(providers.api, "create_moxin_invoice", fake_create)
    call = _Call("pay:datagio:m:sbp:5")

    await providers.cb_pay_moxin_method(call, state, get_translations("ru"), "ru")

    buttons = call.message.edits[-1][1]["reply_markup"].inline_keyboard
    assert buttons[1][0].callback_data == "pay:check:moxin:42:777"


async def test_legacy_datagio_topup_button_uses_moxin_method(monkeypatch):
    _patch_guards(monkeypatch, topup)
    state = _state()
    await state.update_data(payment_methods=[_method("moxin", "sbp", 250)])
    call = _Call("topup:method:datagio:sbp")

    await topup.cb_topup_method(call, state, get_translations("ru"), "ru")

    data = await state.get_data()
    assert (data["provider"], data["min_amount"]) == ("moxin", 250)


async def test_legacy_datagio_check_button_checks_moxin(monkeypatch):
    _patch_guards(monkeypatch, providers)
    checked = []

    async def pending(provider, payment_id, telegram_id):
        checked.append(provider)
        return {"status": "pending", "retry_after": None, "payment_type": "subscription"}

    monkeypatch.setattr(providers.api, "check_payment", pending)
    call = _Call("pay:check:datagio:42:777")

    await providers.cb_check_payment(call, _state(), get_translations("ru"))

    assert checked == ["moxin"]


def test_check_payment_rejects_removed_datagio_route():
    assert "datagio" not in api.PAYMENT_CHECK_PROVIDERS
    assert "moxin" in api.PAYMENT_CHECK_PROVIDERS
