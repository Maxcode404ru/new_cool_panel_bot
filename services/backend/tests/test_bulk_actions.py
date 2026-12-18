from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.models import BulkActionJob, Campaign, Plan, PlanPeriod, Privilege, User
from app.services import bulk_actions
from app.services.user_filter import build_user_filter
from tests.test_payment_methods import _make_plan_and_period, _rw_response


def _session_factory_for(db):
    class _Ctx:
        async def __aenter__(self):
            return db

        async def __aexit__(self, *exc):
            return False

    return lambda: _Ctx()


async def _make_trial_plan(db) -> Plan:
    plan = Plan(
        name="trial", price=Decimal("0"), duration_days=3, plan_type="trial",
        name_ru="Trial", name_en="Trial", trial_days=3,
    )
    db.add(plan)
    await db.commit()
    await db.refresh(plan)
    return plan


# ─── build_user_filter status buckets ───────────────────────────────────────

async def test_filter_active_excludes_trial_plans(db, make_user):
    plan, _ = await _make_plan_and_period(db)
    trial = await _make_trial_plan(db)
    active_user = await make_user(telegram_id=1, subscription_status="active", current_plan_name=plan.name)
    trial_user = await make_user(telegram_id=2, subscription_status="active", current_plan_name=trial.name)

    result = await db.execute(build_user_filter(statuses=["active"]))
    ids = {u.id for u in result.scalars().all()}
    assert active_user.id in ids
    assert trial_user.id not in ids


async def test_filter_trial_only_matches_trial_plan_users(db, make_user):
    plan, _ = await _make_plan_and_period(db)
    trial = await _make_trial_plan(db)
    await make_user(telegram_id=1, subscription_status="active", current_plan_name=plan.name)
    trial_user = await make_user(telegram_id=2, subscription_status="active", current_plan_name=trial.name)

    result = await db.execute(build_user_filter(statuses=["trial"]))
    ids = {u.id for u in result.scalars().all()}
    assert ids == {trial_user.id}


async def test_filter_no_subscription_matches_users_without_a_plan(db, make_user):
    plan, _ = await _make_plan_and_period(db)
    with_plan = await make_user(telegram_id=1, subscription_status="active", current_plan_name=plan.name)
    without_plan = await make_user(telegram_id=2)

    result = await db.execute(build_user_filter(statuses=["no_subscription"]))
    ids = {u.id for u in result.scalars().all()}
    assert without_plan.id in ids
    assert with_plan.id not in ids


async def test_filter_by_privilege_and_campaign(db, make_user):
    privilege = Privilege(name="Gold", is_default=False)
    db.add(privilege)
    campaign = Campaign(name="Spring sale", label="spring-sale", bonuses=[{"type": "none"}])
    db.add(campaign)
    await db.commit()
    await db.refresh(privilege)
    await db.refresh(campaign)

    matching = await make_user(telegram_id=1, privilege_id=privilege.id, campaign_id=campaign.id)
    other = await make_user(telegram_id=2)

    result = await db.execute(build_user_filter(privilege_ids=[privilege.id]))
    assert {u.id for u in result.scalars().all()} == {matching.id}

    result = await db.execute(build_user_filter(campaign_ids=[campaign.id]))
    assert {u.id for u in result.scalars().all()} == {matching.id}

    result = await db.execute(build_user_filter())
    assert {u.id for u in result.scalars().all()} == {matching.id, other.id}


# ─── run_bulk_action ─────────────────────────────────────────────────────────

async def test_bulk_add_days_applies_to_every_matched_user(db, make_user, monkeypatch):
    plan, _ = await _make_plan_and_period(db, price=Decimal("300.00"))

    async def fake_update_user(**kwargs):
        return _rw_response(
            id=kwargs["remnawave_id"], shortUuid=f"uuid-{kwargs['remnawave_id']}",
            expireAt=kwargs["expire_at"].isoformat(),
        )

    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)
    monkeypatch.setattr(bulk_actions, "AsyncSessionFactory", _session_factory_for(db))

    now = datetime.now(timezone.utc)
    u1 = await make_user(
        telegram_id=1, current_plan_name=plan.name, subscription_status="active",
        subscription_expires_at=now + timedelta(days=5), remnawave_numeric_id=901,
    )
    u2 = await make_user(
        telegram_id=2, current_plan_name=plan.name, subscription_status="active",
        subscription_expires_at=now + timedelta(days=5), remnawave_numeric_id=902,
    )

    job = BulkActionJob(
        filter={"plan_ids": [plan.id]}, action={"type": "add_days", "params": {"days": 10}}, status="pending",
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)

    await bulk_actions.run_bulk_action(job.id)

    await db.refresh(u1)
    await db.refresh(u2)
    await db.refresh(job)

    assert job.status == "completed"
    assert job.matched_count == 2
    assert job.succeeded_count == 2
    assert job.failed_count == 0
    assert (u1.subscription_expires_at - now).days in (14, 15)
    assert (u2.subscription_expires_at - now).days in (14, 15)


async def test_bulk_action_partial_failure_is_recorded_not_fatal(db, make_user, monkeypatch):
    plan, _ = await _make_plan_and_period(db, price=Decimal("300.00"))

    async def fake_update_user(**kwargs):
        return _rw_response(
            id=kwargs["remnawave_id"], shortUuid=f"uuid-{kwargs['remnawave_id']}",
            expireAt=kwargs["expire_at"].isoformat(),
        )

    monkeypatch.setattr("app.services.remnawave.update_user", fake_update_user)
    monkeypatch.setattr(bulk_actions, "AsyncSessionFactory", _session_factory_for(db))

    now = datetime.now(timezone.utc)
    good_user = await make_user(
        telegram_id=1, current_plan_name=plan.name, subscription_status="active",
        subscription_expires_at=now + timedelta(days=5), remnawave_numeric_id=903,
    )
    bad_user = await make_user(
        telegram_id=2, current_plan_name=plan.name, subscription_status="active",
        subscription_expires_at=now + timedelta(days=5), remnawave_numeric_id=904,
    )
    good_user_id, bad_user_id = good_user.id, bad_user.id

    job = BulkActionJob(
        filter={"plan_ids": [plan.id]},
        action={"type": "change_plan", "params": {"plan_id": 999999}},
        status="pending",
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)

    await bulk_actions.run_bulk_action(job.id)
    await db.refresh(job)

    assert job.status == "completed_with_errors"
    assert job.matched_count == 2
    assert job.succeeded_count == 0
    assert job.failed_count == 2
    assert len(job.errors) == 2
    assert {e["user_id"] for e in job.errors} == {good_user_id, bad_user_id}


async def test_bulk_set_privilege(db, make_user, monkeypatch):
    monkeypatch.setattr(bulk_actions, "AsyncSessionFactory", _session_factory_for(db))
    gold = Privilege(name="Gold", is_default=False)
    db.add(gold)
    await db.commit()
    await db.refresh(gold)

    u1 = await make_user(telegram_id=1)
    u2 = await make_user(telegram_id=2)

    job = BulkActionJob(
        filter={}, action={"type": "set_privilege", "params": {"privilege_id": gold.id}}, status="pending",
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)

    await bulk_actions.run_bulk_action(job.id)
    await db.refresh(u1)
    await db.refresh(u2)
    await db.refresh(job)

    assert job.succeeded_count == 2
    assert u1.privilege_id == gold.id
    assert u2.privilege_id == gold.id


async def test_bulk_grant_discount(db, make_user, monkeypatch):
    monkeypatch.setattr(bulk_actions, "AsyncSessionFactory", _session_factory_for(db))
    u1 = await make_user(telegram_id=1)

    job = BulkActionJob(
        filter={}, action={"type": "grant_discount", "params": {"percent": 20}}, status="pending",
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)

    await bulk_actions.run_bulk_action(job.id)
    await db.refresh(u1)

    assert u1.active_discount_percent == 20
    assert u1.active_discount_promo_code is None


async def test_bulk_ban(db, make_user, monkeypatch):
    monkeypatch.setattr(bulk_actions, "AsyncSessionFactory", _session_factory_for(db))
    u1 = await make_user(telegram_id=1)

    job = BulkActionJob(
        filter={}, action={"type": "ban", "params": {"reason": "abuse"}}, status="pending",
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)

    await bulk_actions.run_bulk_action(job.id)
    await db.refresh(u1)

    assert u1.is_banned is True
    assert u1.ban_reason == "abuse"


async def test_bulk_action_candidate_query_selects_only_user_ids(db, make_user, monkeypatch):
    monkeypatch.setattr(bulk_actions, "AsyncSessionFactory", _session_factory_for(db))
    first = await make_user(telegram_id=81)
    second = await make_user(telegram_id=82)
    job = BulkActionJob(
        filter={},
        action={"type": "grant_discount", "params": {"percent": 25}},
        status="pending",
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)

    projections = []
    execute = db.execute

    async def capture_candidate_query(statement, *args, **kwargs):
        descriptions = getattr(statement, "column_descriptions", ())
        if (
            descriptions
            and descriptions[0].get("entity") is User
            and getattr(statement, "_for_update_arg", None) is None
        ):
            projections.append(tuple(statement.selected_columns))
        return await execute(statement, *args, **kwargs)

    monkeypatch.setattr(db, "execute", capture_candidate_query)
    applied_user_ids = []

    async def record_applied_user(db, user, action, *, actor_is_owner=False):
        applied_user_ids.append(user.id)
        user.active_discount_percent = action["params"]["percent"]
        await db.commit()

    monkeypatch.setattr(bulk_actions, "_apply_one", record_applied_user)
    await bulk_actions.run_bulk_action(job.id)

    await db.refresh(job)
    assert len(projections) == 1
    assert len(projections[0]) == 1
    assert projections[0][0].key == "id"
    assert set(applied_user_ids) == {first.id, second.id}
    assert job.matched_count == 2
    assert job.succeeded_count == 2
