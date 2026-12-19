import asyncio
import json
import logging
import pathlib
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram.enums import ChatType

from handlers.payment import stars, topup
from services import stars_receipts
from services.api import ApiHttpError
from utils import helpers
from utils.stars_payload import (
    STARS_PAYLOAD_VERSION,
    STARS_RESERVED_PAYLOAD_VERSION,
    build_reserved_stars_payload,
    build_subscription_stars_payload,
    build_topup_stars_payload,
    parse_stars_invoice_payload,
)

ROOT = pathlib.Path(__file__).resolve().parent.parent
TRANSLATIONS = json.loads((ROOT / "locales" / "ru.json").read_text(encoding="utf-8"))
RESERVATION_ID = "5a6d22c9-cc6d-49a7-af6f-4dc765ec57f1"


class _User:
    def __init__(self, uid: int = 77):
        self.id = uid


class _FakeQuery:
    """PreCheckoutQuery stand-in: records the ok/error_message it answered."""

    def __init__(
        self,
        payload: str | dict,
        uid: int = 77,
        query_id: str = "pre-1",
        *,
        currency: str = "XTR",
        total_amount: int | None = None,
    ):
        self.from_user = _User(uid)
        self.invoice_payload = payload if isinstance(payload, str) else json.dumps(payload)
        self.id = query_id
        self.currency = currency
        if total_amount is None:
            try:
                total_amount = parse_stars_invoice_payload(self.invoice_payload).get("stars_amount") or 0
            except Exception:
                total_amount = 0
        self.total_amount = total_amount
        self.answered: list[tuple[bool, str | None]] = []

    async def answer(self, ok: bool, error_message: str | None = None):
        self.answered.append((ok, error_message))


def _reserved_payload(uid: int = 77, stars_amount: int = 50, kind: str = "subscription") -> str:
    return build_reserved_stars_payload(RESERVATION_ID, uid, stars_amount, kind)


def _legacy_subscription_payload(uid: int = 77) -> str:
    return build_subscription_stars_payload(
        plan_id=1,
        period_id=None,
        telegram_id=uid,
        quoted_plan_price_rub="1.00",
        promo_code=None,
    )


def _patch_user(monkeypatch, user):
    async def fake_get_user(uid):
        if isinstance(user, Exception):
            raise user
        return user

    monkeypatch.setattr(helpers.api, "get_user", fake_get_user)

    async def inactive_maintenance(lang):
        return {"active": False}

    monkeypatch.setattr(stars.api, "get_maintenance", inactive_maintenance)


def _patch_approved(monkeypatch):
    approve = AsyncMock(return_value={"status": "approved"})
    monkeypatch.setattr(stars.api, "stars_pre_checkout", approve)
    return approve


async def test_reserved_subscription_is_approved_by_backend(monkeypatch):
    _patch_user(monkeypatch, {"telegram_id": 77, "is_banned": False})
    approve = _patch_approved(monkeypatch)
    query = _FakeQuery(_reserved_payload())

    await stars.pre_checkout(query, TRANSLATIONS)

    assert query.answered == [(True, None)]
    approve.assert_awaited_once_with(
        reservation_id=RESERVATION_ID,
        telegram_id=77,
        stars_amount=50,
        pre_checkout_id="pre-1",
    )


async def test_reserved_topup_is_approved_by_backend(monkeypatch):
    _patch_user(monkeypatch, {"telegram_id": 77, "is_banned": False})
    _patch_approved(monkeypatch)
    query = _FakeQuery(_reserved_payload(kind="topup"))

    await stars.pre_checkout(query, TRANSLATIONS)

    assert query.answered == [(True, None)]


async def test_backend_mismatch_rejects_reserved_payload(monkeypatch):
    _patch_user(monkeypatch, {"telegram_id": 77, "is_banned": False})

    async def mismatch(**_kwargs):
        raise ApiHttpError(409, "/api/payments/stars/pre-checkout", "stars_reservation_mismatch")

    monkeypatch.setattr(stars.api, "stars_pre_checkout", mismatch)
    query = _FakeQuery(_reserved_payload())

    await stars.pre_checkout(query, TRANSLATIONS)

    assert query.answered == [(False, TRANSLATIONS["payment_precheckout_invalid"])]


async def test_expired_reservation_rejects_reserved_payload(monkeypatch):
    _patch_user(monkeypatch, {"telegram_id": 77, "is_banned": False})

    async def expired(**_kwargs):
        raise ApiHttpError(409, "/api/payments/stars/pre-checkout", "stars_reservation_expired")

    monkeypatch.setattr(stars.api, "stars_pre_checkout", expired)
    query = _FakeQuery(_reserved_payload())

    await stars.pre_checkout(query, TRANSLATIONS)

    assert query.answered == [(False, TRANSLATIONS["payment_precheckout_expired"])]


async def test_backend_timeout_fails_closed(monkeypatch):
    _patch_user(monkeypatch, {"telegram_id": 77, "is_banned": False})

    async def timeout(**_kwargs):
        raise asyncio.TimeoutError

    monkeypatch.setattr(stars.api, "stars_pre_checkout", timeout)
    query = _FakeQuery(_reserved_payload())

    await stars.pre_checkout(query, TRANSLATIONS)

    ok, error = query.answered[0]
    assert ok is False
    assert error


async def test_banned_user_is_rejected_before_stars_charge(monkeypatch):
    """A refusal here is free; the same ban at successful_payment would mean
    the money was taken and the backend recorded nothing."""
    _patch_user(monkeypatch, {"telegram_id": 77, "is_banned": True})
    approve = _patch_approved(monkeypatch)
    query = _FakeQuery(_reserved_payload())

    await stars.pre_checkout(query, TRANSLATIONS)

    ok, error = query.answered[0]
    assert ok is False
    assert TRANSLATIONS["error_banned"] in error
    approve.assert_not_awaited()


async def test_stars_pre_checkout_error_is_truncated_to_telegram_limit(monkeypatch):
    _patch_user(monkeypatch, {"telegram_id": 77, "is_banned": True, "ban_reason": "y" * 500})
    query = _FakeQuery(_reserved_payload())

    await stars.pre_checkout(query, TRANSLATIONS)

    ok, error = query.answered[0]
    assert ok is False
    assert len(error) <= stars.PRE_CHECKOUT_ERROR_MAX_CHARS


async def test_stars_pre_checkout_rejects_when_maintenance_is_active(monkeypatch):
    _patch_user(monkeypatch, {"telegram_id": 77, "is_banned": False})

    async def active_maintenance(lang):
        return {"active": True, "message": "Платежи временно отключены."}

    monkeypatch.setattr(stars.api, "get_maintenance", active_maintenance)
    approve = _patch_approved(monkeypatch)
    query = _FakeQuery(_reserved_payload())

    await stars.pre_checkout(query, TRANSLATIONS)

    ok, error = query.answered[0]
    assert ok is False
    assert "Платежи временно отключены." in error
    approve.assert_not_awaited()


async def test_stars_pre_checkout_rejects_when_maintenance_status_is_unreachable(monkeypatch):
    _patch_user(monkeypatch, {"telegram_id": 77, "is_banned": False})

    async def unavailable_maintenance(lang):
        raise RuntimeError("backend down")

    monkeypatch.setattr(stars.api, "get_maintenance", unavailable_maintenance)
    query = _FakeQuery(_reserved_payload())

    await stars.pre_checkout(query, TRANSLATIONS)

    ok, error = query.answered[0]
    assert ok is False
    assert "Что-то пошло не так" in error


async def test_stars_pre_checkout_rejects_foreign_payload_without_user_lookup(monkeypatch):
    async def must_not_be_called(uid):
        raise AssertionError("ban check must not run for a mismatched payload")

    monkeypatch.setattr(helpers.api, "get_user", must_not_be_called)
    query = _FakeQuery(_reserved_payload(uid=999), uid=77)
    await stars.pre_checkout(query, TRANSLATIONS)
    assert query.answered == [(False, TRANSLATIONS["payment_precheckout_invalid"])]


async def test_stars_pre_checkout_rejects_legacy_invoices_before_backend_calls(monkeypatch):
    async def must_not_be_called(*args, **kwargs):
        raise AssertionError("legacy invoice must be rejected before backend calls")

    monkeypatch.setattr(stars.api, "get_maintenance", must_not_be_called)
    monkeypatch.setattr(stars.api, "stars_pre_checkout", must_not_be_called)
    monkeypatch.setattr(helpers.api, "get_user", must_not_be_called)

    legacy_subscription = _legacy_subscription_payload()
    legacy_topup = build_topup_stars_payload(telegram_id=77, stars_amount=100)
    legacy_json = json.dumps({"topup": True, "user_id": 77, "stars_amount": 100})
    for payload in (legacy_subscription, legacy_topup, legacy_json):
        query = _FakeQuery(payload)
        await stars.pre_checkout(query, TRANSLATIONS)
        assert query.answered == [(False, TRANSLATIONS["payment_precheckout_legacy"])]


async def test_stars_pre_checkout_rejects_malformed_payload(monkeypatch):
    query = _FakeQuery({"user_id": 77})
    query.invoice_payload = "not json"
    await stars.pre_checkout(query, TRANSLATIONS)
    assert query.answered == [(False, TRANSLATIONS["payment_precheckout_error"])]


def test_reserved_payload_round_trip_carries_no_price():
    payload = _reserved_payload(kind="gift")

    assert payload.startswith(f"{STARS_RESERVED_PAYLOAD_VERSION}:g:")
    parsed = parse_stars_invoice_payload(payload)
    assert parsed == {
        "reservation_id": RESERVATION_ID,
        "user_id": 77,
        "stars_amount": 50,
        "kind": "gift",
        "payload_version": STARS_RESERVED_PAYLOAD_VERSION,
    }


def test_legacy_payload_version_is_still_parsed():
    raw_payload = build_topup_stars_payload(telegram_id=77, stars_amount=100)

    assert raw_payload.startswith(f"{STARS_PAYLOAD_VERSION}:t:")
    assert parse_stars_invoice_payload(raw_payload) == {
        "topup": True,
        "user_id": 77,
        "stars_amount": 100,
        "payload_version": STARS_PAYLOAD_VERSION,
    }


# ─── Successful payment and durable delivery ────────────────────────────────

def _message(payload: str, *, charge_id: str = "charge-1", amount: int = 50, chat_id: int = 77):
    return SimpleNamespace(
        chat=SimpleNamespace(type=ChatType.PRIVATE, id=chat_id),
        from_user=_User(77),
        successful_payment=SimpleNamespace(
            invoice_payload=payload,
            telegram_payment_charge_id=charge_id,
            total_amount=amount,
        ),
        answer=AsyncMock(),
    )


def _spool(monkeypatch, tmp_path):
    monkeypatch.setattr(stars_receipts, "SPOOL_PATH", tmp_path / "stars_receipts.json")


async def test_reserved_receipt_settles_once_and_shows_subscription_success(monkeypatch, tmp_path):
    _spool(monkeypatch, tmp_path)
    settle = AsyncMock(return_value={
        "status": "completed",
        "user": {"subscription_expires_at": "2027-01-01T00:00:00Z", "balance": "0"},
    })
    monkeypatch.setattr(stars.api, "settle_stars", settle)
    message = _message(_reserved_payload())

    await stars.successful_payment(message, TRANSLATIONS)

    settle.assert_awaited_once_with(RESERVATION_ID, 77, 50, "charge-1")
    assert "Оплата прошла успешно" in message.answer.await_args.args[0]
    assert stars_receipts.pending() == []


async def test_reserved_receipt_refund_shows_return_to_balance(monkeypatch, tmp_path):
    _spool(monkeypatch, tmp_path)
    monkeypatch.setattr(stars.api, "settle_stars", AsyncMock(return_value={
        "status": "balance_refunded", "user": {"balance": "100.00"},
    }))
    message = _message(_reserved_payload())

    await stars.successful_payment(message, TRANSLATIONS)

    assert "возвращена на баланс" in message.answer.await_args.args[0]


async def test_spool_write_failure_still_settles_charged_payment(
    monkeypatch, tmp_path, caplog,
):
    _spool(monkeypatch, tmp_path)
    monkeypatch.setattr(stars_receipts, "persist", lambda _receipt: False)
    settle = AsyncMock(return_value={"status": "completed", "user": {"balance": "0"}})
    monkeypatch.setattr(stars.api, "settle_stars", settle)
    message = _message(_reserved_payload(), charge_id="charge-spool-fail")
    with caplog.at_level(logging.ERROR):
        await stars.successful_payment(message, TRANSLATIONS)

    settle.assert_awaited_once_with(
        RESERVATION_ID, 77, 50, "charge-spool-fail",
    )
    assert "charge-spool-fail" not in caplog.text


async def test_spool_write_failure_does_not_claim_durable_pending_retry(
    monkeypatch, tmp_path,
):
    _spool(monkeypatch, tmp_path)
    monkeypatch.setattr(stars_receipts, "persist", lambda _receipt: False)

    async def unavailable(*_args):
        raise ApiHttpError(503, "/api/payments/stars/settle", "stars_fulfillment_pending")

    monkeypatch.setattr(stars.api, "settle_stars", unavailable)
    message = _message(_reserved_payload(), charge_id="charge-spool-retry")

    await stars.successful_payment(message, TRANSLATIONS)

    text = message.answer.await_args.args[0]
    assert text != TRANSLATIONS["payment_stars_pending"].format(
        e_info=stars.e("info")
    )


async def test_charge_is_persisted_when_settlement_fails_after_charge(monkeypatch, tmp_path, caplog):
    _spool(monkeypatch, tmp_path)

    async def unavailable(*_args):
        raise ApiHttpError(503, "/api/payments/stars/settle", "stars_fulfillment_pending")

    monkeypatch.setattr(stars.api, "settle_stars", unavailable)
    message = _message(_reserved_payload(), charge_id="charge-outage")
    with caplog.at_level(logging.INFO):
        await stars.successful_payment(message, TRANSLATIONS)

    pending = stars_receipts.pending()
    assert len(pending) == 1
    assert pending[0]["telegram_charge_id"] == "charge-outage"
    assert pending[0]["reservation_id"] == RESERVATION_ID
    assert pending[0]["attempts"] == 1
    assert "Оплата получена" in message.answer.await_args.args[0]
    assert "charge-outage" not in caplog.text
    assert "77" not in caplog.text


async def test_persisted_receipt_is_delivered_by_a_later_pass(monkeypatch, tmp_path):
    _spool(monkeypatch, tmp_path)

    async def unavailable(*_args):
        raise ApiHttpError(503, "/api/payments/stars/settle", "stars_fulfillment_pending")

    monkeypatch.setattr(stars.api, "settle_stars", unavailable)
    message = _message(_reserved_payload(), charge_id="charge-later")
    await stars.successful_payment(message, TRANSLATIONS)
    assert len(stars_receipts.pending()) == 1

    # The retry is due immediately for the test; a successful settle removes it.
    data = stars_receipts._load()
    for receipt in data.values():
        receipt["next_attempt_at"] = 0
    stars_receipts._save(data)
    settle = AsyncMock(return_value={"status": "completed", "user": {"balance": "0"}})
    monkeypatch.setattr(stars.api, "settle_stars", settle)
    notifications = []

    async def notify(bot, receipt, outcome):
        notifications.append((receipt["telegram_charge_id"], outcome["status"]))

    delivered = await stars_receipts.deliver_due(bot=object(), notify=notify)

    assert delivered == 1
    assert settle.await_args.args == (RESERVATION_ID, 77, 50, "charge-later")
    assert notifications == [("charge-later", "completed")]
    assert stars_receipts.pending() == []


async def test_legacy_subscription_refund_is_reported_not_claimed_as_issued(monkeypatch, tmp_path):
    _spool(monkeypatch, tmp_path)

    async def refunded(**_kwargs):
        raise ApiHttpError(409, "/api/payments/stars/activate", "payment_refunded_to_balance")

    monkeypatch.setattr(stars.api, "activate_subscription_stars", refunded)
    message = _message(_legacy_subscription_payload(), charge_id="charge-legacy", amount=100)

    await stars.successful_payment(message, TRANSLATIONS)

    assert "возвращена на баланс" in message.answer.await_args.args[0]
    assert "активирован" not in message.answer.await_args.args[0].lower()
    assert stars_receipts.pending() == []


async def test_legacy_gift_refund_is_reported_not_claimed_as_issued(monkeypatch, tmp_path):
    _spool(monkeypatch, tmp_path)
    payload = build_subscription_stars_payload(
        plan_id=1, period_id=11, telegram_id=77, quoted_plan_price_rub="149.00",
        promo_code=None, is_gift=True, device_addon_quantity=0, quoted_total_rub="149.00",
    )

    async def refunded(**_kwargs):
        raise ApiHttpError(409, "/api/payments/stars/activate", "gift_refunded_to_balance")

    monkeypatch.setattr(stars.api, "activate_subscription_stars", refunded)
    message = _message(payload, charge_id="charge-gift", amount=100)

    await stars.successful_payment(message, TRANSLATIONS)

    text = message.answer.await_args.args[0].lower()
    assert "возвращена на баланс" in text
    assert "подарок оформлен" not in text
    assert stars_receipts.pending() == []


async def test_group_receipt_settles_previously_approved_payment_without_chat_reply(monkeypatch, tmp_path):
    _spool(monkeypatch, tmp_path)
    settle = AsyncMock(return_value={"status": "completed", "user": {}})
    monkeypatch.setattr(stars.api, "settle_stars", settle)
    message = _message(_reserved_payload(), chat_id=-100)

    await stars.successful_payment(message, TRANSLATIONS)

    settle.assert_awaited_once()
    message.answer.assert_not_awaited()


async def test_successful_payment_owner_mismatch_does_not_log_user_id(monkeypatch, caplog):
    message = SimpleNamespace(
        chat=SimpleNamespace(type=ChatType.PRIVATE, id=77),
        from_user=_User(77),
        successful_payment=SimpleNamespace(invoice_payload="payload"),
    )
    monkeypatch.setattr(stars, "parse_stars_invoice_payload", lambda _payload: {"user_id": 88})

    with caplog.at_level(logging.ERROR, logger="handlers.payment.stars"):
        await stars.successful_payment(message, TRANSLATIONS)

    assert "successful_payment payload owner mismatch" in caplog.text
    assert "77" not in caplog.text
    assert "88" not in caplog.text


async def test_menu_topup_stars_invoice_is_approved_by_pre_checkout(monkeypatch, tmp_path):
    _spool(monkeypatch, tmp_path)
    _patch_user(monkeypatch, {"telegram_id": 77, "is_banned": False})
    _patch_approved(monkeypatch)
    message = SimpleNamespace(answer_invoice=AsyncMock())

    async def reserved(*_args, **_kwargs):
        return {
            "reservation_id": RESERVATION_ID,
            "stars_amount": 75,
            "amount_rub": "150.00",
            "expires_at": "2099-01-01T00:00:00+00:00",
            "status": "stars_reserved",
        }

    monkeypatch.setattr("handlers.stars_flow.reserve_topup_stars", reserved)
    monkeypatch.setattr("handlers.stars_flow.api.get_branding_name", AsyncMock(return_value="NexVPN"))

    await topup._create_topup_invoice(
        message, TRANSLATIONS, 77, "stars", None, "Telegram Stars", 150, [],
    )

    payload = message.answer_invoice.await_args.kwargs["payload"]
    assert message.answer_invoice.await_args.kwargs["prices"][0].amount == 75
    assert parse_stars_invoice_payload(payload)["reservation_id"] == RESERVATION_ID

    query = _FakeQuery(payload)
    await stars.pre_checkout(query, TRANSLATIONS)
    assert query.answered == [(True, None)]


# ─── Reservation request identity ────────────────────────────────────────────

async def test_same_intent_reuses_request_id_and_a_changed_intent_gets_a_new_one():
    from handlers import stars_flow as payment_common

    state = _state_for_request()

    first = await payment_common._stars_request_id(state, {"plan": 1, "period": 2})
    repeated = await payment_common._stars_request_id(state, {"plan": 1, "period": 2})
    changed = await payment_common._stars_request_id(state, {"plan": 1, "period": 3})

    assert first == repeated
    assert changed != first


def _state_for_request():
    from aiogram.fsm.context import FSMContext
    from aiogram.fsm.storage.base import StorageKey
    from aiogram.fsm.storage.memory import MemoryStorage

    return FSMContext(storage=MemoryStorage(), key=StorageKey(bot_id=1, chat_id=1, user_id=1))


async def test_reserve_timeout_is_retried_with_the_same_request_id(monkeypatch):
    from handlers import stars_flow as payment_common

    state = _state_for_request()
    request_ids = []

    async def flaky(request_id, telegram_id, payment_type, **kwargs):
        request_ids.append(request_id)
        if len(request_ids) == 1:
            raise asyncio.TimeoutError
        return {"reservation_id": RESERVATION_ID, "stars_amount": 50, "status": "stars_reserved"}

    monkeypatch.setattr(payment_common.api, "reserve_stars", flaky)

    try:
        await payment_common.reserve_plan_stars(state, 77, 1, 11)
    except asyncio.TimeoutError:
        pass
    await payment_common.reserve_plan_stars(state, 77, 1, 11)

    assert len(request_ids) == 2
    assert request_ids[0] == request_ids[1]


async def test_stars_reserve_minimum_error_is_localized_and_sends_no_invoice(monkeypatch):
    state = _state_for_request()
    await state.update_data(plan={"id": 1, "name": "PLAN", "duration_days": 30}, period_id=None)
    call = SimpleNamespace(
        data="pay:stars:1",
        from_user=_User(77),
        message=SimpleNamespace(edit_text=AsyncMock(), answer_invoice=AsyncMock()),
        answer=AsyncMock(),
    )

    async def allow_user(*_args, **_kwargs):
        return {"telegram_id": 77}

    async def allow_guard(*_args, **_kwargs):
        return True

    async def below_minimum(*_args, **_kwargs):
        raise ApiHttpError(400, "/api/payments/stars/reserve", "payment_amount_below_minimum")

    monkeypatch.setattr(stars, "get_user_or_error", allow_user)
    monkeypatch.setattr(stars, "maintenance_guard", allow_guard)
    monkeypatch.setattr(stars.api, "get_payment_methods", AsyncMock(return_value=[{"provider": "stars"}]))
    monkeypatch.setattr(stars.pm, "stars_enabled", lambda _methods: True)
    monkeypatch.setattr(stars, "get_cached_plan", AsyncMock(return_value={"id": 1, "name": "PLAN", "duration_days": 30}))
    monkeypatch.setattr(stars, "reserve_plan_stars", below_minimum)

    await stars._create_stars_invoice(call, state, TRANSLATIONS, "ru", 1)

    call.message.answer_invoice.assert_not_awaited()
    assert call.message.edit_text.call_args.args[0] == TRANSLATIONS[
        "error_payment_amount_below_minimum"
    ].format(e_error=stars.e("error"))


async def test_stars_reserve_timeout_sends_no_invoice_and_is_not_retried(monkeypatch):
    state = _state_for_request()
    await state.update_data(plan={"id": 1, "name": "PLAN", "duration_days": 30})
    call = SimpleNamespace(
        data="pay:stars:1",
        from_user=_User(77),
        message=SimpleNamespace(edit_text=AsyncMock(), answer_invoice=AsyncMock()),
        answer=AsyncMock(),
    )
    attempts = []

    async def allow_user(*_args, **_kwargs):
        return {"telegram_id": 77}

    async def allow_guard(*_args, **_kwargs):
        return True

    async def timeout(*_args, **_kwargs):
        attempts.append(1)
        raise asyncio.TimeoutError

    monkeypatch.setattr(stars, "get_user_or_error", allow_user)
    monkeypatch.setattr(stars, "maintenance_guard", allow_guard)
    monkeypatch.setattr(stars.api, "get_payment_methods", AsyncMock(return_value=[{"provider": "stars"}]))
    monkeypatch.setattr(stars.pm, "stars_enabled", lambda _methods: True)
    monkeypatch.setattr(stars, "get_cached_plan", AsyncMock(return_value={"id": 1, "name": "PLAN", "duration_days": 30}))
    monkeypatch.setattr(stars, "reserve_plan_stars", timeout)

    await stars._create_stars_invoice(call, state, TRANSLATIONS, "ru", 1)

    assert len(attempts) == 1
    call.message.answer_invoice.assert_not_awaited()


async def test_duplicate_pre_checkout_callbacks_are_both_answered_by_backend(monkeypatch):
    _patch_user(monkeypatch, {"telegram_id": 77, "is_banned": False})
    approve = _patch_approved(monkeypatch)
    payload = _reserved_payload()

    first = _FakeQuery(payload)
    second = _FakeQuery(payload)
    await stars.pre_checkout(first, TRANSLATIONS)
    await stars.pre_checkout(second, TRANSLATIONS)

    assert first.answered == [(True, None)]
    assert second.answered == [(True, None)]
    assert approve.await_count == 2


async def test_legacy_topup_receipt_still_credits_through_legacy_route(monkeypatch, tmp_path):
    _spool(monkeypatch, tmp_path)
    activate = AsyncMock(return_value={"balance": "100.00", "telegram_id": 77})
    monkeypatch.setattr(stars.api, "activate_balance_stars", activate)
    message = _message(
        build_topup_stars_payload(telegram_id=77, stars_amount=100), amount=100,
    )

    await stars.successful_payment(message, TRANSLATIONS)

    activate.assert_awaited_once_with(
        telegram_id=77,
        telegram_charge_id="charge-1",
        stars_amount=100,
    )
    assert "Баланс успешно пополнен" in message.answer.await_args.args[0]
    assert stars_receipts.pending() == []


async def test_repeated_receipt_delivery_is_idempotent_and_keeps_the_spool_clean(monkeypatch, tmp_path):
    _spool(monkeypatch, tmp_path)
    settle = AsyncMock(return_value={"status": "completed", "user": {"balance": "0"}})
    monkeypatch.setattr(stars.api, "settle_stars", settle)
    message = _message(_reserved_payload())

    await stars.successful_payment(message, TRANSLATIONS)
    await stars.successful_payment(message, TRANSLATIONS)

    assert settle.await_count == 2
    assert stars_receipts.pending() == []


async def test_repeated_stars_click_does_not_send_a_second_invoice(monkeypatch):
    state = _state_for_request()
    await state.update_data(plan={"id": 1, "name": "PLAN", "duration_days": 30})
    call = SimpleNamespace(
        data="pay:stars:1",
        from_user=_User(77),
        message=SimpleNamespace(edit_text=AsyncMock(), answer_invoice=AsyncMock()),
        answer=AsyncMock(),
    )
    reservation = {
        "reservation_id": RESERVATION_ID,
        "stars_amount": 50,
        "amount_rub": "100.00",
        "expires_at": "2099-01-01T00:00:00+00:00",
        "status": "stars_reserved",
    }

    async def allow_user(*_args, **_kwargs):
        return {"telegram_id": 77}

    async def allow_guard(*_args, **_kwargs):
        return True

    monkeypatch.setattr(stars, "get_user_or_error", allow_user)
    monkeypatch.setattr(stars, "maintenance_guard", allow_guard)
    monkeypatch.setattr(stars.api, "get_payment_methods", AsyncMock(return_value=[{"provider": "stars"}]))
    monkeypatch.setattr(stars.pm, "stars_enabled", lambda _methods: True)
    monkeypatch.setattr(stars, "get_cached_plan", AsyncMock(return_value={"id": 1, "name": "PLAN", "duration_days": 30}))
    monkeypatch.setattr(stars, "reserve_plan_stars", AsyncMock(return_value=reservation))
    monkeypatch.setattr(stars.api, "get_branding_name", AsyncMock(return_value="NexVPN"))

    await stars._create_stars_invoice(call, state, TRANSLATIONS, "ru", 1)
    await stars._create_stars_invoice(call, state, TRANSLATIONS, "ru", 1)

    assert call.message.answer_invoice.await_count == 1
    assert call.message.edit_text.call_args.args[0] == TRANSLATIONS[
        "payment_stars_reservation_pending"
    ].format(e_info=stars.e("info"))


async def test_repeated_topup_click_does_not_send_a_second_invoice(monkeypatch):
    from handlers import stars_flow

    state = _state_for_request()
    message = SimpleNamespace(answer_invoice=AsyncMock(), answer=AsyncMock())
    reservation = {
        "reservation_id": RESERVATION_ID,
        "stars_amount": 50,
        "amount_rub": "100.00",
        "expires_at": "2099-01-01T00:00:00+00:00",
        "status": "stars_reserved",
    }
    monkeypatch.setattr(stars_flow, "reserve_topup_stars", AsyncMock(return_value=reservation))
    monkeypatch.setattr(stars_flow.api, "get_branding_name", AsyncMock(return_value="NexVPN"))

    await stars_flow.send_topup_stars_invoice(message, TRANSLATIONS, 77, 100, state=state)
    await stars_flow.send_topup_stars_invoice(message, TRANSLATIONS, 77, 100, state=state)

    assert message.answer_invoice.await_count == 1
    assert message.answer.call_args.args[0] == TRANSLATIONS["payment_stars_reservation_pending"].format(
        e_info=stars.e("info"),
    )


async def test_removed_plan_after_invoice_does_not_block_settlement(monkeypatch, tmp_path):
    """The charged reservation, not the mutable catalog, owns the purchase."""
    _spool(monkeypatch, tmp_path)
    settle = AsyncMock(return_value={"status": "completed", "user": {}})
    monkeypatch.setattr(stars.api, "settle_stars", settle)
    monkeypatch.setattr(stars.api, "get_plans", AsyncMock(return_value=[]))
    message = _message(_reserved_payload(), charge_id="charge-plan-removed")

    await stars.successful_payment(message, TRANSLATIONS)

    settle.assert_awaited_once_with(RESERVATION_ID, 77, 50, "charge-plan-removed")


async def test_repeated_legacy_refund_delivery_stays_safe(monkeypatch, tmp_path):
    _spool(monkeypatch, tmp_path)

    async def refunded(**_kwargs):
        raise ApiHttpError(409, "/api/payments/stars/activate", "payment_refunded_to_balance")

    monkeypatch.setattr(stars.api, "activate_subscription_stars", refunded)
    message = _message(_legacy_subscription_payload(), charge_id="charge-repeat", amount=100)

    await stars.successful_payment(message, TRANSLATIONS)
    await stars.successful_payment(message, TRANSLATIONS)

    assert message.answer.await_count == 2
    assert all("возвращена на баланс" in call.args[0] for call in message.answer.await_args_list)
    assert stars_receipts.pending() == []


async def test_unknown_settlement_conflict_is_kept_for_support(monkeypatch, tmp_path):
    _spool(monkeypatch, tmp_path)

    async def conflict(*_args):
        raise ApiHttpError(409, "/api/payments/stars/settle", "stars_charge_conflict")

    monkeypatch.setattr(stars.api, "settle_stars", conflict)
    message = _message(_reserved_payload(), charge_id="charge-conflict")

    await stars.successful_payment(message, TRANSLATIONS)

    assert "поддержку" in message.answer.await_args.args[0]
    [stored] = stars_receipts.pending()
    assert stored["needs_support"] is True


@pytest.mark.parametrize(
    "payload",
    [
        f"s3:x:{RESERVATION_ID}:1:1",
        "s3:s:not-a-uuid:1:1",
        f"s3:s:{RESERVATION_ID}:0:1",
        f"s3:s:{RESERVATION_ID}:1:0",
        "s3:s",
    ],
)
async def test_tampered_or_malformed_reserved_payloads_are_rejected(monkeypatch, payload):
    async def must_not_be_called(*args, **kwargs):
        raise AssertionError("an invalid payload must be rejected locally")

    monkeypatch.setattr(stars.api, "get_maintenance", must_not_be_called)
    monkeypatch.setattr(stars.api, "stars_pre_checkout", must_not_be_called)
    query = _FakeQuery(payload)

    await stars.pre_checkout(query, TRANSLATIONS)

    assert query.answered == [(False, TRANSLATIONS["payment_precheckout_error"])]


async def test_expired_reservation_sends_no_invoice(monkeypatch):
    state = _state_for_request()
    await state.update_data(plan={"id": 1, "name": "PLAN", "duration_days": 30})
    call = SimpleNamespace(
        data="pay:stars:1",
        from_user=_User(77),
        message=SimpleNamespace(edit_text=AsyncMock(), answer_invoice=AsyncMock()),
        answer=AsyncMock(),
    )

    async def allow_user(*_args, **_kwargs):
        return {"telegram_id": 77}

    async def allow_guard(*_args, **_kwargs):
        return True

    async def expired(*_args, **_kwargs):
        return {
            "reservation_id": RESERVATION_ID,
            "stars_amount": 50,
            "amount_rub": "100.00",
            "expires_at": "2020-01-01T00:00:00+00:00",
            "status": "stars_reserved",
        }

    monkeypatch.setattr(stars, "get_user_or_error", allow_user)
    monkeypatch.setattr(stars, "maintenance_guard", allow_guard)
    monkeypatch.setattr(stars.api, "get_payment_methods", AsyncMock(return_value=[{"provider": "stars"}]))
    monkeypatch.setattr(stars.pm, "stars_enabled", lambda _methods: True)
    monkeypatch.setattr(stars, "get_cached_plan", AsyncMock(return_value={"id": 1, "name": "PLAN", "duration_days": 30}))
    monkeypatch.setattr(stars, "reserve_plan_stars", expired)

    await stars._create_stars_invoice(call, state, TRANSLATIONS, "ru", 1)

    call.message.answer_invoice.assert_not_awaited()
    assert call.message.edit_text.call_args.args[0] == TRANSLATIONS[
        "payment_stars_reservation_expired"
    ].format(e_warn=stars.e("warning"))


async def test_concurrent_duplicate_pre_checkout_callbacks_are_both_answered_by_backend(monkeypatch):
    _patch_user(monkeypatch, {"telegram_id": 77, "is_banned": False})
    approve = _patch_approved(monkeypatch)
    payload = _reserved_payload()

    first = _FakeQuery(payload, query_id="pre-a")
    second = _FakeQuery(payload, query_id="pre-b")
    await asyncio.gather(
        stars.pre_checkout(first, TRANSLATIONS),
        stars.pre_checkout(second, TRANSLATIONS),
    )

    assert first.answered == [(True, None)]
    assert second.answered == [(True, None)]
    assert approve.await_count == 2


async def test_pre_checkout_rejects_non_stars_currency(monkeypatch):
    _patch_user(monkeypatch, {"telegram_id": 77, "is_banned": False})

    async def must_not_reserve(**kwargs):
        raise AssertionError("a non-XTR invoice must not reach the reservation")

    monkeypatch.setattr(stars.api, "stars_pre_checkout", must_not_reserve)
    query = _FakeQuery(_reserved_payload(), currency="RUB")

    await stars.pre_checkout(query, TRANSLATIONS)

    assert query.answered == [(False, TRANSLATIONS["payment_precheckout_invalid"])]


async def test_pre_checkout_rejects_amount_not_matching_payload(monkeypatch):
    _patch_user(monkeypatch, {"telegram_id": 77, "is_banned": False})

    async def must_not_reserve(**kwargs):
        raise AssertionError("a mismatched total must not reach the reservation")

    monkeypatch.setattr(stars.api, "stars_pre_checkout", must_not_reserve)
    query = _FakeQuery(_reserved_payload(stars_amount=50), total_amount=49)

    await stars.pre_checkout(query, TRANSLATIONS)

    assert query.answered == [(False, TRANSLATIONS["payment_precheckout_invalid"])]
