from handlers import menu
from handlers.start import build_profile_text
from middlewares.i18n import get_translations
from utils import helpers

FROZEN = {
    "telegram_id": 777,
    "first_name": "Ann",
    "balance": "-300.00",
    "subscription_status": "inactive",
    "subscription_expires_at": None,
    "subscription_frozen_at": "2026-10-28T10:00:00Z",
    "subscription_frozen_seconds": 12 * 86400 + 1,
    "current_plan_name": "STANDARD",
    "created_at": "2026-01-01T00:00:00Z",
}

RESTORED = {
    **FROZEN,
    "balance": "50.00",
    "subscription_status": "active",
    "subscription_expires_at": "2026-11-10T10:00:00Z",
    "subscription_frozen_at": None,
    "subscription_frozen_seconds": None,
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


# ─── Profile ─────────────────────────────────────────────────────────────────

def test_frozen_profile_shows_paused_days_and_required_top_up():
    t = get_translations("ru")
    text = build_profile_text(FROZEN, t)
    assert "Подписка приостановлена" in text
    assert "13" in text
    assert "300.00 ₽" in text
    assert t["subscription_inactive"].format(e_no=helpers.e("status_inactive")) not in text


def test_restored_profile_shows_active_subscription():
    t = get_translations("en")
    text = build_profile_text(RESTORED, t)
    assert "10.11.2026" in text
    assert "paused" not in text


def test_missing_or_null_freeze_fields_mean_not_frozen():
    legacy = {key: value for key, value in RESTORED.items() if not key.startswith("subscription_frozen")}
    assert not helpers.is_subscription_frozen(legacy)
    assert not helpers.is_subscription_frozen(RESTORED)
    assert helpers.frozen_notice(legacy, get_translations("ru")) == ""


def test_frozen_user_with_cleared_debt_is_told_it_resumes():
    t = get_translations("en")
    text = build_profile_text({**FROZEN, "balance": "0.00"}, t)
    assert t["subscription_frozen_resuming"] in text


# ─── Purchase flows ──────────────────────────────────────────────────────────

async def test_frozen_connection_screen_explains_pause(monkeypatch):
    async def frozen_user(*args, **kwargs):
        return FROZEN

    monkeypatch.setattr(menu, "get_user_or_error", frozen_user)
    call = _Call()

    await menu.cb_connection(call, _State(), get_translations("en"))

    text = call.message.edits[-1][0]
    assert "Subscription paused" in text
    assert "300.00 ₽" in text


def test_subscription_paid_in_debt_reports_pause_instead_of_expiry():
    t = get_translations("ru")
    text = helpers.subscription_success_text(FROZEN, t)
    assert "Оплата прошла успешно" in text
    assert "Подписка приостановлена" in text
    assert "активирована" not in text
    assert "10.11.2026" in helpers.subscription_success_text(RESTORED, t)


def test_top_up_that_leaves_debt_keeps_pause_notice():
    t = get_translations("en")
    partial = {**FROZEN, "balance": "-100.00"}
    assert "100.00 ₽" in helpers.topup_success_text("-100.00", partial, t)
    assert "paused" not in helpers.topup_success_text("50.00", RESTORED, t)
