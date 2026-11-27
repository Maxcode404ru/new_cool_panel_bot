import json
import logging
import pathlib
from types import SimpleNamespace
from unittest.mock import AsyncMock

from aiogram.enums import ChatType

from handlers.payment import stars, topup
from utils import helpers
from utils.stars_payload import (
    STARS_PAYLOAD_VERSION,
    build_subscription_stars_payload,
    build_topup_stars_payload,
    parse_stars_invoice_payload,
)

ROOT = pathlib.Path(__file__).resolve().parent.parent
TRANSLATIONS = json.loads((ROOT / "locales" / "ru.json").read_text(encoding="utf-8"))


class _User:
    def __init__(self, uid: int = 77):
        self.id = uid


class _FakeQuery:
    """PreCheckoutQuery stand-in: records the ok/error_message it answered."""

    def __init__(self, payload: str | dict, uid: int = 77):
        self.from_user = _User(uid)
        self.invoice_payload = payload if isinstance(payload, str) else json.dumps(payload)
        self.answered: list[tuple[bool, str | None]] = []

    async def answer(self, ok: bool, error_message: str | None = None):
        self.answered.append((ok, error_message))


def _subscription_payload(uid: int = 77) -> str:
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


async def test_active_user_is_approved_for_stars_pre_checkout(monkeypatch):
    _patch_user(monkeypatch, {"telegram_id": 77, "is_banned": False})
    query = _FakeQuery(_subscription_payload())
    await stars.pre_checkout(query, TRANSLATIONS)
    assert query.answered == [(True, None)]


async def test_active_user_topup_is_approved_with_current_payload(monkeypatch):
    _patch_user(monkeypatch, {"telegram_id": 77, "is_banned": False})
    query = _FakeQuery(build_topup_stars_payload(telegram_id=77, stars_amount=100))

    await stars.pre_checkout(query, TRANSLATIONS)

    assert query.answered == [(True, None)]


async def test_banned_user_is_rejected_before_stars_charge(monkeypatch):
    """A refusal here is free; the same ban at successful_payment would mean
    the money was taken and the backend recorded nothing."""
    _patch_user(monkeypatch, {"telegram_id": 77, "is_banned": True})
    query = _FakeQuery(_subscription_payload())
    await stars.pre_checkout(query, TRANSLATIONS)
    ok, error = query.answered[0]
    assert ok is False
    assert TRANSLATIONS["error_banned"] in error


async def test_stars_pre_checkout_error_is_truncated_to_telegram_limit(monkeypatch):
    _patch_user(monkeypatch, {"telegram_id": 77, "is_banned": True, "ban_reason": "y" * 500})
    query = _FakeQuery(_subscription_payload())
    await stars.pre_checkout(query, TRANSLATIONS)
    ok, error = query.answered[0]
    assert ok is False
    assert len(error) <= stars.PRE_CHECKOUT_ERROR_MAX_CHARS


async def test_stars_pre_checkout_rejects_when_user_backend_is_unreachable(monkeypatch):
    _patch_user(monkeypatch, RuntimeError("backend down"))
    query = _FakeQuery({"user_id": 77, "plan_id": 1})
    await stars.pre_checkout(query, TRANSLATIONS)
    assert query.answered[0][0] is False


async def test_stars_pre_checkout_rejects_when_maintenance_is_active(monkeypatch):
    _patch_user(monkeypatch, {"telegram_id": 77, "is_banned": False})

    async def active_maintenance(lang):
        return {"active": True, "message": "Платежи временно отключены."}

    monkeypatch.setattr(stars.api, "get_maintenance", active_maintenance)
    query = _FakeQuery(_subscription_payload())

    await stars.pre_checkout(query, TRANSLATIONS)

    ok, error = query.answered[0]
    assert ok is False
    assert "Платежи временно отключены." in error


async def test_stars_pre_checkout_rejects_when_maintenance_status_is_unreachable(monkeypatch):
    _patch_user(monkeypatch, {"telegram_id": 77, "is_banned": False})

    async def unavailable_maintenance(lang):
        raise RuntimeError("backend down")

    monkeypatch.setattr(stars.api, "get_maintenance", unavailable_maintenance)
    query = _FakeQuery(_subscription_payload())

    await stars.pre_checkout(query, TRANSLATIONS)

    ok, error = query.answered[0]
    assert ok is False
    assert "Что-то пошло не так" in error


async def test_stars_pre_checkout_rejects_foreign_payload_without_user_lookup(monkeypatch):
    async def must_not_be_called(uid):
        raise AssertionError("ban check must not run for a mismatched payload")

    monkeypatch.setattr(helpers.api, "get_user", must_not_be_called)
    query = _FakeQuery(_subscription_payload(uid=999), uid=77)
    await stars.pre_checkout(query, TRANSLATIONS)
    assert query.answered == [(False, TRANSLATIONS["payment_precheckout_invalid"])]


async def test_stars_pre_checkout_rejects_legacy_invoices_before_backend_calls(monkeypatch):
    async def must_not_be_called(*args, **kwargs):
        raise AssertionError("legacy invoice must be rejected before backend calls")

    monkeypatch.setattr(stars.api, "get_maintenance", must_not_be_called)
    monkeypatch.setattr(helpers.api, "get_user", must_not_be_called)

    legacy_subscription = _subscription_payload().replace(f"{STARS_PAYLOAD_VERSION}:", "s1:", 1)
    legacy_topup = json.dumps({"topup": True, "user_id": 77, "stars_amount": 100})
    for payload in (legacy_subscription, legacy_topup):
        query = _FakeQuery(payload)
        await stars.pre_checkout(query, TRANSLATIONS)
        assert query.answered == [(False, TRANSLATIONS["payment_precheckout_invalid"])]


async def test_topup_stars_payload_uses_current_private_flow_version():
    raw_payload = build_topup_stars_payload(telegram_id=77, stars_amount=100)

    assert raw_payload.startswith(f"{STARS_PAYLOAD_VERSION}:t:")
    assert parse_stars_invoice_payload(raw_payload) == {
        "topup": True,
        "user_id": 77,
        "stars_amount": 100,
        "payload_version": STARS_PAYLOAD_VERSION,
    }


async def test_stars_pre_checkout_rejects_malformed_payload(monkeypatch):
    query = _FakeQuery({"user_id": 77})
    query.invoice_payload = "not json"
    await stars.pre_checkout(query, TRANSLATIONS)
    assert query.answered == [(False, TRANSLATIONS["payment_precheckout_error"])]


async def test_group_receipt_settles_previously_approved_payment_without_chat_reply(monkeypatch):
    payload = _subscription_payload().replace(f"{STARS_PAYLOAD_VERSION}:", "s1:", 1)
    message = SimpleNamespace(
        chat=SimpleNamespace(type=ChatType.GROUP, id=-100),
        from_user=_User(77),
        successful_payment=SimpleNamespace(
            invoice_payload=payload,
            telegram_payment_charge_id="charge-1",
            total_amount=100,
        ),
        answer=AsyncMock(),
    )
    activate = AsyncMock(return_value={"subscription_expires_at": "2027-01-01T00:00:00Z"})
    monkeypatch.setattr(stars.api, "activate_subscription_stars", activate)

    await stars.successful_payment(message, TRANSLATIONS)

    activate.assert_awaited_once()
    assert activate.await_args.kwargs["telegram_id"] == 77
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


async def test_menu_topup_stars_invoice_is_approved_by_pre_checkout(monkeypatch):
    _patch_user(monkeypatch, {"telegram_id": 77, "is_banned": False})
    message = SimpleNamespace(answer_invoice=AsyncMock())
    methods = [{"provider": "stars", "rate_to_rub": "1.5"}]

    async def get_branding_name():
        return "NexVPN"

    monkeypatch.setattr(topup.api, "get_branding_name", get_branding_name)

    await topup._create_topup_invoice(
        message, TRANSLATIONS, 77, "stars", None, "Telegram Stars", 150, methods,
    )

    payload = message.answer_invoice.await_args.kwargs["payload"]
    assert parse_stars_invoice_payload(payload)["payload_version"] == STARS_PAYLOAD_VERSION

    query = _FakeQuery(payload)
    await stars.pre_checkout(query, TRANSLATIONS)
    assert query.answered == [(True, None)]
