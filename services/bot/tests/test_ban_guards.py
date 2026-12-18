import json
import pathlib
import re

import pytest

from utils import helpers

ROOT = pathlib.Path(__file__).resolve().parent.parent
TRANSLATIONS = json.loads((ROOT / "locales" / "ru.json").read_text(encoding="utf-8"))


class _FakeUser:
    def __init__(self, uid: int = 1):
        self.id = uid


class _FakeCall:
    """Minimal CallbackQuery stand-in: records what the handler answered."""

    def __init__(self):
        self.from_user = _FakeUser()
        self.answers: list[tuple[str, bool]] = []

    async def answer(self, text: str = "", show_alert: bool = False, **kwargs):
        self.answers.append((text, show_alert))


async def test_ban_guard_allows_active_user(monkeypatch):
    async def fake_get_user(uid):
        return {"telegram_id": uid, "is_banned": False}

    monkeypatch.setattr(helpers.api, "get_user", fake_get_user)
    call = _FakeCall()
    assert await helpers.get_user_or_error(call, TRANSLATIONS) is not None
    assert call.answers == []


async def test_ban_guard_rejects_banned_user(monkeypatch):
    async def fake_get_user(uid):
        return {"telegram_id": uid, "is_banned": True, "ban_reason": "spam"}

    monkeypatch.setattr(helpers.api, "get_user", fake_get_user)
    call = _FakeCall()
    assert await helpers.get_user_or_error(call, TRANSLATIONS) is None
    text, alert = call.answers[0]
    assert alert is True
    assert TRANSLATIONS["error_banned"] in text


async def test_ban_guard_rejects_unknown_user(monkeypatch):
    async def fake_get_user(uid):
        return None

    monkeypatch.setattr(helpers.api, "get_user", fake_get_user)
    call = _FakeCall()
    assert await helpers.get_user_or_error(call, TRANSLATIONS) is None
    assert call.answers[0][1] is True


async def test_ban_guard_rejects_when_backend_fails(monkeypatch):
    async def fake_get_user(uid):
        raise RuntimeError("backend down")

    monkeypatch.setattr(helpers.api, "get_user", fake_get_user)
    call = _FakeCall()
    assert await helpers.get_user_or_error(call, TRANSLATIONS) is None
    assert call.answers[0][1] is True


async def test_ban_alert_truncates_long_reason_to_telegram_limit(monkeypatch):
    """answerCallbackQuery rejects text over 200 characters outright."""
    async def fake_get_user(uid):
        return {"telegram_id": uid, "is_banned": True, "ban_reason": "x" * 400}

    monkeypatch.setattr(helpers.api, "get_user", fake_get_user)
    call = _FakeCall()
    assert await helpers.get_user_or_error(call, TRANSLATIONS) is None
    text, alert = call.answers[0]
    assert alert is True
    assert len(text) <= helpers.ALERT_MAX_CHARS


async def test_block_reason_reports_ban_active_user_and_backend_failure(monkeypatch):
    async def banned(uid):
        return {"telegram_id": uid, "is_banned": True}

    async def active(uid):
        return {"telegram_id": uid, "is_banned": False}

    async def broken(uid):
        raise RuntimeError("backend down")

    monkeypatch.setattr(helpers.api, "get_user", banned)
    assert await helpers.block_reason(1, TRANSLATIONS) is not None

    monkeypatch.setattr(helpers.api, "get_user", active)
    assert await helpers.block_reason(1, TRANSLATIONS) is None

    monkeypatch.setattr(helpers.api, "get_user", broken)
    assert await helpers.block_reason(1, TRANSLATIONS) is not None


# ─── Static guarantee: money screens must go through the ban gate ────────────

_MONEY_HANDLERS = {
    "handlers/menu.py": [
        "show_plan_catalog", "cb_subscribe", "cb_plan_selected", "cb_period_selected",
    ],
    "handlers/payment/topup.py": ["cb_topup_start", "cb_topup_method", "process_topup_amount"],
    "handlers/payment/stars.py": ["_create_stars_invoice"],
    "handlers/payment/providers.py": [
        "_purchase_balance",
        "cb_pay_heleket_method",
        "cb_pay_platega_method",
        "cb_pay_anore_method",
        "cb_check_payment",
    ],
    "handlers/payment/devices.py": ["cb_device_adjust_start", "cb_device_adjust_confirm"],
    "handlers/payment/gifts.py": [
        "_gift_state", "cb_gift_plan", "cb_gift_period", "cb_gift_confirm",
    ],
    "handlers/promo.py": ["_activate_promo_code"],
}


def _handler_body(source: str, name: str) -> str:
    match = re.search(rf"async def {name}\(.*?\n(.*?)(?=\n@router|\nasync def |\ndef |\Z)", source, re.S)
    assert match, f"handler {name} not found"
    return match.group(1)


@pytest.mark.parametrize(
    "path,handler",
    [(path, handler) for path, handlers in _MONEY_HANDLERS.items() for handler in handlers],
)
def test_payment_handlers_require_the_ban_guard(path, handler):
    body = _handler_body((ROOT / path).read_text(encoding="utf-8"), handler)
    assert "get_user_or_error" in body, (
        f"{path}:{handler} reaches a payment screen without the ban gate"
    )
