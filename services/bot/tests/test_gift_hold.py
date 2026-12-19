from types import SimpleNamespace
from unittest.mock import AsyncMock

from handlers import menu
from handlers.start import build_profile_text
from middlewares.i18n import get_translations
from utils import helpers

USER = {
    "telegram_id": 777,
    "first_name": "Ann",
    "balance": "10.00",
    "subscription_status": "active",
    "subscription_expires_at": "2026-12-20T00:00:00Z",
    "current_plan_name": "STANDARD",
    "created_at": "2026-01-01T00:00:00Z",
}


class _Message:
    def __init__(self):
        self.edits = []

    async def edit_text(self, text, **kwargs):
        self.edits.append((text, kwargs))


class _Call:
    def __init__(self):
        self.message = _Message()

    async def answer(self, *args, **kwargs):
        pass


class _State:
    async def clear(self):
        pass


def test_gift_paused_profile_explains_resume_without_buyer_details():
    t = get_translations("ru")
    user = {**USER, "gift_hold_status": "gift_paused"}

    text = build_profile_text(user, t)

    assert "подарок" in text.lower()
    assert "возобновятся" in text
    assert "покупател" in text.lower()
    # No buyer identity or buyer balance is exposed by the notice itself.
    notice = helpers.gift_hold_notice(user, t)
    assert "777" not in notice
    assert "10.00" not in notice


def test_personal_period_is_not_reported_as_paused_gift():
    t = get_translations("en")

    assert helpers.gift_hold_notice({**USER, "gift_hold_status": "personal_period"}, t) == ""
    text = build_profile_text({**USER, "gift_hold_status": "personal_period"}, t)
    assert "paused" not in text.lower()


def test_missing_or_null_gift_hold_status_keeps_old_behavior():
    t = get_translations("ru")
    legacy = {key: value for key, value in USER.items() if key != "gift_hold_status"}

    assert helpers.gift_hold_notice(legacy, t) == ""
    assert helpers.gift_hold_notice({**USER, "gift_hold_status": None}, t) == ""
    assert helpers.gift_hold_notice(None, t) == ""
    assert build_profile_text(legacy, t) == build_profile_text(
        {**USER, "gift_hold_status": None}, t,
    )


def test_subscription_success_mentions_paused_gift():
    t = get_translations("en")
    user = {
        **USER,
        "gift_hold_status": "gift_paused",
        "subscription_expires_at": "2026-12-20T00:00:00Z",
    }

    text = helpers.subscription_success_text(user, t)

    assert "Payment successful" in text
    assert "Gift days resume" in text


async def test_connection_screen_shows_gift_pause_notice(monkeypatch):
    user = {
        **USER,
        "subscription_url": "https://connect.example.invalid/sub",
        "gift_hold_status": "gift_paused",
    }

    async def get_user(*_args, **_kwargs):
        return user

    monkeypatch.setattr(menu, "get_user_or_error", get_user)
    call = _Call()

    await menu.cb_connection(call, _State(), get_translations("en"))

    text = call.message.edits[-1][0]
    assert "Gift days resume" in text
    assert "buyer's outstanding balance" in text
    assert "https://connect.example.invalid/sub" in text


async def test_connection_screen_personal_period_has_no_pause_notice(monkeypatch):
    user = {
        **USER,
        "subscription_url": "https://connect.example.invalid/sub",
        "gift_hold_status": "personal_period",
    }

    async def get_user(*_args, **_kwargs):
        return user

    monkeypatch.setattr(menu, "get_user_or_error", get_user)
    call = _Call()

    await menu.cb_connection(call, _State(), get_translations("en"))

    assert "paused" not in call.message.edits[-1][0].lower()
