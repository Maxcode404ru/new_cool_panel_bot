from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.api.v1.admin_promo_offers import (
    AdminTelegramCommunityOfferUpdate,
    update_telegram_community_offer,
)
from app.models import (
    Payment,
    Plan,
    TelegramCommunityDiscountSettings,
    TelegramCommunityFreeSubscriptionClaim,
    TelegramCommunityMembership,
)
from app.services import autopay, community_discount
from app.services.user.subscriptions import complete_subscription_payment

CHAT_ID = "-100123456789"


async def _plan(db, name: str = "community-plan") -> Plan:
    plan = Plan(
        name=name,
        name_ru=name,
        name_en=name,
        price=Decimal("100.00"),
        duration_days=30,
        plan_type="periodic",
        traffic_limit_bytes=10_000,
        device_limit_default=3,
        squad_ids=[],
        is_active=True,
        is_archived=False,
    )
    db.add(plan)
    await db.flush()
    return plan


async def _offer(db, plan: Plan, **overrides) -> TelegramCommunityDiscountSettings:
    values = {
        "id": 1,
        "enabled": True,
        "chat_id": CHAT_ID,
        "chat_title_override": "Community",
        "resolved_chat_title": "Community",
        "join_url_override": "https://t.me/community",
        "resolved_join_url": "https://t.me/community",
        "discount_percent": 3,
        "plan_ids": [plan.id],
        "benefits": {
            "discount_enabled": True,
            "free_subscription": {"plan_id": plan.id, "duration_days": 3},
        },
    }
    values.update(overrides)
    row = TelegramCommunityDiscountSettings(**values)
    db.add(row)
    await db.commit()
    return row


async def test_membership_grants_community_plan_once_and_keeps_usage_and_devices(
    db, make_user, monkeypatch
):
    plan = await _plan(db)
    expires = datetime.now(timezone.utc) + timedelta(days=5)
    user = await make_user(
        telegram_id=998001,
        traffic_used_bytes=321,
        device_addon_count=2,
        device_addon_expires_at=expires,
    )
    await _offer(db, plan)
    provisions = []

    async def fake_provision(db, user, **kwargs):
        provisions.append((user.id, kwargs["expire_at"], kwargs["plan"].id))
        await db.commit()
        return user

    monkeypatch.setattr("app.services.user.provisioning.provision_remnawave", fake_provision)

    result = await community_discount.apply_membership_update(user.telegram_id, CHAT_ID, True, 100)
    claim = await db.get(TelegramCommunityFreeSubscriptionClaim, user.id)
    await db.refresh(user)
    status = await community_discount.current_status(db, user)

    assert result.verified and result.is_member is True
    assert claim is not None
    assert claim.plan_id == plan.id
    assert claim.duration_days == 3
    assert user.current_plan_name == plan.name
    assert user.subscription_status == "active"
    assert user.subscription_expires_at == claim.expires_at
    assert user.traffic_used_bytes == 321
    assert user.device_addon_count == 2
    assert user.device_addon_expires_at == expires
    assert status["free_subscription_claim_status"] == "claimed"
    assert provisions == [(user.id, claim.expires_at, plan.id)]

    await community_discount.apply_membership_update(user.telegram_id, CHAT_ID, True, 101)
    await community_discount.apply_membership_update(user.telegram_id, CHAT_ID, False, 102)
    await community_discount.apply_membership_update(user.telegram_id, CHAT_ID, True, 103)
    assert len(provisions) == 1
    assert await db.scalar(
        select(TelegramCommunityFreeSubscriptionClaim.user_id).where(
            TelegramCommunityFreeSubscriptionClaim.user_id == user.id
        )
    ) == user.id


async def test_active_member_keeps_discount_but_is_not_eligible_for_free_plan(db, make_user):
    plan = await _plan(db)
    await _offer(db, plan)
    user = await make_user(
        telegram_id=998002,
        subscription_status="active",
        current_plan_name="another-plan",
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=15),
    )

    await community_discount.apply_membership_update(user.telegram_id, CHAT_ID, True, 200)
    status = await community_discount.current_status(db, user)
    discount = await community_discount.discount_percent(db, user.id, user.telegram_id, plan.id)

    assert status["benefits"]["free_subscription"] == {"plan_id": plan.id, "duration_days": 3}
    assert status["free_subscription_claim_status"] == "not_eligible"
    assert discount == 3
    assert await db.get(TelegramCommunityFreeSubscriptionClaim, user.id) is None


async def test_unlinked_user_cannot_use_stale_community_membership_for_pricing_or_autopay(
    db, make_user, monkeypatch
):
    plan = await _plan(db, "unlinked-community-plan")
    await _offer(db, plan)
    user = await make_user(telegram_id=None)
    db.add(TelegramCommunityMembership(
        user_id=user.id,
        chat_id=CHAT_ID,
        is_member=True,
        verified_at=datetime.now(timezone.utc),
    ))
    await db.commit()

    async def fail_if_checked(telegram_id):
        raise AssertionError("An unlinked account must not trigger a Telegram membership check")

    async def fail_if_stored(user_id):
        raise AssertionError("An unlinked account must not consume stored membership state")

    monkeypatch.setattr(community_discount, "refresh_membership", fail_if_checked)
    monkeypatch.setattr(community_discount, "stored_membership", fail_if_stored)

    assert await community_discount.refresh_for_pricing(db, user) is False
    assert await community_discount.discount_percent(
        db, user.id, None, plan.id, membership_override=True
    ) == 0
    status = await community_discount.current_status(db, user)
    assert status["is_member"] is None
    assert status["free_subscription_claim_status"] is None
    assert await db.get(TelegramCommunityFreeSubscriptionClaim, user.id) is None

    now = datetime.now(timezone.utc)
    attempt = SimpleNamespace(id=1, cycle_expires_at=now + timedelta(days=1))
    assert await autopay._membership_for_charge(db, attempt, user, now) is None


async def test_refresh_membership_without_telegram_id_skips_database_and_api(monkeypatch):
    def fail_if_called():
        raise AssertionError("Database must not be opened without a Telegram ID")

    async def fail_if_checked(chat_id, telegram_id):
        raise AssertionError("Telegram membership API must not be called without a Telegram ID")

    monkeypatch.setattr(community_discount, "AsyncSessionFactory", fail_if_called)
    monkeypatch.setattr(community_discount, "_get_member_status", fail_if_checked)

    result = await community_discount.refresh_membership(None)

    assert result.configured is False
    assert result.verified is False
    assert result.is_member is None


async def test_existing_confirmed_member_becomes_available_after_free_benefit_is_added(
    db, make_user, monkeypatch
):
    plan = await _plan(db, "added-free-plan")
    user = await make_user(telegram_id=998004)
    row = await _offer(
        db,
        plan,
        benefits={"discount_enabled": True, "free_subscription": None},
    )
    await community_discount.apply_membership_update(user.telegram_id, CHAT_ID, True, 300)
    row.benefits = {
        "discount_enabled": True,
        "free_subscription": {"plan_id": plan.id, "duration_days": 4},
    }
    await db.commit()
    status = await community_discount.current_status(db, user)
    assert status["free_subscription_claim_status"] == "available"

    async def fake_provision(db, user, **kwargs):
        await db.commit()
        return user

    monkeypatch.setattr("app.services.user.provisioning.provision_remnawave", fake_provision)
    await community_discount.apply_membership_update(user.telegram_id, CHAT_ID, True, 301)
    claim = await db.get(TelegramCommunityFreeSubscriptionClaim, user.id)
    assert claim.duration_days == 4
    assert claim.plan_id == plan.id


async def test_free_only_offer_is_ready_and_legacy_patch_preserves_benefits(db, monkeypatch):
    plan = await _plan(db)
    plan_id = plan.id
    await db.commit()

    async def fake_inspect(chat_id):
        return community_discount.TelegramChatInfo(
            chat_id=CHAT_ID,
            title="Community",
            join_url="https://t.me/community",
        )

    monkeypatch.setattr(community_discount, "inspect_chat_as_admin", fake_inspect)
    created = await update_telegram_community_offer(
        AdminTelegramCommunityOfferUpdate(
            enabled=True,
            chat_id=CHAT_ID,
            community_name="Community",
            join_url="https://t.me/community",
            discount_percent=3,
            plan_ids=[],
            benefits={
                "discount_enabled": False,
                "free_subscription": {"plan_id": plan_id, "duration_days": 3},
            },
        ),
        db=db,
    )
    assert created.ready is True
    assert created.discount_percent == 3
    assert created.benefits.discount_enabled is False
    assert created.benefits.free_subscription.plan_id == plan_id

    updated = await update_telegram_community_offer(
        AdminTelegramCommunityOfferUpdate(discount_percent=3),
        db=db,
    )
    assert updated.benefits == created.benefits
    assert updated.discount_percent == 3
    stored = await db.get(TelegramCommunityDiscountSettings, 1)
    assert stored.plan_ids == []


async def test_free_plan_must_be_active(db):
    plan = await _plan(db)
    plan.is_active = False
    await db.commit()

    with pytest.raises(HTTPException) as exc_info:
        await update_telegram_community_offer(
            AdminTelegramCommunityOfferUpdate(
                enabled=False,
                benefits={
                    "discount_enabled": False,
                    "free_subscription": {"plan_id": plan.id, "duration_days": 3},
                },
            ),
            db=db,
        )
    assert exc_info.value.status_code == 422
    assert exc_info.value.detail == "community_free_plan_not_found_or_inactive"


@pytest.mark.parametrize("remaining_days", [2, -2])
async def test_paid_renewal_carries_only_unexpired_free_term_and_keeps_usage_and_devices(
    db, make_user, monkeypatch, remaining_days
):
    plan = await _plan(db, "renewal-plan")
    now = datetime.now(timezone.utc)
    free_expiry = now + timedelta(days=remaining_days)
    user = await make_user(
        telegram_id=998003 + remaining_days,
        subscription_status="active",
        subscription_expires_at=free_expiry,
        current_plan_name=plan.name,
        traffic_used_bytes=876,
        device_addon_count=2,
        device_addon_expires_at=free_expiry,
    )
    payment = Payment(
        user_id=user.id,
        plan_id=plan.id,
        amount=Decimal("100.00"),
        currency="RUB",
        provider="platega",
        status="pending",
        payment_type="subscription",
        payment_method="sbp",
    )
    db.add(payment)
    await db.commit()

    async def fake_provision(db, user, *, expire_at, **kwargs):
        user.subscription_status = "active"
        user.subscription_expires_at = expire_at
        user.current_plan_name = plan.name
        await db.commit()
        return user

    async def no_notification(**kwargs):
        return None

    monkeypatch.setattr("app.services.user.subscriptions.provision_remnawave", fake_provision)
    monkeypatch.setattr("app.services.notify.notify_subscription_renewal", no_notification)
    monkeypatch.setattr("app.services.notify.notify_subscription_purchase", no_notification)

    result = await complete_subscription_payment(db, payment, "test")

    expected_base = free_expiry if remaining_days > 0 else now
    assert result.subscription_expires_at >= expected_base + timedelta(days=30)
    assert result.subscription_expires_at <= expected_base + timedelta(days=30, seconds=2)
    assert result.traffic_used_bytes == 876
    assert result.device_addon_count == (2 if remaining_days > 0 else 0)
    if remaining_days > 0:
        assert result.device_addon_expires_at == result.subscription_expires_at
