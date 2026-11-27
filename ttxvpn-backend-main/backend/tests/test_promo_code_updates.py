from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.api.v1.admin_promo import AdminPromoCodeUpdate, update_admin_promo_code
from app.models import Payment, Plan, PromoCode, User
from app.services import user_service


@pytest.fixture(autouse=True)
def _fake_provisioning(monkeypatch):
    async def _provision(db, user, *, expire_at, plan=None, **kwargs):
        user.subscription_status = "active"
        user.subscription_expires_at = expire_at
        if plan is not None:
            user.current_plan_name = plan.name
        await db.commit()
        await db.refresh(user)
        return user

    monkeypatch.setattr("app.services.user.promo.provision_remnawave", _provision)


async def _plan(db, name: str) -> Plan:
    plan = Plan(
        name=name, short_name=name, price=Decimal("300.00"), duration_days=30,
        plan_type="periodic", name_ru=name, name_en=name, device_limit_default=3,
    )
    db.add(plan)
    await db.commit()
    await db.refresh(plan)
    return plan


async def _promo(db, code: str, promo_type: str, **fields) -> PromoCode:
    promo = PromoCode(
        code=code, promo_type=promo_type, max_uses=0, is_active=True,
        expires_at=datetime.now(timezone.utc) + timedelta(days=30), **fields,
    )
    db.add(promo)
    await db.commit()
    await db.refresh(promo)
    return promo


async def _activate(db, user: User, code: str) -> dict:
    result = await user_service.apply_promo_code(db, user, code)
    assert result["status"] == "success", result
    await db.refresh(user)
    return result


async def test_discount_change_applies_to_next_activation_only(db, make_user):
    plan = await _plan(db, "PRO")
    promo = await _promo(db, "SALE", "discount", discount_percent=30, discount_duration_hours=0)
    first = await make_user(telegram_id=932000001)
    second = await make_user(telegram_id=932000002)

    assert (await _activate(db, first, "SALE"))["discount_percent"] == 30
    await update_admin_promo_code(
        promo.id, AdminPromoCodeUpdate(discount_percent=10, discount_plan_id=plan.id, discount_duration_hours=2),
        db=db,
    )
    result = await _activate(db, second, "SALE")

    assert result["discount_percent"] == 10
    assert (second.active_discount_percent, second.active_discount_plan_id) == (10, plan.id)
    assert second.active_discount_expires_at is not None
    assert (first.active_discount_percent, first.active_discount_plan_id) == (30, None)
    assert first.active_discount_expires_at is None
    discounted = await user_service.resolve_discounted_price(db, second, plan.id, plan.price)
    assert (discounted.price, discounted.discount_percent) == (Decimal("270"), 10)
    recorded = (await db.execute(
        Payment.__table__.select().where(Payment.promo_code == "SALE").order_by(Payment.id)
    )).all()
    assert [row.promo_discount_percent for row in recorded] == [30, 10]


async def test_balance_change_applies_to_next_activation_only(db, make_user):
    promo = await _promo(db, "CASH", "balance_topup", balance_amount=Decimal("100.00"))
    first = await make_user(telegram_id=932000011)
    second = await make_user(telegram_id=932000012)

    await _activate(db, first, "CASH")
    await update_admin_promo_code(promo.id, AdminPromoCodeUpdate(balance_amount=Decimal("25.00")), db=db)
    result = await _activate(db, second, "CASH")

    assert result["amount"] == "25.00"
    assert (first.balance, second.balance) == (Decimal("100.00"), Decimal("25.00"))


async def test_subscription_days_change_applies_to_next_activation_only(db, make_user):
    await _plan(db, "PRO")
    promo = await _promo(db, "DAYS", "subscription_days", subscription_days=7)
    expires_at = datetime.now(timezone.utc) + timedelta(days=10)
    first = await make_user(
        telegram_id=932000021, subscription_status="active", current_plan_name="PRO", subscription_expires_at=expires_at,
    )
    second = await make_user(
        telegram_id=932000022, subscription_status="active", current_plan_name="PRO", subscription_expires_at=expires_at,
    )

    await _activate(db, first, "DAYS")
    await update_admin_promo_code(promo.id, AdminPromoCodeUpdate(subscription_days=2), db=db)
    result = await _activate(db, second, "DAYS")

    assert result["days"] == 2
    assert first.subscription_expires_at == expires_at + timedelta(days=7)
    assert second.subscription_expires_at == expires_at + timedelta(days=2)


async def test_full_plan_change_applies_to_next_activation_only(db, make_user):
    old_plan = await _plan(db, "PRO")
    new_plan = await _plan(db, "MAX")
    promo = await _promo(db, "GIFT", "full_plan", plan_id=old_plan.id, plan_duration_days=30)
    first = await make_user(telegram_id=932000031)
    second = await make_user(telegram_id=932000032)

    await _activate(db, first, "GIFT")
    await update_admin_promo_code(
        promo.id, AdminPromoCodeUpdate(plan_id=new_plan.id, plan_duration_days=5), db=db,
    )
    result = await _activate(db, second, "GIFT")

    assert result["days"] == 5
    assert (first.current_plan_name, second.current_plan_name) == ("PRO", "MAX")
    first_term = first.subscription_expires_at - datetime.now(timezone.utc)
    second_term = second.subscription_expires_at - datetime.now(timezone.utc)
    assert timedelta(days=29) < first_term <= timedelta(days=30)
    assert timedelta(days=4) < second_term <= timedelta(days=5)
