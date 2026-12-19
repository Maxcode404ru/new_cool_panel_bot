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
    "payment_url": "https://pay.rollypay.io/pay/tok_812",
    "transaction_id": "pay_a1b2c3d4-e5f6-7890-abcd-ef1234567890",
    "order_id": "ttx_812",
    "method_key": "sbp",
    "rub_amount": "100.00",
    "display_amount": "102.50",
    "display_currency": "RUB",
    "markup_percent": "2.50",
    "recreate_after_seconds": 60,
    "expires_at": "2026-12-16T12:30:00Z",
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

def test_rollypay_catalog_preserves_all_enabled_methods_and_order():
    methods = [
        _method("rollypay", "sbp", 100),
        _method("rollypay", "card_mir", 250),
        _method("rollypay", "crypto", 400),
    ]

    flat = pm.flat_methods(methods, "ru")

    assert [(item["kind"], item["method_key"]) for item in flat] == [
        ("rollypay", "sbp"),
        ("rollypay", "card_mir"),
        ("rollypay", "crypto"),
    ]
    assert [item["min_amount_rub"] for item in flat] == [100, 250, 400]
    assert flat[1]["name"] == "rollypay-card_mir-ru"


def test_rollypay_catalog_skips_legacy_card_rows():
    for legacy in ("card", "mir_card"):
        assert pm.flat_methods([_method("rollypay", legacy)]) == []


def test_rollypay_method_and_minimum_accept_legacy_card_aliases():
    methods = [_method("rollypay", "card_mir", 250)]

    assert pm.rollypay_method(methods, "card")["method_key"] == "card_mir"
    assert pm.rollypay_method(methods, "mir_card")["method_key"] == "card_mir"
    assert pm.rollypay_min_amount(methods, "card") == 250
    assert pm.rollypay_min_amount([], "sbp") == 0


def test_rollypay_unknown_method_is_not_exposed():
    assert pm.flat_methods([_method("rollypay", "google_pay")]) == []


# ─── Keyboards ───────────────────────────────────────────────────────────────

def test_rollypay_keyboards_emit_canonical_callbacks():
    t = get_translations("en")
    methods = [
        _method("rollypay", "sbp"),
        _method("rollypay", "card_mir"),
        _method("rollypay", "crypto"),
    ]
    flat = pm.flat_methods(methods, "en")

    pay = payment_methods_keyboard(5, flat, t).inline_keyboard
    top = topup_methods_keyboard(t, flat, "ui:close").inline_keyboard
    gift = payment_methods_keyboard(5, flat, t, gift=True).inline_keyboard

    assert [row[0].callback_data for row in pay[:3]] == [
        "pay:rollypay:m:sbp:5",
        "pay:rollypay:m:card_mir:5",
        "pay:rollypay:m:crypto:5",
    ]
    assert [row[0].callback_data for row in top[:3]] == [
        "topup:method:rollypay:sbp",
        "topup:method:rollypay:card_mir",
        "topup:method:rollypay:crypto",
    ]
    assert [row[0].callback_data for row in gift[:3]] == [
        "gift:pay:rollypay:m:sbp:5",
        "gift:pay:rollypay:m:card_mir:5",
        "gift:pay:rollypay:m:crypto:5",
    ]


# ─── API client ──────────────────────────────────────────────────────────────

async def test_api_sends_rollypay_contract_bodies(monkeypatch):
    calls = []

    async def fake_post(path, data, **kwargs):
        kwargs.pop("timeout", None)
        calls.append((path, data, kwargs))
        return INVOICE

    monkeypatch.setattr(api, "_post", fake_post)

    await api.create_rollypay_invoice(
        telegram_id=1, plan_id=2, period_id=3, method_key="sbp",
    )
    await api.create_rollypay_invoice(
        telegram_id=1, plan_id=2, method_key="card_mir",
        is_gift=True, device_addon_quantity=0,
    )
    await api.create_rollypay_topup(telegram_id=1, amount_rub=Decimal("500"), method_key="crypto")
    await api.check_payment("rollypay", 812, telegram_id=1)

    assert calls == [
        ("/api/payments/rollypay/create", {
            "telegram_id": 1, "plan_id": 2, "payment_method": "sbp", "period_id": 3,
        }, {}),
        ("/api/payments/rollypay/create", {
            "telegram_id": 1, "plan_id": 2, "payment_method": "card_mir",
            "is_gift": True, "device_addon_quantity": 0,
        }, {}),
        ("/api/payments/rollypay/topup", {
            "telegram_id": 1, "amount_rub": "500.00", "payment_method": "crypto",
        }, {}),
        ("/api/payments/rollypay/check/812", {}, {"params": {"telegram_id": 1}}),
    ]
    assert "rollypay" in api.PAYMENT_CHECK_PROVIDERS


# ─── Formatting and errors ───────────────────────────────────────────────────

def test_rollypay_amount_line_uses_rub_display_amount():
    t = get_translations("ru")

    assert payment_common._rollypay_amount_line(INVOICE, t) == "102.50 ₽ (наценка 2.5%)"
    assert payment_common._rollypay_amount_line(
        {**INVOICE, "display_amount": "100.00", "markup_percent": "0.00"}, t
    ) == "100.00 ₽"


def test_rollypay_specific_errors_get_their_own_message():
    t = get_translations("en")

    def text(detail, status=503):
        return payment_common._invoice_error_text(
            ApiHttpError(status, "/api/payments/rollypay/create", detail), t,
        )

    assert "payment service is temporarily unavailable" in text("rollypay_not_configured")
    assert "payment service is temporarily unavailable" in text("rollypay_configuration_error")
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

    monkeypatch.setattr(providers.api, "create_rollypay_invoice", fake_create)
    call = _Call("pay:rollypay:m:sbp:5")

    await providers.cb_pay_rollypay_method(call, state, get_translations("ru"), "ru")

    assert created == [{
        "telegram_id": 777,
        "plan_id": 5,
        "period_id": 9,
        "method_key": "sbp",
    }]
    text, kwargs = call.message.edits[-1]
    assert "RollyPay (SBP)" in text
    assert "102.50 ₽" in text
    buttons = kwargs["reply_markup"].inline_keyboard
    assert buttons[0][0].url == INVOICE["payment_url"]
    assert buttons[1][0].callback_data == "pay:check:rollypay:812:777"


async def test_legacy_rollypay_card_callbacks_are_normalized(monkeypatch):
    _patch_guards(monkeypatch, providers)
    state = _state()
    await state.update_data(plan={"id": 5, "name": "Pro", "periods": []})
    created = []

    async def fake_create(**kwargs):
        created.append(kwargs)
        return INVOICE

    monkeypatch.setattr(providers.api, "create_rollypay_invoice", fake_create)

    for legacy_key in ("mir_card", "card"):
        call = _Call(f"pay:rollypay:m:{legacy_key}:5")
        await providers.cb_pay_rollypay_method(call, state, get_translations("ru"), "ru")

    assert [item["method_key"] for item in created] == ["card_mir", "card_mir"]


async def test_subscription_invoice_rejects_unknown_method(monkeypatch):
    _patch_guards(monkeypatch, providers)

    async def fail(**kwargs):
        raise AssertionError("must not create an invoice")

    monkeypatch.setattr(providers.api, "create_rollypay_invoice", fail)
    call = _Call("pay:rollypay:m:google_pay:5")

    await providers.cb_pay_rollypay_method(call, _state(), get_translations("ru"), "ru")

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

    monkeypatch.setattr(providers.api, "create_rollypay_invoice", timeout)
    monkeypatch.setattr(providers.api, "create_anore_invoice", fail)
    call = _Call("pay:rollypay:m:sbp:5")

    await providers.cb_pay_rollypay_method(call, state, get_translations("en"), "en")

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

    monkeypatch.setattr(providers.api, "create_rollypay_invoice", cooldown)
    call = _Call("pay:rollypay:m:sbp:5")

    await providers.cb_pay_rollypay_method(call, state, get_translations("ru"), "ru")

    assert call.alerts[-1] == (
        get_translations("ru")["payment_recreate_cooldown"].format(seconds=30), True,
    )
    assert call.message.edits == []


# ─── Top-up flow ─────────────────────────────────────────────────────────────

async def test_topup_amount_entry_uses_rollypay_minimum(monkeypatch):
    _patch_guards(monkeypatch, topup)
    state = _state()
    await state.update_data(payment_methods=[_method("rollypay", "crypto", 250)])
    call = _Call("topup:method:rollypay:crypto")

    await topup.cb_topup_method(call, state, get_translations("ru"), "ru")

    data = await state.get_data()
    assert (data["provider"], data["method"], data["min_amount"]) == (
        "rollypay", "crypto", 250,
    )
    assert "250" in call.message.edits[-1][0]


async def test_topup_without_backend_minimum_does_not_prompt_for_one(monkeypatch):
    _patch_guards(monkeypatch, topup)
    state = _state()
    await state.update_data(payment_methods=[_method("rollypay", "sbp", 0)])
    call = _Call("topup:method:rollypay:sbp")

    await topup.cb_topup_method(call, state, get_translations("ru"), "ru")

    text = call.message.edits[-1][0]
    assert "минимум" not in text.lower()
    assert (await state.get_data())["min_amount"] == 0


async def test_topup_prefill_creates_rollypay_invoice(monkeypatch):
    _patch_guards(monkeypatch, topup)
    state = _state()
    await state.update_data(payment_methods=[_method("rollypay", "card_mir", 250)], prefill_amount=180)
    created = []

    async def fake_topup(**kwargs):
        created.append(kwargs)
        return {**INVOICE, "method_key": "card_mir"}

    monkeypatch.setattr(topup.api, "create_rollypay_topup", fake_topup)
    call = _Call("topup:method:rollypay:card_mir")

    await topup.cb_topup_method(call, state, get_translations("en"), "en")

    assert created == [{
        "telegram_id": 777,
        "amount_rub": Decimal(250),
        "method_key": "card_mir",
    }]
    assert "minimum" in call.message.answers[0][0]
    text, kwargs = call.message.answers[-1]
    assert "RollyPay (CARD MIR)" in text
    assert "102.50 ₽" in text
    assert kwargs["reply_markup"].inline_keyboard[1][0].callback_data == "pay:check:rollypay:812:777"


async def test_legacy_rollypay_topup_callback_is_normalized(monkeypatch):
    _patch_guards(monkeypatch, topup)
    state = _state()
    await state.update_data(payment_methods=[_method("rollypay", "card_mir", 250)], prefill_amount=250)
    created = []

    async def fake_topup(**kwargs):
        created.append(kwargs)
        return INVOICE

    monkeypatch.setattr(topup.api, "create_rollypay_topup", fake_topup)
    call = _Call("topup:method:rollypay:mir_card")

    await topup.cb_topup_method(call, state, get_translations("en"), "en")

    assert created == [{
        "telegram_id": 777,
        "amount_rub": Decimal(250),
        "method_key": "card_mir",
    }]


async def test_topup_unknown_rollypay_method_is_rejected(monkeypatch):
    _patch_guards(monkeypatch, topup)
    state = _state()
    await state.update_data(payment_methods=[_method("rollypay", "sbp")])

    async def fail(**kwargs):
        raise AssertionError("a method missing from the catalog must not create an invoice")

    monkeypatch.setattr(topup.api, "create_rollypay_topup", fail)
    call = _Call("topup:method:rollypay:google_pay")

    await topup.cb_topup_method(call, state, get_translations("ru"), "ru")

    assert call.message.edits == []
    assert call.alerts[-1][1] is True


# ─── Gift flow ───────────────────────────────────────────────────────────────

async def test_gift_rollypay_invoice_sends_gift_fields(monkeypatch):
    state = _state()
    await state.update_data(
        gift_flow=True, plan=PLAN, period_id=11, payment_back_callback="gift:plan:1",
    )
    call = _Call("gift:pay:rollypay:m:crypto:1")
    _patch_guards(monkeypatch, gifts)
    _patch_guards(monkeypatch, providers)
    monkeypatch.setattr(
        providers.api, "create_rollypay_invoice", AsyncMock(return_value=INVOICE),
    )
    t = get_translations("ru")

    await gifts.cb_gift_rollypay(call, state, t, "ru")

    providers.api.create_rollypay_invoice.assert_awaited_once_with(
        telegram_id=777, plan_id=1, period_id=11, method_key="crypto",
        is_gift=True, device_addon_quantity=0,
    )
    text = call.message.edits[-1][0]
    assert text.startswith(t["gift_marker"].format(e_gift=providers.e("promo")))
    buttons = call.message.edits[-1][1]["reply_markup"].inline_keyboard
    assert buttons[1][0].callback_data == "pay:check:rollypay:812:777"


async def test_gift_rollypay_rejects_unknown_method(monkeypatch):
    state = _state()
    await state.update_data(gift_flow=True, plan=PLAN, period_id=11)
    _patch_guards(monkeypatch, gifts)

    async def fail(**kwargs):
        raise AssertionError("must not create an invoice")

    monkeypatch.setattr(providers.api, "create_rollypay_invoice", fail)
    call = _Call("gift:pay:rollypay:m:google_pay:1")

    await gifts.cb_gift_rollypay(call, state, get_translations("ru"), "ru")

    assert call.alerts and call.alerts[-1][1] is True


# ─── Payment check ───────────────────────────────────────────────────────────

async def test_rollypay_failed_check_uses_common_failure_message(monkeypatch):
    _patch_guards(monkeypatch, providers)

    async def failed(provider, payment_id, telegram_id):
        assert (provider, payment_id, telegram_id) == ("rollypay", 812, 777)
        return {"status": "failed", "retry_after": None, "payment_type": "balance"}

    async def must_not_reload_user(telegram_id):
        raise AssertionError("a failed payment must not render a success screen")

    monkeypatch.setattr(providers.api, "check_payment", failed)
    monkeypatch.setattr(providers.api, "get_user", must_not_reload_user)
    call = _Call("pay:check:rollypay:812:777")
    t = get_translations("ru")

    await providers.cb_check_payment(call, _state(), t)

    assert call.message.edits[-1][0] == t["payment_check_failed"].format(e_no=providers.e("error"))


async def test_rollypay_completed_subscription_check_refreshes_profile(monkeypatch):
    _patch_guards(monkeypatch, providers)

    async def completed(provider, payment_id, telegram_id):
        assert (provider, payment_id, telegram_id) == ("rollypay", 812, 777)
        return {"status": "completed", "retry_after": None, "payment_type": "subscription"}

    async def user(telegram_id):
        return {"balance": "0.00", "subscription_expires_at": "2026-11-21T12:00:00+00:00"}

    monkeypatch.setattr(providers.api, "check_payment", completed)
    monkeypatch.setattr(providers.api, "get_user", user)
    call = _Call("pay:check:rollypay:812:777")

    await providers.cb_check_payment(call, _state(), get_translations("ru"))

    assert "21.11.2026" in call.message.edits[-1][0]


async def test_rollypay_payment_check_rejects_another_account_callback(monkeypatch):
    async def must_not_check(*args, **kwargs):
        raise AssertionError("a foreign payment callback must not reach the backend")

    monkeypatch.setattr(providers.api, "check_payment", must_not_check)
    call = _Call("pay:check:rollypay:812:999")
    t = get_translations("en")

    await providers.cb_check_payment(call, _state(), t)

    assert call.alerts == [(t["payment_check_other_user"], True)]
    assert call.message.edits == []


async def test_rollypay_identity_mismatch_reason_has_specific_notice(monkeypatch):
    _patch_guards(monkeypatch, providers)

    async def failed(provider, payment_id, telegram_id):
        return {
            "status": "error",
            "reason": "rollypay_payment_identity_mismatch",
            "payment_type": "subscription",
        }

    monkeypatch.setattr(providers.api, "check_payment", failed)
    call = _Call("pay:check:rollypay:812:777")
    t = get_translations("ru")

    await providers.cb_check_payment(call, _state(), t)

    expected = t["payment_check_reason_identity_mismatch"].format(
        e_warn=providers.e_plain("warning"),
    )
    assert call.alerts == [(expected, True)]
    assert len(expected) <= 200


async def test_rollypay_unknown_status_reason_uses_provider_failure_notice(monkeypatch):
    _patch_guards(monkeypatch, providers)

    async def failed(provider, payment_id, telegram_id):
        return {
            "status": "error",
            "reason": "rollypay_unknown_payment_status",
            "payment_type": "subscription",
        }

    monkeypatch.setattr(providers.api, "check_payment", failed)
    call = _Call("pay:check:rollypay:812:777")
    t = get_translations("ru")

    await providers.cb_check_payment(call, _state(), t)

    expected = t["payment_check_reason_provider_failed"].format(
        e_warn=providers.e_plain("warning"),
    )
    assert call.alerts == [(expected, True)]


async def test_rollypay_pending_check_keeps_payment_open(monkeypatch):
    _patch_guards(monkeypatch, providers)

    async def pending(provider, payment_id, telegram_id):
        assert (provider, payment_id, telegram_id) == ("rollypay", 812, 777)
        return {"status": "pending", "retry_after": None, "payment_type": "subscription"}

    monkeypatch.setattr(providers.api, "check_payment", pending)
    call = _Call("pay:check:rollypay:812:777")
    t = get_translations("en")

    await providers.cb_check_payment(call, _state(), t)

    assert call.alerts == [(t["payment_check_pending"], True)]
    assert call.message.edits == []
