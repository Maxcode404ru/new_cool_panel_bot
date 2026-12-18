from decimal import Decimal
from unittest.mock import AsyncMock

from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

from handlers.payment import common as payment_common
from handlers.payment import gifts, providers, topup
from keyboards.inline import payment_methods_keyboard, topup_methods_keyboard
from middlewares.i18n import get_translations
from services import api, payment_methods as pm
from services.api import ApiCooldownError, ApiHttpError

INVOICE = {
    "payment_id": 812,
    "payment_uuid": "fbc4dbb0-7c2a-4c19-8b4a-b3aca2fbc67e",
    "payment_url": "https://pay.anore.cc/pay/812",
    "transaction_id": "b5b773de-b7f4-4c20-93da-2ab5f8679ba5",
    "order_id": "ttx_812",
    "method_key": "yoomoney",
    "rub_amount": "100.00",
    "display_amount": "102.50",
    "display_currency": "RUB",
    "markup_percent": "2.50",
    "recreate_after_seconds": 60,
    "expires_at": "2026-12-02T16:00:00Z",
}

USER = {"telegram_id": 777, "balance": "0.00", "subscription_status": "inactive"}

PLAN = {
    "id": 1,
    "name": "STANDARD",
    "display_name": "PLUS",
    "plan_type": "periodic",
    "periods": [{"id": 11, "duration_days": 30, "price": "149.00"}],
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


# ─── Catalog ─────────────────────────────────────────────────────────────────

def test_anore_catalog_preserves_all_enabled_methods_and_order():
    methods = [
        _method("anore", "sbp", 100),
        _method("anore", "card_mir", 250),
        _method("anore", "yoomoney", 300),
        _method("anore", "crypto", 400),
    ]

    flat = pm.flat_methods(methods, "ru")

    assert [(item["kind"], item["method_key"]) for item in flat] == [
        ("anore", "sbp"),
        ("anore", "card_mir"),
        ("anore", "yoomoney"),
        ("anore", "crypto"),
    ]
    assert [item["min_amount_rub"] for item in flat] == [100, 250, 300, 400]
    assert flat[2]["name"] == "anore-yoomoney-ru"


def test_anore_catalog_skips_legacy_card_rows():
    for legacy in ("card", "mir_card"):
        assert pm.flat_methods([_method("anore", legacy)]) == []


def test_anore_method_and_minimum_accept_legacy_card_aliases():
    methods = [_method("anore", "card_mir", 250)]

    assert pm.anore_method(methods, "card")["method_key"] == "card_mir"
    assert pm.anore_method(methods, "mir_card")["method_key"] == "card_mir"
    assert pm.anore_min_amount(methods, "card") == 250
    assert pm.anore_min_amount([], "sbp") == 0


def test_anore_unknown_method_is_not_exposed():
    assert pm.flat_methods([_method("anore", "google_pay")]) == []


# ─── Keyboards ───────────────────────────────────────────────────────────────

def test_anore_keyboards_emit_new_callbacks():
    t = get_translations("en")
    methods = [
        _method("anore", "sbp"),
        _method("anore", "card_mir"),
        _method("anore", "yoomoney"),
        _method("anore", "crypto"),
    ]
    flat = pm.flat_methods(methods, "en")

    pay = payment_methods_keyboard(5, flat, t).inline_keyboard
    top = topup_methods_keyboard(t, flat, "ui:close").inline_keyboard
    gift = payment_methods_keyboard(5, flat, t, gift=True).inline_keyboard

    assert [row[0].callback_data for row in pay[:4]] == [
        "pay:anore:m:sbp:5",
        "pay:anore:m:card_mir:5",
        "pay:anore:m:yoomoney:5",
        "pay:anore:m:crypto:5",
    ]
    assert [row[0].callback_data for row in top[:4]] == [
        "topup:method:anore:sbp",
        "topup:method:anore:card_mir",
        "topup:method:anore:yoomoney",
        "topup:method:anore:crypto",
    ]
    assert [row[0].callback_data for row in gift[:4]] == [
        "gift:pay:anore:m:sbp:5",
        "gift:pay:anore:m:card_mir:5",
        "gift:pay:anore:m:yoomoney:5",
        "gift:pay:anore:m:crypto:5",
    ]


# ─── API client ──────────────────────────────────────────────────────────────

async def test_api_sends_anore_contract_bodies(monkeypatch):
    calls = []

    async def fake_post(path, data, **kwargs):
        kwargs.pop("timeout", None)
        calls.append((path, data, kwargs))
        return INVOICE

    monkeypatch.setattr(api, "_post", fake_post)

    await api.create_anore_invoice(
        telegram_id=1, plan_id=2, period_id=3, method_key="yoomoney",
    )
    await api.create_anore_invoice(
        telegram_id=1, plan_id=2, method_key="card_mir",
        is_gift=True, device_addon_quantity=0,
    )
    await api.create_anore_topup(telegram_id=1, amount_rub=Decimal("500"), method_key="sbp")
    await api.check_payment("anore", 812, telegram_id=1)

    assert calls == [
        ("/api/payments/anore/create", {
            "telegram_id": 1, "plan_id": 2, "payment_method": "yoomoney", "period_id": 3,
        }, {}),
        ("/api/payments/anore/create", {
            "telegram_id": 1, "plan_id": 2, "payment_method": "card_mir",
            "is_gift": True, "device_addon_quantity": 0,
        }, {}),
        ("/api/payments/anore/topup", {
            "telegram_id": 1, "amount_rub": "500.00", "payment_method": "sbp",
        }, {}),
        ("/api/payments/anore/check/812", {}, {"params": {"telegram_id": 1}}),
    ]
    assert "anore" in api.PAYMENT_CHECK_PROVIDERS


# ─── Formatting and errors ───────────────────────────────────────────────────

def test_anore_amount_line_uses_rub_display_amount():
    t = get_translations("ru")

    assert payment_common._anore_amount_line(INVOICE, t) == "102.50 ₽ (наценка 2.5%)"
    assert payment_common._anore_amount_line(
        {**INVOICE, "display_amount": "100.00", "markup_percent": "0.00"}, t
    ) == "100.00 ₽"
    assert payment_common._anore_amount_line(
        {**INVOICE, "display_amount": None, "rub_amount": "100.00"}, t
    ) == "100.00 ₽ (наценка 2.5%)"


def test_anore_specific_errors_get_their_own_message():
    t = get_translations("en")

    def text(detail, status=503):
        return payment_common._invoice_error_text(
            ApiHttpError(status, "/api/payments/anore/create", detail), t,
        )

    assert "payment service is temporarily unavailable" in text("anore_not_configured")
    assert "payment service is temporarily unavailable" in text("anore_configuration_error")
    assert "payment service is temporarily unavailable" in text("payment_provider_error", 502)
    assert "payment method is currently unavailable" in text("payment_provider_disabled")
    assert "payment method is currently unavailable" in text("payment_method_disabled")
    assert "below the minimum" in text("payment_amount_below_minimum", 400)
    assert "exceeds the maximum" in text("payment_amount_above_maximum", 400)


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

    monkeypatch.setattr(providers.api, "create_anore_invoice", fake_create)
    call = _Call("pay:anore:m:yoomoney:5")

    await providers.cb_pay_anore_method(call, state, get_translations("ru"), "ru")

    assert created == [{
        "telegram_id": 777,
        "plan_id": 5,
        "period_id": 9,
        "method_key": "yoomoney",
    }]
    text, kwargs = call.message.edits[-1]
    assert "Anore (YOOMONEY)" in text
    assert "102.50 ₽" in text
    buttons = kwargs["reply_markup"].inline_keyboard
    assert buttons[0][0].url == INVOICE["payment_url"]
    assert buttons[1][0].callback_data == "pay:check:anore:812:777"


async def test_legacy_anore_card_callbacks_are_normalized(monkeypatch):
    _patch_guards(monkeypatch, providers)
    state = _state()
    await state.update_data(plan={"id": 5, "name": "Pro", "periods": []})
    created = []

    async def fake_create(**kwargs):
        created.append(kwargs)
        return INVOICE

    monkeypatch.setattr(providers.api, "create_anore_invoice", fake_create)

    for legacy_key in ("mir_card", "card"):
        call = _Call(f"pay:anore:m:{legacy_key}:5")
        await providers.cb_pay_anore_method(call, state, get_translations("ru"), "ru")

    assert [item["method_key"] for item in created] == ["card_mir", "card_mir"]


async def test_subscription_invoice_rejects_unknown_method(monkeypatch):
    _patch_guards(monkeypatch, providers)

    async def fail(**kwargs):
        raise AssertionError("must not create an invoice")

    monkeypatch.setattr(providers.api, "create_anore_invoice", fail)
    call = _Call("pay:anore:m:google_pay:5")

    await providers.cb_pay_anore_method(call, _state(), get_translations("ru"), "ru")

    assert call.alerts and call.alerts[-1][1] is True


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

    monkeypatch.setattr(providers.api, "create_anore_invoice", timeout)
    monkeypatch.setattr(providers.api, "create_platega_invoice", fail)
    monkeypatch.setattr(providers.api, "create_heleket_invoice", fail)
    call = _Call("pay:anore:m:sbp:5")

    await providers.cb_pay_anore_method(call, state, get_translations("en"), "en")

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

    monkeypatch.setattr(providers.api, "create_anore_invoice", cooldown)
    call = _Call("pay:anore:m:sbp:5")

    await providers.cb_pay_anore_method(call, state, get_translations("ru"), "ru")

    assert call.alerts[-1] == (
        get_translations("ru")["payment_recreate_cooldown"].format(seconds=30), True,
    )
    assert call.message.edits == []


# ─── Top-up flow ─────────────────────────────────────────────────────────────

async def test_topup_amount_entry_uses_anore_minimum(monkeypatch):
    _patch_guards(monkeypatch, topup)
    state = _state()
    await state.update_data(payment_methods=[_method("anore", "yoomoney", 250)])
    call = _Call("topup:method:anore:yoomoney")

    await topup.cb_topup_method(call, state, get_translations("ru"), "ru")

    data = await state.get_data()
    assert (data["provider"], data["method"], data["min_amount"]) == (
        "anore", "yoomoney", 250,
    )
    assert "250" in call.message.edits[-1][0]


async def test_topup_prefill_creates_anore_invoice(monkeypatch):
    _patch_guards(monkeypatch, topup)
    state = _state()
    await state.update_data(payment_methods=[_method("anore", "card_mir", 250)], prefill_amount=180)
    created = []

    async def fake_topup(**kwargs):
        created.append(kwargs)
        return {**INVOICE, "method_key": "card_mir"}

    monkeypatch.setattr(topup.api, "create_anore_topup", fake_topup)
    call = _Call("topup:method:anore:card_mir")

    await topup.cb_topup_method(call, state, get_translations("en"), "en")

    assert created == [{
        "telegram_id": 777,
        "amount_rub": Decimal(250),
        "method_key": "card_mir",
    }]
    assert "minimum" in call.message.answers[0][0]
    text, kwargs = call.message.answers[-1]
    assert "Anore (CARD MIR)" in text
    assert "102.50 ₽" in text
    assert kwargs["reply_markup"].inline_keyboard[1][0].callback_data == "pay:check:anore:812:777"


async def test_legacy_anore_topup_callback_is_normalized(monkeypatch):
    _patch_guards(monkeypatch, topup)
    state = _state()
    await state.update_data(payment_methods=[_method("anore", "card_mir", 250)], prefill_amount=250)
    created = []

    async def fake_topup(**kwargs):
        created.append(kwargs)
        return INVOICE

    monkeypatch.setattr(topup.api, "create_anore_topup", fake_topup)
    call = _Call("topup:method:anore:mir_card")

    await topup.cb_topup_method(call, state, get_translations("en"), "en")

    assert created == [{
        "telegram_id": 777,
        "amount_rub": Decimal(250),
        "method_key": "card_mir",
    }]


async def test_topup_unknown_anore_method_is_rejected(monkeypatch):
    _patch_guards(monkeypatch, topup)
    state = _state()
    await state.update_data(payment_methods=[_method("anore", "sbp")])

    async def fail(**kwargs):
        raise AssertionError("a method missing from the catalog must not create an invoice")

    monkeypatch.setattr(topup.api, "create_anore_topup", fail)
    call = _Call("topup:method:anore:google_pay")

    await topup.cb_topup_method(call, state, get_translations("ru"), "ru")

    assert call.message.edits == []
    assert call.alerts[-1][1] is True


# ─── Gift flow ───────────────────────────────────────────────────────────────

async def test_gift_anore_invoice_sends_gift_fields(monkeypatch):
    state = _state()
    await state.update_data(
        gift_flow=True, plan=PLAN, period_id=11, payment_back_callback="gift:plan:1",
    )
    call = _Call("gift:pay:anore:m:card_mir:1")
    _patch_guards(monkeypatch, gifts)
    _patch_guards(monkeypatch, providers)
    monkeypatch.setattr(
        providers.api, "create_anore_invoice", AsyncMock(return_value=INVOICE),
    )
    t = get_translations("ru")

    await gifts.cb_gift_anore(call, state, t, "ru")

    providers.api.create_anore_invoice.assert_awaited_once_with(
        telegram_id=777, plan_id=1, period_id=11, method_key="card_mir",
        is_gift=True, device_addon_quantity=0,
    )
    text = call.message.edits[-1][0]
    assert text.startswith(t["gift_marker"].format(e_gift=providers.e("promo")))
    buttons = call.message.edits[-1][1]["reply_markup"].inline_keyboard
    assert buttons[1][0].callback_data == "pay:check:anore:812:777"


async def test_gift_anore_rejects_unknown_method(monkeypatch):
    state = _state()
    await state.update_data(gift_flow=True, plan=PLAN, period_id=11)
    _patch_guards(monkeypatch, gifts)

    async def fail(**kwargs):
        raise AssertionError("must not create an invoice")

    monkeypatch.setattr(providers.api, "create_anore_invoice", fail)
    call = _Call("gift:pay:anore:m:google_pay:1")

    await gifts.cb_gift_anore(call, state, get_translations("ru"), "ru")

    assert call.alerts and call.alerts[-1][1] is True


# ─── Payment check ───────────────────────────────────────────────────────────

async def test_anore_failed_check_uses_common_failure_message(monkeypatch):
    _patch_guards(monkeypatch, providers)

    async def failed(provider, payment_id, telegram_id):
        assert (provider, payment_id, telegram_id) == ("anore", 812, 777)
        return {"status": "failed", "retry_after": None, "payment_type": "balance"}

    async def must_not_reload_user(telegram_id):
        raise AssertionError("a failed payment must not render a success screen")

    monkeypatch.setattr(providers.api, "check_payment", failed)
    monkeypatch.setattr(providers.api, "get_user", must_not_reload_user)
    call = _Call("pay:check:anore:812:777")
    t = get_translations("ru")

    await providers.cb_check_payment(call, _state(), t)

    assert call.message.edits[-1][0] == t["payment_check_failed"].format(e_no=providers.e("error"))


async def test_anore_completed_subscription_check_refreshes_profile(monkeypatch):
    _patch_guards(monkeypatch, providers)

    async def completed(provider, payment_id, telegram_id):
        assert (provider, payment_id, telegram_id) == ("anore", 812, 777)
        return {"status": "completed", "retry_after": None, "payment_type": "subscription"}

    async def user(telegram_id):
        return {"balance": "0.00", "subscription_expires_at": "2026-11-21T12:00:00+00:00"}

    monkeypatch.setattr(providers.api, "check_payment", completed)
    monkeypatch.setattr(providers.api, "get_user", user)
    call = _Call("pay:check:anore:812:777")

    await providers.cb_check_payment(call, _state(), get_translations("ru"))

    assert "21.11.2026" in call.message.edits[-1][0]


async def test_anore_payment_check_rejects_another_account_callback(monkeypatch):
    async def must_not_check(*args, **kwargs):
        raise AssertionError("a foreign payment callback must not reach the backend")

    monkeypatch.setattr(providers.api, "check_payment", must_not_check)
    call = _Call("pay:check:anore:812:999")
    t = get_translations("en")

    await providers.cb_check_payment(call, _state(), t)

    assert call.alerts == [(t["payment_check_other_user"], True)]
    assert call.message.edits == []


async def test_anore_pending_check_keeps_payment_open(monkeypatch):
    _patch_guards(monkeypatch, providers)

    async def pending(provider, payment_id, telegram_id):
        assert (provider, payment_id, telegram_id) == ("anore", 812, 777)
        return {"status": "pending", "retry_after": None, "payment_type": "subscription"}

    monkeypatch.setattr(providers.api, "check_payment", pending)
    call = _Call("pay:check:anore:812:777")
    t = get_translations("en")

    await providers.cb_check_payment(call, _state(), t)

    assert call.alerts == [(t["payment_check_pending"], True)]
    assert call.message.edits == []
