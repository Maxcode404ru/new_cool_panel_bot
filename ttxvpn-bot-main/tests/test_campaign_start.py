from types import SimpleNamespace

import pytest

from handlers import start
from services import api


class _Message:
    def __init__(self, text: str):
        self.text = text
        self.from_user = SimpleNamespace(
            id=123456,
            username="tester",
            first_name="Test",
            last_name="User",
            language_code="en",
        )
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append((text, kwargs))


def _patch_start(monkeypatch, register_calls):
    async def register_user(**kwargs):
        register_calls.append(kwargs)
        return {
            "telegram_id": 123456,
            "is_banned": False,
            "language_selected": True,
            "language_code": "en",
            "terms_accepted_at": "2026-01-01T00:00:00Z",
        }

    async def no_community_offer(*args, **kwargs):
        return None

    monkeypatch.setattr(start.api, "register_user", register_user)
    monkeypatch.setattr(start, "_needs_terms", lambda _: False)
    monkeypatch.setattr(start, "get_translations", lambda _: {})
    monkeypatch.setattr(start, "remember_language", lambda *_: None)
    monkeypatch.setattr(start, "build_welcome_text", lambda *_: "Welcome")
    monkeypatch.setattr(start, "main_reply_keyboard", lambda _: None)
    monkeypatch.setattr(start, "show_profile", no_community_offer)
    monkeypatch.setattr(start, "show_start_community_offer", no_community_offer)


@pytest.mark.parametrize(
    ("payload", "campaign_label", "referral_code"),
    [
        (None, None, None),
        ("c_spring-2026", "spring-2026", None),
        ("c_a_b", "a_b", None),
        ("ABC234", None, "ABC234"),
        ("c_bad.label", None, None),
        ("c_", None, None),
    ],
)
async def test_start_routes_campaign_and_referral_payloads_separately(
    monkeypatch, payload, campaign_label, referral_code,
):
    calls = []
    _patch_start(monkeypatch, calls)
    message = _Message("/start" if payload is None else f"/start {payload}")

    await start.cmd_start(message, {})

    assert len(calls) == 1
    assert calls[0]["campaign_label"] == campaign_label
    assert calls[0]["referral_code"] == referral_code


def test_campaign_payload_accepts_maximum_telegram_label_length():
    label = "A" * 62

    assert len(f"c_{label}") == 64
    assert start._parse_campaign_label(f"c_{label}") == label


@pytest.mark.parametrize(
    "payload",
    [
        "c_" + "a" * 63,
        "c_bad.label",
        "c_bad label",
        "c_тест",
    ],
)
def test_malformed_campaign_payloads_are_ignored(payload):
    assert start._parse_campaign_label(payload) is None
    assert start._REFERRAL_CODE_RE.fullmatch(payload) is None


async def test_topup_and_payment_start_links_keep_their_existing_routes(monkeypatch):
    calls = []
    _patch_start(monkeypatch, calls)
    invoices = []

    async def maintenance_guard(*args, **kwargs):
        return True

    async def get_payment_methods():
        return [{"provider": "stars"}]

    async def send_topup(message, amount, methods, translations, brand_name=None):
        invoices.append(("topup", amount, brand_name))

    async def send_subscription(
        message, plan_id, period_id, methods, translations, language, brand_name=None,
    ):
        invoices.append(("subscription", plan_id, period_id, brand_name))

    monkeypatch.setattr(start, "maintenance_guard", maintenance_guard)
    monkeypatch.setattr(start.api, "get_payment_methods", get_payment_methods)
    monkeypatch.setattr(start.pm, "stars_enabled", lambda _: True)
    monkeypatch.setattr(start.pm, "stars_topup_min_amount", lambda _: 1)
    monkeypatch.setattr(start, "_send_topup_stars_invoice", send_topup)
    monkeypatch.setattr(start, "_send_subscription_stars_invoice", send_subscription)

    await start.cmd_start(_Message("/start topup_250"), {})
    await start.cmd_start(_Message("/start pay_3_4"), {})

    assert invoices == [("topup", 250, None), ("subscription", 3, 4, None)]
    assert all(call["campaign_label"] is None and call["referral_code"] is None for call in calls)


async def test_register_user_serializes_campaign_without_dropping_existing_fields(monkeypatch):
    calls = []

    async def post(path, payload):
        calls.append((path, payload))
        return {"ok": True}

    monkeypatch.setattr(api, "_post", post)

    result = await api.register_user(
        telegram_id=123456,
        username="tester",
        first_name="Test",
        last_name="User",
        referral_code="ABC234",
        campaign_label="spring-2026",
    )

    assert result == {"ok": True}
    assert calls == [(
        "/api/users",
        {
            "telegram_id": 123456,
            "username": "tester",
            "first_name": "Test",
            "last_name": "User",
            "referral_code_used": "ABC234",
            "campaign_label": "spring-2026",
        },
    )]


async def test_register_user_omits_campaign_label_when_absent(monkeypatch):
    calls = []

    async def post(path, payload):
        calls.append((path, payload))
        return {"ok": True}

    monkeypatch.setattr(api, "_post", post)

    await api.register_user(123456, None, "Test", "User")

    assert calls == [(
        "/api/users",
        {
            "telegram_id": 123456,
            "username": None,
            "first_name": "Test",
            "last_name": "User",
            "referral_code_used": None,
        },
    )]
