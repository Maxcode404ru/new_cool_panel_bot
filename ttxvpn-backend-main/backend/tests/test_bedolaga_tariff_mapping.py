from decimal import Decimal

from app.api.v1 import admin_migrations
from app.api.v1.admin_migrations import start_session
from app.models import MigrationItem, MigrationSession, PlanPeriod, User
from app.services.bedolaga_migration import runner
from tests.test_bedolaga_lifecycle_api import _make_ready_session
from tests.test_bedolaga_runner import (
    _item,
    _make_plan,
    _make_session,
    _patch_remnawave_create,
    _patch_remnawave_find_by_username,
    _subscription_snapshot,
)


async def test_null_tariff_bucket_does_not_block_start(db, monkeypatch):
    _patch_remnawave_create(monkeypatch)
    _patch_remnawave_find_by_username(monkeypatch, None)

    session = await _make_ready_session(db)
    item = MigrationItem(
        session_id=session.id, source_user_id=1, status="pending",
        snapshot={
            "telegram_id": 900200099, "google_id": None, "yandex_id": None, "discord_id": None,
            "balance_kopeks": 0, "referred_by_id": None, "email_verified_provider": None,
            "source_subscription": _subscription_snapshot(tariff_id=None),
        },
    )
    db.add(item)
    await db.commit()

    result = await start_session(session.id, db=db)
    assert result.status == "running"

    task = admin_migrations._running_tasks.get(session.id)
    if task is not None:
        await task


async def test_unused_tariff_bucket_does_not_block_start(db, monkeypatch):
    _patch_remnawave_create(monkeypatch)
    _patch_remnawave_find_by_username(monkeypatch, None)

    plan = await _make_plan(db)
    session = await _make_ready_session(db, config={"tariff_mapping": {"10": {"plan_id": plan.id}}})
    item = MigrationItem(
        session_id=session.id, source_user_id=1, status="pending",
        snapshot={
            "telegram_id": 900200001, "google_id": None, "yandex_id": None, "discord_id": None,
            "balance_kopeks": 0, "referred_by_id": None, "email_verified_provider": None,
            "source_subscription": _subscription_snapshot(tariff_id=10),
        },
    )
    db.add(item)
    await db.commit()

    result = await start_session(session.id, db=db)
    assert result.status == "running"

    task = admin_migrations._running_tasks.get(session.id)
    if task is not None:
        await task


async def test_explicit_period_id_is_used_and_preserved(db, monkeypatch):
    from itertools import count

    _numeric_ids = count(600)

    async def fake_create_user(**kwargs):
        return {
            "id": next(_numeric_ids), "username": kwargs["username"],
            "shortUuid": kwargs.get("short_uuid") or f"generated-{kwargs['username']}",
            "subscriptionUrl": f"https://sub.example.com/get/{kwargs['username']}",
            "status": "ACTIVE", "expireAt": "2027-01-01T00:00:00+00:00",
            "trafficLimitBytes": None, "userTraffic": {},
        }
    monkeypatch.setattr("app.services.remnawave.create_user", fake_create_user)
    _patch_remnawave_find_by_username(monkeypatch, None)

    plan = await _make_plan(db)
    period_a = PlanPeriod(plan_id=plan.id, duration_days=30, price=Decimal("299.00"))
    period_b = PlanPeriod(plan_id=plan.id, duration_days=90, price=Decimal("799.00"))
    db.add_all([period_a, period_b])
    await db.commit()
    await db.refresh(period_a)
    await db.refresh(period_b)

    session = await _make_session(db, config={"tariff_mapping": {
        "10": {"plan_id": plan.id, "period_id": period_a.id},
        "11": {"plan_id": plan.id, "period_id": period_b.id},
    }})
    item_a = _item(session.id, 1, {
        "telegram_id": 900200010, "google_id": None, "yandex_id": None, "discord_id": None,
        "balance_kopeks": 0, "referred_by_id": None, "email_verified_provider": None,
        "source_subscription": _subscription_snapshot(tariff_id=10, short_uuid_key="short-key-a"),
    })
    item_b = _item(session.id, 2, {
        "telegram_id": 900200011, "google_id": None, "yandex_id": None, "discord_id": None,
        "balance_kopeks": 0, "referred_by_id": None, "email_verified_provider": None,
        "source_subscription": _subscription_snapshot(tariff_id=11, short_uuid_key="short-key-b"),
    })
    db.add_all([item_a, item_b])
    await db.commit()
    await db.refresh(item_a)
    await db.refresh(item_b)

    await runner.execute_item(db, session, item_a)
    await runner.execute_item(db, session, item_b)
    assert item_a.status == "successful"
    assert item_b.status == "successful"

    target_a = await db.get(User, item_a.target_user_id)
    target_b = await db.get(User, item_b.target_user_id)
    assert target_a.current_plan_period_id == period_a.id
    assert target_b.current_plan_period_id == period_b.id
    assert target_a.current_plan_period_id != target_b.current_plan_period_id
