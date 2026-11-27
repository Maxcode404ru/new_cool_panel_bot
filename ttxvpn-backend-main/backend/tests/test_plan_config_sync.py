from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select

from app.api.v1.admin_plans import AdminPlanUpdate, update_admin_plan
from app.models import Plan, PlanSyncJob
from app.services import remnawave, user_service
from app.tasks import plan_config_sync


async def _make_plan(db, **overrides) -> Plan:
    values = dict(
        name="standard", short_name="standard", price=Decimal("299.00"), duration_days=30,
        plan_type="periodic", name_ru="STANDARD", name_en="STANDARD",
        traffic_limit_bytes=3 * 1024**4, device_limit_default=5,
        device_limit_max=10, squad_ids=[], config_revision=2,
    )
    values.update(overrides)
    plan = Plan(**values)
    db.add(plan)
    await db.commit()
    await db.refresh(plan)
    return plan


async def _enqueue(db, plan: Plan) -> PlanSyncJob:
    job = PlanSyncJob(plan_id=plan.id, target_revision=plan.config_revision)
    db.add(job)
    await db.commit()
    await db.refresh(job)
    return job


async def test_plan_update_advances_revision_and_deduplicates_open_job(db):
    plan = await _make_plan(db, config_revision=1)

    response = await update_admin_plan(
        plan.id,
        AdminPlanUpdate(traffic_limit_bytes=4 * 1024**4),
        db,
    )
    await db.refresh(plan)
    jobs = (await db.execute(select(PlanSyncJob).where(PlanSyncJob.plan_id == plan.id))).scalars().all()

    assert response.traffic_limit_bytes == 4 * 1024**4
    assert plan.config_revision == 2
    assert len(jobs) == 1
    assert jobs[0].target_revision == 2

    await update_admin_plan(plan.id, AdminPlanUpdate(name_en="STANDARD v2"), db)
    await db.refresh(plan)
    jobs = (await db.execute(select(PlanSyncJob).where(PlanSyncJob.plan_id == plan.id))).scalars().all()

    assert plan.config_revision == 2
    assert len(jobs) == 1


async def test_plan_sync_pushes_new_traffic_and_device_config(db, make_user, monkeypatch):
    plan = await _make_plan(db)
    user = await make_user(
        telegram_id=910500001, current_plan_name=plan.name, plan_config_revision=0,
        remnawave_numeric_id=9501, subscription_status="active",
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=20),
        traffic_limit_bytes=1024**4,
    )
    await _enqueue(db, plan)
    calls = []

    async def fake_update_user(**kwargs):
        calls.append(kwargs)
        return {"id": kwargs["remnawave_id"], "trafficLimitBytes": kwargs["traffic_limit_bytes"]}

    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    await plan_config_sync._process_one_batch(db)
    await db.refresh(user)
    job = (await db.get(PlanSyncJob, 1))

    assert len(calls) == 1
    assert calls[0]["traffic_limit_bytes"] == 3 * 1024**4
    assert calls[0]["hwid_device_limit"] == 5
    assert user.traffic_limit_bytes == 3 * 1024**4
    assert user.plan_config_revision == plan.config_revision
    assert job.status == "completed"


async def test_plan_sync_applies_new_defaults_with_paid_addons_and_squads(db, make_user, monkeypatch):
    plan = await _make_plan(db, traffic_limit_bytes=3 * 1024**4, squad_ids=["old-squad"])
    user = await make_user(
        telegram_id=910500006, current_plan_name=plan.name, plan_config_revision=plan.config_revision,
        remnawave_numeric_id=9507, subscription_status="active",
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=20),
        device_addon_count=1,
        device_addon_expires_at=datetime.now(timezone.utc) + timedelta(days=20),
    )
    await update_admin_plan(
        plan.id,
        AdminPlanUpdate(
            traffic_limit_bytes=7 * 1024**4,
            device_limit_default=10,
            device_limit_max=20,
            squad_ids=["new-squad"],
        ),
        db,
    )
    calls = []

    async def fake_update_user(**kwargs):
        calls.append(kwargs)
        return {"id": kwargs["remnawave_id"], "trafficLimitBytes": kwargs["traffic_limit_bytes"]}

    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    await plan_config_sync._process_one_batch(db)
    await db.refresh(user)

    assert calls[0]["traffic_limit_bytes"] == 7 * 1024**4
    assert calls[0]["hwid_device_limit"] == 11
    assert calls[0]["active_internal_squads"] == ["new-squad"]
    assert user.traffic_limit_bytes == 7 * 1024**4
    assert user.plan_config_revision == plan.config_revision


async def test_plan_sync_uses_resumable_keyset_pages(db, make_user, monkeypatch):
    plan = await _make_plan(db)
    users = [
        await make_user(
            telegram_id=910500010 + offset, current_plan_name=plan.name, plan_config_revision=0,
            remnawave_numeric_id=9510 + offset, subscription_status="active",
            subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=20),
        )
        for offset in range(3)
    ]
    await _enqueue(db, plan)
    calls = []

    async def fake_update_user(**kwargs):
        calls.append(kwargs["remnawave_id"])
        return {"id": kwargs["remnawave_id"], "trafficLimitBytes": kwargs["traffic_limit_bytes"]}

    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)
    monkeypatch.setattr(plan_config_sync.settings, "plan_sync_batch_size", 2)

    await plan_config_sync._process_one_batch(db)
    job = await db.get(PlanSyncJob, 1)
    assert job.status == "pending"
    assert job.cursor_user_id == users[1].id
    assert calls == [users[0].remnawave_numeric_id, users[1].remnawave_numeric_id]

    await plan_config_sync._process_one_batch(db)
    job = await db.get(PlanSyncJob, 1)
    assert job.status == "completed"
    assert calls == [u.remnawave_numeric_id for u in users]


async def test_plan_sync_repairs_old_planless_migration_entitlements(db, make_user, monkeypatch):
    plan = await _make_plan(db)
    user = await make_user(
        telegram_id=910500002, current_plan_name=plan.name, plan_config_revision=0,
        remnawave_numeric_id=9502, subscription_status="active",
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=20),
        traffic_limit_bytes=30 * 1024**3,
        traffic_limit_override_bytes=30 * 1024**3,
        traffic_limit_override_permanent=True,
        traffic_limit_override_source="migration",
        device_limit_override=30,
        device_limit_override_permanent=True,
        device_limit_override_source="migration",
        planless_migration_pending=True,
    )
    await _enqueue(db, plan)
    calls = []

    async def fake_update_user(**kwargs):
        calls.append(kwargs)
        return {"id": kwargs["remnawave_id"], "trafficLimitBytes": kwargs["traffic_limit_bytes"]}

    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    await plan_config_sync._process_one_batch(db)
    await db.refresh(user)

    assert calls[0]["traffic_limit_bytes"] == plan.traffic_limit_bytes
    assert calls[0]["hwid_device_limit"] == plan.device_limit_default
    assert user.traffic_limit_override_bytes is None
    assert user.device_limit_override is None
    assert user.planless_migration_pending is False
    assert user.plan_config_revision == plan.config_revision


async def test_plan_sync_retries_failed_remote_call(db, make_user, monkeypatch):
    plan = await _make_plan(db)
    await make_user(
        telegram_id=910500003, current_plan_name=plan.name, plan_config_revision=0,
        remnawave_numeric_id=9503, subscription_status="active",
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=20),
    )
    await _enqueue(db, plan)
    attempts = {"count": 0}

    async def flaky_update_user(**kwargs):
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise remnawave.RemnawaveUnavailable("temporary")
        return {"id": kwargs["remnawave_id"], "trafficLimitBytes": kwargs["traffic_limit_bytes"]}

    monkeypatch.setattr("app.services.remnawave.update_user", flaky_update_user)
    monkeypatch.setattr(plan_config_sync.settings, "plan_sync_retry_delay_seconds", 0)

    await plan_config_sync._process_one_batch(db)
    await plan_config_sync._process_one_batch(db)
    job = await db.get(PlanSyncJob, 1)

    assert attempts["count"] == 2
    assert job.status == "completed"
    assert job.retry_count == 1
    assert job.failed_count == 1
    assert job.succeeded_count == 1


async def test_admin_device_override_is_cleared_on_plan_switch_but_paid_addon_remains(
    db, make_user, monkeypatch,
):
    old_plan = await _make_plan(db, name="old", name_ru="OLD", device_limit_default=3)
    new_plan = await _make_plan(db, name="new", name_ru="NEW", device_limit_default=5)
    user = await make_user(
        telegram_id=910500004, current_plan_name=old_plan.name, plan_config_revision=0,
        remnawave_numeric_id=9504, subscription_status="active",
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=20),
        device_limit_override=30, device_limit_override_permanent=True,
        device_limit_override_source="admin", device_addon_count=2,
        device_addon_expires_at=datetime.now(timezone.utc) + timedelta(days=20),
    )
    captured = {}

    async def fake_update_user(**kwargs):
        captured.update(kwargs)
        return {"id": kwargs["remnawave_id"], "trafficLimitBytes": kwargs.get("traffic_limit_bytes")}

    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)

    await user_service.change_user_plan(db, user, new_plan)
    await db.refresh(user)

    assert captured["hwid_device_limit"] == 5 + 2
    assert user.device_limit_override is None
    assert user.device_limit_override_source is None
    assert user.device_addon_count == 2


async def test_remnawave_update_can_explicitly_clear_traffic_limit(monkeypatch):
    captured = {}

    class _Response:
        status_code = 200

        @staticmethod
        def json():
            return {"response": {"id": 9506}}

    class _Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def patch(self, path, json):
            captured.update(json)
            return _Response()

    monkeypatch.setattr(remnawave, "_client", lambda: _Client())

    await remnawave.update_user(9506, clear_traffic_limit=True)

    assert captured["id"] == 9506
    assert captured["trafficLimitBytes"] == 0


async def test_renewal_price_and_limit_use_plan_plus_paid_addon_not_admin_devices(
    db, make_user, monkeypatch,
):
    plan = await _make_plan(
        db, device_limit_default=5, device_limit_max=10,
        device_addon_price_per_30_days=Decimal("10.00"),
    )
    from app.models import PlanPeriod

    period = PlanPeriod(plan_id=plan.id, duration_days=30, price=plan.price)
    db.add(period)
    await db.commit()
    await db.refresh(period)
    user = await make_user(
        telegram_id=910500005, current_plan_name=plan.name, plan_config_revision=plan.config_revision,
        subscription_status="active",
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=20),
        remnawave_numeric_id=9505,
        device_limit_override=30, device_limit_override_permanent=True,
        device_limit_override_source="admin", device_addon_count=2,
        device_addon_expires_at=datetime.now(timezone.utc) + timedelta(days=20),
    )

    quote = await user_service.quote_subscription_purchase(db, user, plan, period, 0)

    assert quote.mode == "renewal"
    assert quote.resulting_device_addon_count == 2

    captured = {}

    async def fake_update_user(**kwargs):
        captured.update(kwargs)
        return {"id": kwargs["remnawave_id"], "trafficLimitBytes": kwargs.get("traffic_limit_bytes")}

    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)
    await user_service.provision_remnawave(
        db, user, expire_at=user.subscription_expires_at,
        traffic_limit_bytes=plan.traffic_limit_bytes, plan=plan,
        clear_non_permanent_overrides=True,
    )
    await db.refresh(user)

    assert captured["hwid_device_limit"] == 5 + 2
    assert user.device_limit_override is None
    assert user.device_addon_count == 2


def _capture_remnawave_updates(monkeypatch) -> list[dict]:
    calls: list[dict] = []

    async def fake_update_user(**kwargs):
        calls.append(kwargs)
        return {
            "id": kwargs["remnawave_id"],
            "trafficLimitBytes": kwargs.get("traffic_limit_bytes"),
            "hwidDeviceLimit": kwargs.get("hwid_device_limit"),
        }

    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)
    return calls


async def test_plan_edit_changes_traffic_for_every_user_of_the_plan(db, make_user, monkeypatch):
    plan = await _make_plan(db, traffic_limit_bytes=1024**4, device_limit_default=3, config_revision=1)
    active_until = datetime.now(timezone.utc) + timedelta(days=20)
    users = [
        await make_user(
            telegram_id=910500020 + offset, current_plan_name=plan.name,
            plan_config_revision=plan.config_revision, remnawave_numeric_id=9520 + offset,
            subscription_status="active", subscription_expires_at=active_until,
            traffic_limit_bytes=1024**4, device_addon_count=offset,
            device_addon_expires_at=active_until if offset else None,
        )
        for offset in range(2)
    ]
    calls = _capture_remnawave_updates(monkeypatch)

    await update_admin_plan(plan.id, AdminPlanUpdate(traffic_limit_bytes=100 * 1024**3), db)
    await plan_config_sync._process_one_batch(db)

    assert [call["traffic_limit_bytes"] for call in calls] == [100 * 1024**3, 100 * 1024**3]
    assert [call["hwid_device_limit"] for call in calls] == [3, 4]
    for user in users:
        await db.refresh(user)
        assert user.traffic_limit_bytes == 100 * 1024**3


async def test_plan_edit_keeps_paid_devices_on_top_of_new_default_beyond_plan_max(
    db, make_user, monkeypatch,
):
    plan = await _make_plan(db, device_limit_default=3, device_limit_max=5, config_revision=1)
    active_until = datetime.now(timezone.utc) + timedelta(days=20)
    user = await make_user(
        telegram_id=910500030, current_plan_name=plan.name, plan_config_revision=plan.config_revision,
        remnawave_numeric_id=9530, subscription_status="active", subscription_expires_at=active_until,
        device_addon_count=1, device_addon_expires_at=active_until,
    )
    assert user_service.compute_remnawave_fields(plan, user)["hwid_device_limit"] == 4
    calls = _capture_remnawave_updates(monkeypatch)

    await update_admin_plan(plan.id, AdminPlanUpdate(device_limit_default=5), db)
    await plan_config_sync._process_one_batch(db)

    assert calls[0]["hwid_device_limit"] == 6
    await db.refresh(user)
    assert user.device_addon_count == 1
    assert user.plan_config_revision == plan.config_revision


async def test_plan_switch_purchase_applies_new_traffic_and_keeps_paid_devices(db, make_user, monkeypatch):
    from app.models import Payment, PlanPeriod

    old_plan = await _make_plan(
        db, name="basic", short_name="basic", name_ru="BASIC", traffic_limit_bytes=1024**4, device_limit_default=3,
    )
    new_plan = await _make_plan(
        db, name="premium", short_name="premium", name_ru="PREMIUM", traffic_limit_bytes=3 * 1024**4, device_limit_default=3,
    )
    period = PlanPeriod(plan_id=new_plan.id, duration_days=30, price=new_plan.price)
    db.add(period)
    await db.commit()
    await db.refresh(period)
    active_until = datetime.now(timezone.utc) + timedelta(days=20)
    user = await make_user(
        telegram_id=910500040, current_plan_name=old_plan.name, plan_config_revision=old_plan.config_revision,
        remnawave_numeric_id=9540, subscription_status="active", subscription_expires_at=active_until,
        traffic_limit_bytes=1024**4, device_addon_count=1, device_addon_expires_at=active_until,
    )
    calls = _capture_remnawave_updates(monkeypatch)

    async def skip_admin_notification(*args, **kwargs):
        return None

    monkeypatch.setattr("app.services.notify._send", skip_admin_notification)
    payment = Payment(
        user_id=user.id, plan_id=new_plan.id, plan_period_id=period.id, amount=period.price,
        currency="RUB", provider="balance", status="pending", payment_type="subscription",
        payment_method="balance",
    )
    db.add(payment)
    await db.commit()
    await db.refresh(payment)

    updated = await user_service.complete_subscription_payment(db, payment, confirmation_method="balance")

    assert calls[-1]["traffic_limit_bytes"] == 3 * 1024**4
    assert calls[-1]["hwid_device_limit"] == 3 + 1
    assert updated.current_plan_name == new_plan.name
    assert updated.traffic_limit_bytes == 3 * 1024**4


async def _plan_switching_update(db, monkeypatch, switches: dict[int, str | None]) -> list[dict]:
    from sqlalchemy import update

    from app.models import User

    calls: list[dict] = []

    async def fake_update_user(**kwargs):
        calls.append(kwargs)
        if len(calls) in switches:
            await db.execute(
                update(User)
                .where(User.remnawave_numeric_id == kwargs["remnawave_id"])
                .values(current_plan_name=switches[len(calls)])
            )
            await db.commit()
        return {"id": kwargs["remnawave_id"], "trafficLimitBytes": kwargs.get("traffic_limit_bytes")}

    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)
    return calls


async def test_plan_sync_repushes_current_plan_after_a_plan_change_during_its_patch(
    db, make_user, monkeypatch,
):
    old_plan = await _make_plan(db, name="old", name_ru="OLD", squad_ids=["old-squad"], device_limit_default=3)
    new_plan = await _make_plan(
        db, name="new", name_ru="NEW", squad_ids=["new-squad"], device_limit_default=5,
        traffic_limit_bytes=None,
    )
    user = await make_user(
        telegram_id=910500050, current_plan_name=old_plan.name, plan_config_revision=0,
        remnawave_numeric_id=9550, subscription_status="active",
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=20),
    )
    await _enqueue(db, old_plan)
    calls = await _plan_switching_update(db, monkeypatch, {1: new_plan.name})

    await plan_config_sync._process_one_batch(db)
    await db.refresh(user)

    assert [call["active_internal_squads"] for call in calls] == [["old-squad"], ["new-squad"]]
    assert calls[1]["hwid_device_limit"] == 5
    assert calls[1]["clear_traffic_limit"] is True
    assert "expire_at" not in calls[1]
    assert user.current_plan_name == new_plan.name
    assert user.plan_config_revision == 0


async def test_plan_sync_clears_squads_when_the_plan_was_removed_during_its_patch(
    db, make_user, monkeypatch,
):
    plan = await _make_plan(db, squad_ids=["paid-squad"])
    await make_user(
        telegram_id=910500051, current_plan_name=plan.name, plan_config_revision=0,
        remnawave_numeric_id=9551, subscription_status="active",
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=20),
    )
    await _enqueue(db, plan)
    calls = await _plan_switching_update(db, monkeypatch, {1: None})

    await plan_config_sync._process_one_batch(db)

    assert calls[1] == {"remnawave_id": 9551, "active_internal_squads": []}
    job = await db.get(PlanSyncJob, 1)
    assert job.status == "completed"


async def test_plan_sync_repush_follows_a_change_during_the_repush_and_is_bounded(
    db, make_user, monkeypatch,
):
    old_plan = await _make_plan(db, name="old", name_ru="OLD", squad_ids=["old-squad"])
    second = await _make_plan(db, name="second", name_ru="SECOND", squad_ids=["second-squad"])
    third = await _make_plan(db, name="third", name_ru="THIRD", squad_ids=["third-squad"])
    await make_user(
        telegram_id=910500052, current_plan_name=old_plan.name, plan_config_revision=0,
        remnawave_numeric_id=9552, subscription_status="active",
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=20),
    )
    await _enqueue(db, old_plan)
    calls = await _plan_switching_update(db, monkeypatch, {1: second.name, 2: third.name})

    await plan_config_sync._process_one_batch(db)

    assert [call["active_internal_squads"] for call in calls] == [
        ["old-squad"], ["second-squad"], ["third-squad"],
    ]

    calls.clear()
    await _enqueue(db, third)
    flapping = {index: name for index, name in enumerate(["old", "second", "third", "old"], start=1)}
    calls = await _plan_switching_update(db, monkeypatch, flapping)
    await plan_config_sync._process_one_batch(db)
    assert len(calls) == 1 + plan_config_sync._REPUSH_ATTEMPTS
