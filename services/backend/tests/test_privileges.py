from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi import HTTPException

from app.api.v1.me import get_me_privilege
from app.models import Plan, Privilege, PrivilegePlanDiscount
from app.services import user_service
from tests.test_payment_methods import _make_plan_and_period


def _session(user) -> dict:
    return {"user_id": user.id, "telegram_id": user.telegram_id, "permissions": []}


async def _make_privilege(db, name, auto_assign_min_topup=None, is_default=False) -> Privilege:
    privilege = Privilege(name=name, is_default=is_default, auto_assign_min_topup=auto_assign_min_topup)
    db.add(privilege)
    await db.commit()
    await db.refresh(privilege)
    return privilege


async def _noop_send_to_user(*args, **kwargs) -> None:
    return None


# ─── resolve_privilege_discount_percent ─────────────────────────────────────

async def test_resolve_privilege_discount_no_row_is_zero(db, make_user):
    plan, _ = await _make_plan_and_period(db)
    user = await make_user(telegram_id=1)
    assert await user_service.resolve_privilege_discount_percent(db, user, plan.id, None) == 0


async def test_resolve_privilege_discount_applies_when_no_period_restriction(db, make_user):
    plan, period = await _make_plan_and_period(db)
    privilege = await _make_privilege(db, "Gold")
    db.add(PrivilegePlanDiscount(privilege_id=privilege.id, plan_id=plan.id, discount_percent=15, period_ids=[]))
    await db.commit()
    user = await make_user(telegram_id=2, privilege_id=privilege.id)
    assert await user_service.resolve_privilege_discount_percent(db, user, plan.id, period.id) == 15
    assert await user_service.resolve_privilege_discount_percent(db, user, plan.id, None) == 15


async def test_resolve_privilege_discount_restricted_to_specific_periods(db, make_user):
    plan, period = await _make_plan_and_period(db)
    other_period_id = period.id + 999
    privilege = await _make_privilege(db, "Gold")
    db.add(
        PrivilegePlanDiscount(privilege_id=privilege.id, plan_id=plan.id, discount_percent=15, period_ids=[period.id])
    )
    await db.commit()
    user = await make_user(telegram_id=3, privilege_id=privilege.id)
    assert await user_service.resolve_privilege_discount_percent(db, user, plan.id, period.id) == 15
    assert await user_service.resolve_privilege_discount_percent(db, user, plan.id, other_period_id) == 0


# ─── compute_discounted_price ────────────────────────────────────────────────

async def test_discounted_price_takes_the_larger_of_promo_and_privilege(db, make_user):
    plan, period = await _make_plan_and_period(db, price=Decimal("1000.00"))
    privilege = await _make_privilege(db, "Gold")
    db.add(PrivilegePlanDiscount(privilege_id=privilege.id, plan_id=plan.id, discount_percent=10, period_ids=[]))
    await db.commit()

    now = datetime.now(timezone.utc)
    user = await make_user(
        telegram_id=4, privilege_id=privilege.id,
        active_discount_percent=25, active_discount_plan_id=None, active_discount_expires_at=now + timedelta(days=1),
        active_discount_promo_code="SAVE25",
    )
    price, promo_code = await user_service.compute_discounted_price(db, user, plan.id, period.price, period.id)
    assert price == Decimal("750")
    assert promo_code == "SAVE25"


async def test_discounted_price_privilege_wins_and_reports_no_promo_code(db, make_user):
    plan, period = await _make_plan_and_period(db, price=Decimal("1000.00"))
    privilege = await _make_privilege(db, "Gold")
    db.add(PrivilegePlanDiscount(privilege_id=privilege.id, plan_id=plan.id, discount_percent=30, period_ids=[]))
    await db.commit()

    now = datetime.now(timezone.utc)
    user = await make_user(
        telegram_id=5, privilege_id=privilege.id,
        active_discount_percent=10, active_discount_expires_at=now + timedelta(days=1),
        active_discount_promo_code="SMALL10",
    )
    price, promo_code = await user_service.compute_discounted_price(db, user, plan.id, period.price, period.id)
    assert price == Decimal("700")
    assert promo_code is None


# ─── resolve_and_apply_privilege_auto_assign ────────────────────────────────

async def test_auto_assign_upgrades_from_base_on_qualifying_topup(db, make_user, monkeypatch):
    gold = await _make_privilege(db, "Gold", auto_assign_min_topup=Decimal("1000.00"))

    sent = {}

    async def fake_send_to_user(telegram_id, text, **kwargs):
        sent["telegram_id"] = telegram_id
        sent["text"] = text

    monkeypatch.setattr("app.services.telegram_notify.send_to_user", fake_send_to_user)

    user = await make_user(telegram_id=100)
    await user_service.resolve_and_apply_privilege_auto_assign(db, user, Decimal("1000.00"))
    await db.refresh(user)

    assert user.privilege_id == gold.id
    assert sent.get("telegram_id") == 100


async def test_auto_assign_never_downgrades_a_manual_no_threshold_privilege(db, make_user, monkeypatch):
    vip = await _make_privilege(db, "VIP", auto_assign_min_topup=None)
    await _make_privilege(db, "Silver", auto_assign_min_topup=Decimal("100.00"))

    monkeypatch.setattr("app.services.telegram_notify.send_to_user", _noop_send_to_user)

    user = await make_user(telegram_id=101, privilege_id=vip.id)
    await user_service.resolve_and_apply_privilege_auto_assign(db, user, Decimal("100.00"))
    await db.refresh(user)

    assert user.privilege_id == vip.id


async def test_auto_assign_picks_the_highest_qualifying_threshold(db, make_user, monkeypatch):
    await _make_privilege(db, "Silver", auto_assign_min_topup=Decimal("100.00"))
    gold = await _make_privilege(db, "Gold", auto_assign_min_topup=Decimal("1000.00"))

    monkeypatch.setattr("app.services.telegram_notify.send_to_user", _noop_send_to_user)

    user = await make_user(telegram_id=102)
    await user_service.resolve_and_apply_privilege_auto_assign(db, user, Decimal("5000.00"))
    await db.refresh(user)

    assert user.privilege_id == gold.id


async def test_auto_assign_does_not_downgrade_an_already_higher_auto_tier(db, make_user, monkeypatch):
    silver = await _make_privilege(db, "Silver", auto_assign_min_topup=Decimal("100.00"))
    await _make_privilege(db, "Gold", auto_assign_min_topup=Decimal("1000.00"))

    monkeypatch.setattr("app.services.telegram_notify.send_to_user", _noop_send_to_user)

    user = await make_user(telegram_id=103, privilege_id=silver.id)
    await user_service.resolve_and_apply_privilege_auto_assign(db, user, Decimal("50.00"))
    await db.refresh(user)

    assert user.privilege_id == silver.id


# ─── Plan privilege-visibility gating ───────────────────────────────────────

def test_plan_visible_to_everyone_when_privilege_ids_empty():
    plan = Plan(name="p", price=Decimal("1"), duration_days=1, plan_type="periodic", name_ru="p", name_en="p")
    assert user_service.plan_visible_to_user(plan, None) is True


def test_plan_restricted_to_specific_privilege():
    plan = Plan(
        name="p", price=Decimal("1"), duration_days=1, plan_type="periodic",
        name_ru="p", name_en="p", privilege_ids=[7],
    )
    from app.models import User

    matching_user = User(telegram_id=1, privilege_id=7)
    other_user = User(telegram_id=2, privilege_id=8)
    assert user_service.plan_visible_to_user(plan, matching_user) is True
    assert user_service.plan_visible_to_user(plan, other_user) is False
    assert user_service.plan_visible_to_user(plan, None) is False


# ─── Archived-plan purchasability ────────────────────────────────────────────

def _archived_plan() -> Plan:
    return Plan(
        name="legacy", price=Decimal("100"), duration_days=30, plan_type="periodic",
        name_ru="legacy", name_en="legacy", is_active=True, is_archived=True,
    )


def test_archived_plan_purchasable_while_still_active():
    from app.models import User

    plan = _archived_plan()
    now = datetime.now(timezone.utc)
    user = User(telegram_id=1, privilege_id=1, current_plan_name="legacy", subscription_status="active")
    assert user_service.plan_purchasable_by_user(plan, user, now) is True


def test_archived_plan_purchasable_within_grace_after_expiry():
    from app.models import User

    plan = _archived_plan()
    now = datetime.now(timezone.utc)
    user = User(
        telegram_id=1, privilege_id=1, current_plan_name="legacy", subscription_status="expired",
        subscription_expires_at=now - timedelta(days=29),
    )
    assert user_service.plan_purchasable_by_user(plan, user, now) is True


def test_archived_plan_purchasable_just_before_the_exact_grace_boundary():
    from app.models import User

    plan = _archived_plan()
    now = datetime.now(timezone.utc)
    user = User(
        telegram_id=1, privilege_id=1, current_plan_name="legacy", subscription_status="expired",
        subscription_expires_at=now - timedelta(days=30) + timedelta(seconds=1),
    )
    assert user_service.plan_purchasable_by_user(plan, user, now) is True


def test_archived_plan_not_purchasable_at_the_exact_grace_boundary():
    from app.models import User

    plan = _archived_plan()
    now = datetime.now(timezone.utc)
    user = User(
        telegram_id=1, privilege_id=1, current_plan_name="legacy", subscription_status="expired",
        subscription_expires_at=now - timedelta(days=30),
    )
    assert user_service.plan_purchasable_by_user(plan, user, now) is False


def test_archived_plan_is_not_a_public_plan():
    assert _archived_plan().is_public is False


def test_archived_plan_not_purchasable_past_grace():
    from app.models import User

    plan = _archived_plan()
    now = datetime.now(timezone.utc)
    user = User(
        telegram_id=1, privilege_id=1, current_plan_name="legacy", subscription_status="expired",
        subscription_expires_at=now - timedelta(days=31),
    )
    assert user_service.plan_purchasable_by_user(plan, user, now) is False


def test_archived_plan_not_purchasable_when_stale_active_past_grace():
    from app.models import User

    plan = _archived_plan()
    now = datetime.now(timezone.utc)
    user = User(
        telegram_id=1, privilege_id=1, current_plan_name="legacy", subscription_status="active",
        subscription_expires_at=now - timedelta(days=31),
    )
    assert user_service.plan_purchasable_by_user(plan, user, now) is False


def test_archived_plan_not_purchasable_by_a_different_users_current_plan():
    from app.models import User

    plan = _archived_plan()
    now = datetime.now(timezone.utc)
    user = User(telegram_id=1, privilege_id=1, current_plan_name="other-plan", subscription_status="active")
    assert user_service.plan_purchasable_by_user(plan, user, now) is False


def test_disabled_plan_never_purchasable_even_if_archived_flag_is_false():
    from app.models import User

    plan = Plan(
        name="dead", price=Decimal("1"), duration_days=1, plan_type="periodic",
        name_ru="dead", name_en="dead", is_active=False, is_archived=False,
    )
    now = datetime.now(timezone.utc)
    user = User(telegram_id=1, privilege_id=1, current_plan_name="dead", subscription_status="active")
    assert user_service.plan_purchasable_by_user(plan, user, now) is False


# ─── GET /me/privileges/{id} ─────────────────────────────────────────────────

async def test_get_me_privilege_returns_name(db, make_user):
    gold = await _make_privilege(db, "Gold")
    user = await make_user(telegram_id=200)

    result = await get_me_privilege(gold.id, session=_session(user), db=db)

    assert result.id == gold.id
    assert result.name == "Gold"


async def test_get_me_privilege_404_for_unknown_id(db, make_user):
    user = await make_user(telegram_id=201)

    try:
        await get_me_privilege(999999, session=_session(user), db=db)
        assert False, "expected HTTPException"
    except HTTPException as exc:
        assert exc.status_code == 404
