from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

from handlers import start
from services import api


class _Message:
    def __init__(self, text: str = "/start"):
        self.text = text
        self.from_user = SimpleNamespace(
            id=123456,
            username="tester",
            first_name="Test",
            last_name="User",
            language_code="en",
        )
        self.answer = AsyncMock()
        self.answer_invoice = AsyncMock()
        self.edit_text = AsyncMock()


_USER = {
    "telegram_id": 123456,
    "is_banned": False,
    "language_selected": True,
    "language_code": "en",
}


def _patch_start(monkeypatch, status: dict, accepted_calls: list, user: dict | None = None):
    async def noop(*_args, **_kwargs):
        return None

    async def accept_bot_terms(**kwargs):
        accepted_calls.append(kwargs)
        return dict(user or _USER)

    monkeypatch.setattr(start.api, "get_bot_terms_status", AsyncMock(return_value=status))
    monkeypatch.setattr(start.api, "get_user", AsyncMock(return_value=dict(user or _USER)))
    monkeypatch.setattr(start.api, "accept_bot_terms", accept_bot_terms)
    monkeypatch.setattr(start.api, "get_documents", AsyncMock(return_value=[]))
    monkeypatch.setattr(start.api, "get_branding_name", AsyncMock(return_value="Brand"))
    monkeypatch.setattr(start, "remember_language", lambda *_: None)
    monkeypatch.setattr(start, "build_welcome_text", lambda *_: "Welcome")
    monkeypatch.setattr(start, "main_reply_keyboard", lambda _: None)
    monkeypatch.setattr(start, "show_profile", noop)
    monkeypatch.setattr(start, "show_start_community_offer", noop)


def _state() -> FSMContext:
    return FSMContext(
        storage=MemoryStorage(),
        key=StorageKey(bot_id=1, chat_id=123456, user_id=123456),
    )


@pytest.mark.parametrize(
    ("payload", "campaign_label", "referral_code"),
    [
        (None, None, None),
        ("spring-2026", "spring-2026", None),
        ("a_b", "a_b", None),
        ("ABC234", "ABC234", "ABC234"),
        ("c_spring-2026", None, None),
        ("c_bad.label", None, None),
        ("c_", None, None),
        ("topup_250", None, None),
        ("pay_3_4", None, None),
    ],
)
async def test_terms_acceptance_preserves_campaign_and_referral_payloads(
    monkeypatch, payload, campaign_label, referral_code,
):
    accepted = []
    _patch_start(
        monkeypatch,
        {"user_exists": False, "terms_accepted": False, "language_code": None},
        accepted,
    )
    state = _state()
    message = _Message("/start" if payload is None else f"/start {payload}")

    await start.cmd_start(message, {}, state)
    assert accepted == []

    # Telegram's callback carries the gate message, not the original /start.
    gate_text = message.answer.call_args.args[0]
    assert payload is None or payload not in gate_text
    gate = _Message(gate_text)
    call = SimpleNamespace(
        data="terms:accept:new",
        from_user=message.from_user,
        message=gate,
        answer=AsyncMock(),
    )
    await start.cb_accept_terms(call, {}, state)

    assert len(accepted) == 1
    assert accepted[0]["campaign_label"] == campaign_label
    assert accepted[0]["referral_code"] == referral_code
    assert (await state.get_data()) == {}


async def test_login_payload_keeps_priority_and_stores_no_campaign(monkeypatch):
    state = _state()
    message = _Message("/start loginAB12CD34")
    confirm = AsyncMock()
    monkeypatch.setattr(start.login, "confirm_login_code", confirm)
    monkeypatch.setattr(
        start.api, "get_bot_terms_status",
        AsyncMock(side_effect=AssertionError("login must run before the terms gate")),
    )

    await start.cmd_start(message, {}, state)

    confirm.assert_awaited_once()
    assert (await state.get_data()) == {}


def test_campaign_payload_accepts_maximum_telegram_label_length():
    label = "A" * 62

    assert start._parse_campaign_label(label) == label
    assert start._REFERRAL_CODE_RE.fullmatch(label) is None


@pytest.mark.parametrize(
    "payload",
    [
        "a" * 63,
        "bad.label",
        "bad label",
        "тест",
        "c_" + "a" * 61,
    ],
)
def test_malformed_campaign_payloads_are_ignored(payload):
    assert start._parse_campaign_label(payload) is None


async def test_topup_and_payment_start_links_keep_their_existing_routes(monkeypatch):
    accepted = []
    _patch_start(
        monkeypatch,
        {"user_exists": True, "terms_accepted": True, "language_code": "en"},
        accepted,
    )
    invoices = []

    async def maintenance_guard(*_args, **_kwargs):
        return True

    async def get_payment_methods():
        return [{"provider": "stars"}]

    async def send_topup(message, translations, telegram_id, amount, **_kwargs):
        invoices.append(("topup", amount, telegram_id))

    async def send_subscription(message, plan_id, period_id, translations, language, brand_name=None):
        invoices.append(("subscription", plan_id, period_id))

    monkeypatch.setattr(start, "maintenance_guard", maintenance_guard)
    monkeypatch.setattr(start.api, "get_payment_methods", get_payment_methods)
    monkeypatch.setattr(start.pm, "stars_enabled", lambda _: True)
    monkeypatch.setattr(start, "send_topup_stars_invoice", send_topup)
    monkeypatch.setattr(start, "_send_pay_deeplink_stars", send_subscription)

    await start.cmd_start(_Message("/start topup_250"), {})
    await start.cmd_start(_Message("/start pay_3_4"), {})

    assert invoices == [("topup", 250, 123456), ("subscription", 3, 4)]
    assert accepted == []


async def test_accept_bot_terms_serializes_campaign_without_dropping_fields(monkeypatch):
    calls = []

    async def post(path, payload):
        calls.append((path, payload))
        return {"ok": True}

    monkeypatch.setattr(api, "_post", post)

    result = await api.accept_bot_terms(
        telegram_id=123456,
        username="tester",
        first_name="Test",
        last_name="User",
        language_code="en",
        referral_code="ABC234",
        campaign_label="spring-2026",
    )

    assert result == {"ok": True}
    assert calls == [(
        "/api/internal/bot/terms/accept",
        {
            "telegram_id": 123456,
            "username": "tester",
            "first_name": "Test",
            "last_name": "User",
            "language_code": "en",
            "referral_code_used": "ABC234",
            "campaign_label": "spring-2026",
        },
    )]


async def test_accept_bot_terms_omits_campaign_label_when_absent(monkeypatch):
    calls = []

    async def post(path, payload):
        calls.append((path, payload))
        return {"ok": True}

    monkeypatch.setattr(api, "_post", post)

    await api.accept_bot_terms(123456, None, "Test", "User", "en")

    assert calls == [(
        "/api/internal/bot/terms/accept",
        {
            "telegram_id": 123456,
            "username": None,
            "first_name": "Test",
            "last_name": "User",
            "language_code": "en",
            "referral_code_used": None,
        },
    )]


def test_plain_payload_matching_both_namespaces_forwards_both():
    assert start._parse_start_args("ABC234") == ("ABC234", "ABC234", None, None)


def test_legacy_c_prefix_is_neither_campaign_nor_referral():
    assert start._parse_start_args("c_ABC234") == (None, None, None, None)
    assert start._parse_start_args("c_spring-2026") == (None, None, None, None)


async def test_existing_user_start_with_campaign_payload_does_not_reaccept_terms(monkeypatch):
    accepted = []
    _patch_start(
        monkeypatch,
        {"user_exists": True, "terms_accepted": True, "language_code": "en"},
        accepted,
    )

    await start.cmd_start(_Message("/start spring-2026"), {})

    assert accepted == []
