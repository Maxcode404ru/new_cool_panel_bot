from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

from handlers.payment import topup
from middlewares.i18n import get_translations

INVOICE = {
    "payment_id": 812,
    "payment_url": "https://pay.rollypay.io/pay/tok_812",
    "method_key": "sbp",
    "rub_amount": "1.00",
    "display_amount": "1.00",
    "display_currency": "RUB",
    "markup_percent": "0.00",
    "recreate_after_seconds": 60,
    "expires_at": None,
}


def _state() -> FSMContext:
    return FSMContext(storage=MemoryStorage(), key=StorageKey(bot_id=1, chat_id=1, user_id=1))


def _message(text: str):
    return SimpleNamespace(
        text=text,
        from_user=SimpleNamespace(id=777),
        answer=AsyncMock(),
        edit_text=AsyncMock(),
        answer_invoice=AsyncMock(),
    )


async def _allow(*args, **kwargs):
    return True


def _patch(monkeypatch, min_amount: int | None = None):
    monkeypatch.setattr(topup, "get_user_or_error", _allow)
    monkeypatch.setattr(topup, "get_user_or_error_message", _allow)
    monkeypatch.setattr(topup, "maintenance_guard", _allow)


async def _ready_state(min_amount: int, provider="rollypay", method="sbp") -> FSMContext:
    state = _state()
    await state.set_state(topup.TopupState.enter_amount)
    await state.update_data(
        provider=provider,
        method=method,
        min_amount=min_amount,
        method_label=method,
        payment_methods=[{
            "provider": provider,
            "method_key": method,
            "min_amount_rub": min_amount,
            "display_name": method.upper(),
            "display_name_ru": method.upper(),
            "display_name_en": method.upper(),
        }],
    )
    return state


async def test_zero_backend_minimum_accepts_one_ruble(monkeypatch):
    _patch(monkeypatch, 0)
    state = await _ready_state(0)
    created = []

    async def fake_topup(**kwargs):
        created.append(kwargs)
        return INVOICE

    monkeypatch.setattr(topup.api, "create_rollypay_topup", fake_topup)
    message = _message("1")

    await topup.process_topup_amount(message, state, get_translations("ru"), "ru")

    assert created == [{"telegram_id": 777, "amount_rub": Decimal(1), "method_key": "sbp"}]
    assert "RollyPay (SBP)" in message.answer.call_args.args[0]


async def test_non_positive_amount_is_rejected_without_an_invoice(monkeypatch):
    _patch(monkeypatch, 0)
    state = await _ready_state(0)

    async def fail(**kwargs):
        raise AssertionError("a non-positive amount must not create an invoice")

    monkeypatch.setattr(topup.api, "create_rollypay_topup", fail)
    message = _message("0")

    await topup.process_topup_amount(message, state, get_translations("ru"), "ru")

    text = message.answer.call_args.args[0]
    assert "положительное" in text


async def test_positive_backend_minimum_is_still_enforced_locally(monkeypatch):
    _patch(monkeypatch, 250)
    state = await _ready_state(250)

    async def fail(**kwargs):
        raise AssertionError("an amount below the backend minimum must not create an invoice")

    monkeypatch.setattr(topup.api, "create_rollypay_topup", fail)
    message = _message("100")

    await topup.process_topup_amount(message, state, get_translations("ru"), "ru")

    text = message.answer.call_args.args[0]
    assert "250" in text


async def test_confirmed_provider_minimum_maps_to_localized_error(monkeypatch):
    _patch(monkeypatch, 0)
    state = await _ready_state(0)

    async def below_minimum(**kwargs):
        from services.api import ApiHttpError

        raise ApiHttpError(400, "/api/payments/rollypay/create", "payment_amount_below_minimum")

    monkeypatch.setattr(topup.api, "create_rollypay_topup", below_minimum)
    message = _message("1")
    t = get_translations("ru")

    await topup.process_topup_amount(message, state, t, "ru")

    assert message.answer.call_args.args[0] == t[
        "error_payment_amount_below_minimum"
    ].format(e_error=topup.e("error"))


_RESERVATION = {
    "reservation_id": "5a6d22c9-cc6d-49a7-af6f-4dc765ec57f1",
    "stars_amount": 50,
    "amount_rub": "100.00",
    "expires_at": "2099-01-01T00:00:00+00:00",
    "status": "stars_reserved",
}


def _star_reserver(monkeypatch, request_ids: list[str]):
    from handlers import stars_flow

    async def fake_reserve(request_id, telegram_id, payment_type, **kwargs):
        request_ids.append(request_id)
        return dict(_RESERVATION)

    monkeypatch.setattr(stars_flow.api, "reserve_stars", fake_reserve)
    monkeypatch.setattr(stars_flow.api, "get_branding_name", AsyncMock(return_value="NexVPN"))


async def test_process_topup_amount_reuses_stars_request_and_sends_one_invoice(monkeypatch):
    _patch(monkeypatch)
    state = await _ready_state(0, provider="stars", method="stars")
    request_ids: list[str] = []
    _star_reserver(monkeypatch, request_ids)
    message = _message("100")

    await topup.process_topup_amount(message, state, get_translations("ru"), "ru")
    await topup.process_topup_amount(message, state, get_translations("ru"), "ru")

    assert len(request_ids) == 2
    assert request_ids[0] == request_ids[1]
    assert message.answer_invoice.await_count == 1
    assert await state.get_state() is None
    assert message.answer.call_args.args[0] == get_translations("ru")[
        "payment_stars_reservation_pending"
    ].format(e_info=topup.e("info"))


async def test_stars_guard_state_survives_topup_error_paths(monkeypatch):
    _patch(monkeypatch)
    state = await _ready_state(0, provider="stars", method="stars")
    guard = {
        "stars_request": {"fingerprint": "stars", "request_id": "request-1"},
        "stars_invoice_attempted": "reservation-1",
    }
    await state.update_data(**guard)
    monkeypatch.setattr(topup, "get_user_or_error_message", AsyncMock(return_value=False))
    message = _message("100")

    await topup.process_topup_amount(message, state, get_translations("ru"), "ru")

    assert await state.get_state() is None
    data = await state.get_data()
    assert data["stars_request"] == guard["stars_request"]
    assert data["stars_invoice_attempted"] == guard["stars_invoice_attempted"]

    await state.set_state(topup.TopupState.enter_amount)
    monkeypatch.setattr(topup, "get_user_or_error_message", _allow)
    monkeypatch.setattr(topup, "maintenance_guard", AsyncMock(return_value=False))
    await topup.process_topup_amount(message, state, get_translations("ru"), "ru")
    assert await state.get_state() is None
    data = await state.get_data()
    assert data["stars_request"] == guard["stars_request"]

    await state.set_state(topup.TopupState.enter_amount)
    _patch(monkeypatch)
    async def fail_methods(*_args, **_kwargs):
        raise RuntimeError("methods unavailable")

    monkeypatch.setattr(topup, "_load_payment_methods", fail_methods)
    await topup.process_topup_amount(message, state, get_translations("ru"), "ru")
    assert await state.get_state() is None
    data = await state.get_data()
    assert data["stars_request"] == guard["stars_request"]


async def test_prefill_path_reuses_stars_request_and_sends_one_invoice(monkeypatch):
    _patch(monkeypatch)
    state = await _ready_state(0, provider="stars", method="stars")
    await state.update_data(prefill_amount=100)
    request_ids: list[str] = []
    _star_reserver(monkeypatch, request_ids)
    call = SimpleNamespace(
        data="topup:method:stars",
        from_user=SimpleNamespace(id=777),
        message=_message(""),
        answer=AsyncMock(),
    )

    await topup.cb_topup_method(call, state, get_translations("ru"), "ru")
    await topup.cb_topup_method(call, state, get_translations("ru"), "ru")

    assert len(request_ids) == 2
    assert request_ids[0] == request_ids[1]
    assert call.message.answer_invoice.await_count == 1
