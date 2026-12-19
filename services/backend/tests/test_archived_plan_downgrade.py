from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.models import Plan
from app.tasks.archived_plan_downgrade import run_archived_plan_downgrade_check
from tests.test_payment_methods import _make_plan_and_period


def _session_factory_for(db):
    class _Ctx:
        async def __aenter__(self):
            return db

        async def __aexit__(self, *exc):
            return False

    return lambda: _Ctx()


async def _make_archived_plan(db, name="legacy", price=Decimal("500.00")) -> Plan:
    plan = Plan(
        name=name, price=price, duration_days=30, plan_type="periodic",
        name_ru=name, name_en=name, is_active=True, is_archived=True,
    )
    db.add(plan)
    await db.commit()
    await db.refresh(plan)
    return plan


async def test_downgrade_moves_user_past_grace_to_cheapest_available_plan(db, make_user, monkeypatch):
    import app.tasks.archived_plan_downgrade as task_module

    monkeypatch.setattr(task_module, "AsyncSessionFactory", _session_factory_for(db))

    archived = await _make_archived_plan(db)
    cheap, _ = await _make_plan_and_period(db, price=Decimal("100.00"))
    cheap.name = "cheap"
    expensive, _ = await _make_plan_and_period(db, price=Decimal("900.00"))
    expensive.name = "expensive"
    await db.commit()

    now = datetime.now(timezone.utc)
    past_grace_user = await make_user(
        telegram_id=1, current_plan_name=archived.name, subscription_status="expired",
        subscription_expires_at=now - timedelta(days=31),
    )
    within_grace_user = await make_user(
        telegram_id=2, current_plan_name=archived.name, subscription_status="expired",
        subscription_expires_at=now - timedelta(days=29),
    )

    await run_archived_plan_downgrade_check()

    await db.refresh(past_grace_user)
    await db.refresh(within_grace_user)

    assert past_grace_user.current_plan_name == "cheap"
    assert within_grace_user.current_plan_name == archived.name


async def test_downgrade_respects_privilege_restricted_visibility(db, make_user, monkeypatch):
    import app.tasks.archived_plan_downgrade as task_module
    from app.models import Privilege

    monkeypatch.setattr(task_module, "AsyncSessionFactory", _session_factory_for(db))

    archived = await _make_archived_plan(db)
    vip = Privilege(name="VIP", is_default=False)
    db.add(vip)
    await db.commit()
    await db.refresh(vip)

    cheap_but_vip_only, _ = await _make_plan_and_period(db, price=Decimal("50.00"))
    cheap_but_vip_only.name = "vip-cheap"
    cheap_but_vip_only.privilege_ids = [vip.id]
    cheap_general, _ = await _make_plan_and_period(db, price=Decimal("200.00"))
    cheap_general.name = "general"
    await db.commit()

    now = datetime.now(timezone.utc)
    base_user = await make_user(
        telegram_id=1, current_plan_name=archived.name, subscription_status="expired",
        subscription_expires_at=now - timedelta(days=31),
    )

    await run_archived_plan_downgrade_check()
    await db.refresh(base_user)

    assert base_user.current_plan_name == "general"
