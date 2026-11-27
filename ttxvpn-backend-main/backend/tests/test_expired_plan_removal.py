from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.models import Plan
from app.services import remnawave
from app.services.user.pricing import plan_purchasable_by_user
from app.tasks import expired_plan_removal


def _ago(days: float) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=days)


@pytest.fixture
def calls(monkeypatch) -> list[dict]:
    recorded: list[dict] = []

    async def _update_user(**kwargs):
        recorded.append(kwargs)
        return {"id": kwargs["remnawave_id"]}

    monkeypatch.setattr(expired_plan_removal.remnawave, "update_user", _update_user)
    return recorded


async def test_plan_is_removed_after_30_days_without_a_subscription(db, make_user, calls):
    old = await make_user(
        telegram_id=810100001, remnawave_numeric_id=9001, subscription_status="expired",
        subscription_expires_at=_ago(31), current_plan_name="pro", current_plan_period_id=None,
        device_addon_count=2, device_addon_expires_at=_ago(31),
    )
    recent = await make_user(
        telegram_id=810100002, remnawave_numeric_id=9002, subscription_status="expired",
        subscription_expires_at=_ago(29), current_plan_name="pro",
    )
    active = await make_user(
        telegram_id=810100003, remnawave_numeric_id=9003, subscription_status="active",
        subscription_expires_at=_ago(40), current_plan_name="pro",
    )
    no_profile = await make_user(
        telegram_id=810100004, remnawave_numeric_id=None, subscription_status="expired",
        subscription_expires_at=_ago(60), current_plan_name="pro",
    )

    assert await expired_plan_removal.remove_long_expired_plans(db) == 2

    assert calls == [{"remnawave_id": 9001, "status": "DISABLED", "active_internal_squads": []}]
    for user in (old, recent, active, no_profile):
        await db.refresh(user)
    assert old.current_plan_name is None and old.current_plan_period_id is None
    assert old.device_addon_count == 0 and old.device_addon_expires_at is None
    assert old.subscription_status == "expired" and old.subscription_expires_at is not None
    assert no_profile.current_plan_name is None
    assert recent.current_plan_name == "pro"
    assert active.current_plan_name == "pro"
    assert await expired_plan_removal.remove_long_expired_plans(db) == 0


async def test_panel_failure_keeps_the_plan_for_the_next_run(db, make_user, monkeypatch):
    async def _unavailable(**kwargs):
        raise remnawave.RemnawaveUnavailable("panel down")

    monkeypatch.setattr(expired_plan_removal.remnawave, "update_user", _unavailable)
    user = await make_user(
        telegram_id=810100005, remnawave_numeric_id=9005, subscription_status="expired",
        subscription_expires_at=_ago(45), current_plan_name="pro",
    )

    assert await expired_plan_removal.remove_long_expired_plans(db) == 0

    await db.refresh(user)
    assert user.current_plan_name == "pro"


async def test_missing_panel_profile_still_clears_the_plan(db, make_user, monkeypatch):
    async def _not_found(**kwargs):
        raise remnawave.RemnawaveNotFound("gone")

    monkeypatch.setattr(expired_plan_removal.remnawave, "update_user", _not_found)
    user = await make_user(
        telegram_id=810100006, remnawave_numeric_id=9006, subscription_status="expired",
        subscription_expires_at=_ago(45), current_plan_name="pro",
    )

    assert await expired_plan_removal.remove_long_expired_plans(db) == 1

    await db.refresh(user)
    assert user.current_plan_name is None


async def test_archived_plan_cannot_be_bought_once_removed(db, make_user, calls):
    plan = Plan(
        name="legacy", short_name="legacy", price=Decimal("100.00"), duration_days=30, plan_type="periodic",
        name_ru="Legacy", name_en="Legacy", device_limit_default=3, is_archived=True,
    )
    db.add(plan)
    await db.commit()
    user = await make_user(
        telegram_id=810100007, remnawave_numeric_id=9007, subscription_status="expired",
        subscription_expires_at=_ago(31), current_plan_name="legacy",
    )

    await expired_plan_removal.remove_long_expired_plans(db)

    await db.refresh(user)
    assert plan_purchasable_by_user(plan, user, datetime.now(timezone.utc)) is False


async def test_renewal_during_the_panel_call_keeps_the_new_plan(db, make_user, monkeypatch):
    user = await make_user(
        telegram_id=810100020, remnawave_numeric_id=9020, subscription_status="expired",
        subscription_expires_at=_ago(45), current_plan_name="pro",
    )
    db.add(Plan(
        name="max", name_ru="max", name_en="max", price=Decimal("100.00"), duration_days=30,
        plan_type="periodic", device_limit_default=3, squad_ids=["sq-max"],
    ))
    await db.commit()
    renewed_until = datetime.now(timezone.utc) + timedelta(days=30)
    recorded: list[dict] = []

    async def _update_user(**kwargs):
        recorded.append(kwargs)
        if len(recorded) == 1:
            user.subscription_status = "active"
            user.subscription_expires_at = renewed_until
            user.current_plan_name = "max"
            await db.commit()
        return {"id": kwargs["remnawave_id"]}

    monkeypatch.setattr(expired_plan_removal.remnawave, "update_user", _update_user)

    assert await expired_plan_removal.remove_long_expired_plans(db) == 0

    await db.refresh(user)
    assert (user.current_plan_name, user.subscription_status) == ("max", "active")
    assert recorded == [
        {"remnawave_id": 9020, "status": "DISABLED", "active_internal_squads": []},
        {"remnawave_id": 9020, "status": "ACTIVE", "active_internal_squads": ["sq-max"]},
    ]


async def test_renewal_before_the_run_reaches_the_user_skips_the_panel(db, make_user, calls):
    user = await make_user(
        telegram_id=810100021, remnawave_numeric_id=9021, subscription_status="expired",
        subscription_expires_at=_ago(45), current_plan_name="pro",
    )
    original_scalars = db.scalars

    async def _scalars_then_renew(statement, *args, **kwargs):
        result = await original_scalars(statement, *args, **kwargs)
        user.subscription_status = "active"
        user.subscription_expires_at = datetime.now(timezone.utc) + timedelta(days=30)
        await db.flush()
        return result

    db.scalars = _scalars_then_renew
    try:
        assert await expired_plan_removal.remove_long_expired_plans(db) == 0
    finally:
        db.scalars = original_scalars

    assert calls == []
    await db.refresh(user)
    assert user.current_plan_name == "pro"
