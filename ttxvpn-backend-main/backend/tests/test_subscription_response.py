from decimal import Decimal

import pytest

from app.api.v1 import me_subscription as me
from app.models import Plan, PlanPeriod


def _session(user) -> dict:
    return {"user_id": user.id, "telegram_id": user.telegram_id, "permissions": []}


async def _make_plan_with_period(db) -> tuple[Plan, PlanPeriod]:
    plan = Plan(
        name="premium",
        price=Decimal("299.00"),
        duration_days=30,
        plan_type="periodic",
        name_ru="Премиум",
        name_en="Premium",
    )
    db.add(plan)
    await db.flush()
    period = PlanPeriod(plan_id=plan.id, duration_days=30, price=Decimal("299.00"))
    db.add(period)
    await db.commit()
    await db.refresh(plan)
    await db.refresh(period)
    return plan, period


@pytest.mark.parametrize("subscription_status", ["active", "expired"])
async def test_subscription_exposes_exact_plan_and_period_ids(
    db, make_user, subscription_status
):
    plan, period = await _make_plan_with_period(db)
    user = await make_user(
        telegram_id=930200001,
        subscription_status=subscription_status,
        current_plan_name=plan.name,
        current_plan_period_id=period.id,
    )

    result = await me.get_me_subscription(session=_session(user), db=db)

    assert result.current_plan_id == plan.id
    assert result.current_plan_period_id == period.id
    assert result.model_dump()["current_plan_id"] == plan.id
    assert result.model_dump()["current_plan_period_id"] == period.id


async def test_subscription_keeps_plan_id_when_current_period_is_null(db, make_user):
    plan, _period = await _make_plan_with_period(db)
    user = await make_user(
        telegram_id=930200002,
        current_plan_name=plan.name,
        current_plan_period_id=None,
    )

    result = await me.get_me_subscription(session=_session(user), db=db)

    assert result.current_plan_id == plan.id
    assert result.current_plan_period_id is None


async def test_subscription_serializes_both_ids_as_null_without_a_plan(db, make_user):
    user = await make_user(telegram_id=930200003)

    result = await me.get_me_subscription(session=_session(user), db=db)
    payload = result.model_dump()

    assert payload["current_plan_id"] is None
    assert payload["current_plan_period_id"] is None
