import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

from handlers.payment import providers
from middlewares.i18n import get_translations
from utils.emoji import e_plain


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


def _patch_guards(monkeypatch):
    monkeypatch.setattr(providers, "get_user_or_error", _allow)


@pytest.mark.parametrize(
    "reason,expected",
    [
        ("anore_payment_amount_mismatch", "payment_check_reason_amount_mismatch"),
        ("2328pay_payment_amount_mismatch", "payment_check_reason_amount_mismatch"),
        ("cispay_payment_amount_mismatch", "payment_check_reason_amount_mismatch"),
        ("moxin_payment_amount_mismatch", "payment_check_reason_amount_mismatch"),
        ("rollypay_payment_identity_mismatch", "payment_check_reason_identity_mismatch"),
        ("rollypay_unknown_payment_status", "payment_check_reason_provider_failed"),
        ("provider_check_failed", "payment_check_reason_provider_failed"),
        (None, None),
        ("", None),
        ("_payment_amount_mismatch", None),
        ("anore_payment_amount_mismatch_extra", None),
        ("provider_check_failed_extra", None),
        (123, None),
    ],
)
def test_known_check_reason_mapping(reason, expected):
    assert providers._check_reason_key(reason) == expected


@pytest.mark.parametrize(
    "reason",
    [
        "anore_payment_amount_mismatch",
        "2328pay_payment_amount_mismatch",
        "cispay_payment_amount_mismatch",
        "moxin_payment_amount_mismatch",
    ],
)
@pytest.mark.parametrize(
    "callback",
    ["pay:check:anore:812:777", "pay:check:cispay:812:777"],
)
async def test_check_error_amount_mismatch_shows_specific_notice(monkeypatch, reason, callback):
    _patch_guards(monkeypatch)

    async def failed(provider, payment_id, telegram_id):
        return {"status": "error", "reason": reason, "payment_type": "balance"}

    monkeypatch.setattr(providers.api, "check_payment", failed)
    call = _Call(callback)
    t = get_translations("ru")

    await providers.cb_check_payment(call, _state(), t)

    expected = t["payment_check_reason_amount_mismatch"].format(e_warn=e_plain("warning"))
    assert call.alerts == [(expected, True)]
    assert len(expected) <= 200
    assert call.message.edits == []


async def test_check_error_provider_failure_shows_specific_notice(monkeypatch):
    _patch_guards(monkeypatch)

    async def failed(provider, payment_id, telegram_id):
        return {
            "status": "error",
            "reason": "provider_check_failed",
            "payment_type": "subscription",
        }

    monkeypatch.setattr(providers.api, "check_payment", failed)
    call = _Call("pay:check:anore:812:777")
    t = get_translations("en")

    await providers.cb_check_payment(call, _state(), t)

    expected = t["payment_check_reason_provider_failed"].format(e_warn=e_plain("warning"))
    assert call.alerts == [(expected, True)]
    assert len(expected) <= 200
    assert call.message.edits == []


@pytest.mark.parametrize("payload", [{}, {"reason": None}, {"reason": "future_provider_code"}])
async def test_check_error_without_known_reason_keeps_pending_notice(monkeypatch, payload):
    _patch_guards(monkeypatch)

    async def failed(provider, payment_id, telegram_id):
        return {"status": "error", "payment_type": "balance", **payload}

    monkeypatch.setattr(providers.api, "check_payment", failed)
    call = _Call("pay:check:anore:812:777")
    t = get_translations("ru")

    await providers.cb_check_payment(call, _state(), t)

    assert call.alerts == [(t["payment_check_pending"], True)]
    assert call.message.edits == []


async def test_non_error_status_ignores_reason(monkeypatch):
    _patch_guards(monkeypatch)

    async def failed(provider, payment_id, telegram_id):
        return {
            "status": "failed",
            "reason": "anore_payment_amount_mismatch",
            "payment_type": "balance",
        }

    monkeypatch.setattr(providers.api, "check_payment", failed)
    call = _Call("pay:check:anore:812:777")
    t = get_translations("ru")

    await providers.cb_check_payment(call, _state(), t)

    assert call.message.edits[-1][0] == t["payment_check_failed"].format(e_no=providers.e("error"))
    assert not any(show_alert for _, show_alert in call.alerts)
