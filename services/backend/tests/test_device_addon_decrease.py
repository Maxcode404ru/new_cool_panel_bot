from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.models import User
from app.services import user_service


def test_decrease_rejects_target_above_current():
    now = datetime.now(timezone.utc)
    user = User(telegram_id=1, device_addon_count=5, device_addon_expires_at=now + timedelta(days=1))
    success, reason = user_service.schedule_device_addon_decrease(user, 7)
    assert success is False
    assert reason == "not_a_decrease"


def test_decrease_rejects_negative_target():
    now = datetime.now(timezone.utc)
    user = User(telegram_id=1, device_addon_count=5, device_addon_expires_at=now + timedelta(days=1))
    success, reason = user_service.schedule_device_addon_decrease(user, -1)
    assert success is False
    assert reason == "not_a_decrease"


def test_decrease_schedules_without_immediate_effect():
    now = datetime.now(timezone.utc)
    user = User(telegram_id=1, device_addon_count=5, device_addon_expires_at=now + timedelta(days=1))
    success, reason = user_service.schedule_device_addon_decrease(user, 2)
    assert (success, reason) == (True, "ok")
    assert user.device_addon_count == 5
    assert user.device_addon_pending_count == 2


def test_decrease_to_current_value_cancels_a_pending_decrease():
    now = datetime.now(timezone.utc)
    user = User(
        telegram_id=1, device_addon_count=5, device_addon_expires_at=now + timedelta(days=1),
        device_addon_pending_count=2,
    )
    success, reason = user_service.schedule_device_addon_decrease(user, 5)
    assert (success, reason) == (True, "ok")
    assert user.device_addon_pending_count is None
