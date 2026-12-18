from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models import (
    GiftCode,
    GiftRefundHold,
    Payment,
    Plan,
    PlanPeriod,
    PromoCode,
    PromoCodeUse,
    SubscriptionProvisioning,
    SubscriptionSegment,
    User,
)
from app.services import panel_delivery, payment_checker, remnawave, user_service
from app.services.user import subscription_freeze
from app.services.subscription_segments import (
    GIFT_HOLD_PAUSED,
    GIFT_HOLD_PERSONAL,
    TermSegment,
    _load_segment_terms,
    compute_held_gift_ids,
    gift_hold_status_for_user,
    grant_gift_time,
    grant_personal_time,
    settle_user_term,
    snapshot_segments_raw,
)
from app.services.subscription_state import (
    finish_buyer_hold_transition,
    prepare_buyer_hold_transition,
)
from app.services.user import moderation


async def _plan(db, **overrides):
    values = dict(
        name="PLUS", short_name="PLUS", price=Decimal("300.00"), duration_days=30,
        plan_type="periodic", name_ru="PLUS", name_en="PLUS", device_limit_default=3,
        device_limit_max=10, device_addon_price_per_30_days=Decimal("50.00"),
        squad_ids=["sq-a"],
    )
    values.update(overrides)
    plan = Plan(**values)
    db.add(plan)
    await db.flush()
    period = PlanPeriod(plan_id=plan.id, duration_days=plan.duration_days, price=plan.price)
    db.add(period)
    await db.commit()
    await db.refresh(plan)
    await db.refresh(period)
    return plan, period


async def _credit_and_refund_balance(db, buyer, amount=Decimal("300.00")):
    now = datetime.now(timezone.utc)
    before = await prepare_buyer_hold_transition(db, buyer.id, now)
    buyer.balance = Decimal(buyer.balance) - amount
    await db.flush()
    intents = await finish_buyer_hold_transition(db, buyer.id, before, now=now)
    await db.commit()
    return intents


async def test_balance_funded_gift_pauses_after_personal_then_resumes_after_debt_clears(db, make_user):
    plan, period = await _plan(db)
    buyer = await make_user(balance=Decimal("100.00"))
    recipient = await make_user(
        subscription_status="active", current_plan_name=plan.name,
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=10),
    )
    now = datetime.now(timezone.utc)
    await settle_user_term(db, recipient.id, now)
    purchase = Payment(user_id=buyer.id, amount=Decimal("300.00"), currency="RUB", provider="balance",
                       payment_type="gift", status="completed")
    db.add(purchase)
    await db.flush()
    gift = GiftCode(code="GIFT-HOLDTESTONE", payment_id=purchase.id, purchaser_user_id=buyer.id,
                    plan_id=plan.id, plan_period_id=period.id, purchased_duration_days=30,
                    status="activated", activated_by_user_id=recipient.id, activated_at=now)
    db.add(gift)
    await db.flush()
    await grant_gift_time(db, recipient, 30 * 86400, gift.id, now)
    await db.commit()
    assert await gift_hold_status_for_user(db, recipient, now) is None

    await _credit_and_refund_balance(db, buyer)
    await db.refresh(buyer)
    await db.refresh(recipient)
    assert buyer.balance == Decimal("-200.00")
    assert await gift_hold_status_for_user(db, recipient, now) == GIFT_HOLD_PERSONAL
    expected_personal = now + timedelta(days=10)
    assert recipient.subscription_expires_at is not None
    assert abs((recipient.subscription_expires_at - expected_personal).total_seconds()) < 5

    later = now + timedelta(days=12)
    _, terms, held = await settle_user_term(db, recipient.id, later)
    assert gift.id in held
    assert terms == (TermSegment(30 * 86400, frozenset({gift.id})),)
    await db.commit()
    await db.refresh(recipient)
    assert await gift_hold_status_for_user(db, recipient, later) == GIFT_HOLD_PAUSED
    assert recipient.subscription_status == "inactive"
    assert recipient.subscription_expires_at is not None

    before = await prepare_buyer_hold_transition(db, buyer.id, later)
    buyer.balance = Decimal("0.00")
    await db.flush()
    intents = await finish_buyer_hold_transition(db, buyer.id, before, now=later)
    await db.commit()
    await db.refresh(recipient)
    assert await gift_hold_status_for_user(db, recipient, later) is None
    assert recipient.subscription_status == "active"
    assert recipient.subscription_expires_at is not None
    assert abs((recipient.subscription_expires_at - (later + timedelta(days=30))).total_seconds()) < 5


async def test_refunded_provider_gift_keeps_recipient_personal_period_and_hold_evidence(db, make_user):
    plan, period = await _plan(db)
    buyer = await make_user(balance=Decimal("0.00"))
    recipient = await make_user(
        subscription_status="active", current_plan_name=plan.name,
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=7),
    )
    now = datetime.now(timezone.utc)
    await settle_user_term(db, recipient.id, now)
    purchase = Payment(user_id=buyer.id, amount=Decimal("300.00"), currency="RUB", provider="platega",
                       payment_type="gift", status="completed")
    db.add(purchase)
    await db.flush()
    gift = GiftCode(code="GIFT-PROVIDERHOLD", payment_id=purchase.id, purchaser_user_id=buyer.id,
                    plan_id=plan.id, plan_period_id=period.id, purchased_duration_days=30,
                    status="activated", activated_by_user_id=recipient.id, activated_at=now)
    db.add(gift)
    await db.flush()
    await grant_gift_time(db, recipient, 30 * 86400, gift.id, now)
    await db.commit()

    # Provider refund: payment refunded, held evidence row, buyer debited.
    before = await prepare_buyer_hold_transition(db, buyer.id, now)
    purchase.status = "refunded"
    purchase.provider_dispute_status = "CHARGEBACKED"
    db.add(GiftRefundHold(gift_id=gift.id, payment_id=purchase.id))
    buyer.balance -= Decimal("300.00")
    await db.flush()
    intents = await finish_buyer_hold_transition(db, buyer.id, before, now=now)
    gift.status = "revoked"
    await db.commit()
    await db.refresh(recipient)
    assert await gift_hold_status_for_user(db, recipient, now) == GIFT_HOLD_PERSONAL
    # Only gift evidence proves this provider-funded gift belongs to the buyer.
    assert await compute_held_gift_ids(db, {gift.id}) == frozenset({gift.id})


async def test_delayed_purchase_panel_response_is_followed_by_concurrent_ban(db, make_user, monkeypatch):
    plan, period = await _plan(db)
    user = await make_user(telegram_id=930000001, remnawave_numeric_id=555, balance=Decimal("1000.00"))
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    started = __import__("asyncio").Event()
    release = __import__("asyncio").Event()
    calls = []

    async def delayed_update(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            started.set()
            await release.wait()
        return {
            "id": kwargs["remnawave_id"], "status": kwargs.get("status", "ACTIVE"),
            "expireAt": kwargs.get("expire_at").isoformat() if kwargs.get("expire_at") else None,
            "activeInternalSquads": kwargs.get("active_internal_squads", []),
            "hwidDeviceLimit": kwargs.get("hwid_device_limit"),
            "trafficLimitBytes": kwargs.get("traffic_limit_bytes") or 0,
            "trafficLimitStrategy": kwargs.get("traffic_limit_strategy"),
            "tag": kwargs.get("tag"),
        }

    monkeypatch.setattr(remnawave, "update_user", delayed_update)
    monkeypatch.setattr("app.services.notify._send", lambda *a, **k: __import__("asyncio").sleep(0))
    payment = Payment(user_id=user.id, plan_id=plan.id, plan_period_id=period.id, amount=Decimal("300.00"),
                      currency="RUB", provider="balance", status="pending",
                      payment_type="subscription", payment_method="balance")
    db.add(payment)
    await db.commit()
    payment_id, user_id = payment.id, user.id
    purchase_task = __import__("asyncio").create_task(
        user_service.complete_subscription_payment(db, payment, "balance")
    )
    await __import__("asyncio").wait_for(started.wait(), 5)

    async def ban():
        async with factory() as ban_db:
            banned_user = await ban_db.get(User, user_id)
            await moderation.ban_user(ban_db, banned_user, reason="abuse")

    ban_task = __import__("asyncio").create_task(ban())
    async with factory() as observer:
        for _ in range(200):
            shown = await observer.scalar(select(User.is_banned).where(User.id == user_id))
            if shown:
                break
            await __import__("asyncio").sleep(0.01)
        assert shown is True
    release.set()
    await __import__("asyncio").wait_for(purchase_task, 10)
    await __import__("asyncio").wait_for(ban_task, 10)
    await db.refresh(user)
    assert user.is_banned is True
    assert calls[-1]["status"] == "DISABLED"
    assert calls[-1]["active_internal_squads"] == []
    assert calls[-1]["expire_at"] == user.subscription_expires_at


async def test_prepared_panel_intent_recovers_but_dispatching_is_fenced(db, make_user, monkeypatch):
    user = await make_user(telegram_id=930000002, remnawave_numeric_id=556)
    calls = []

    async def update(**kwargs):
        calls.append(kwargs)
        return {"id": kwargs["remnawave_id"], "status": kwargs.get("status", "ACTIVE"),
                "expireAt": kwargs.get("expire_at").isoformat() if kwargs.get("expire_at") else None,
                "activeInternalSquads": kwargs.get("active_internal_squads", []),
                "hwidDeviceLimit": kwargs.get("hwid_device_limit"),
                "trafficLimitBytes": kwargs.get("traffic_limit_bytes") or 0,
                "trafficLimitStrategy": kwargs.get("traffic_limit_strategy"), "tag": kwargs.get("tag")}

    monkeypatch.setattr(remnawave, "update_user", update)
    snapshot = panel_delivery.serialize_panel_update({"remnawave_id": 556, "status": "DISABLED",
                                                       "active_internal_squads": []})
    intent = await panel_delivery.stage_panel_delivery(db, user, snapshot)
    await db.commit()
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    counts = await panel_delivery.process_panel_deliveries(factory)
    await db.refresh(intent)
    assert counts["dispatched"] == 1 and intent.status == "completed" and len(calls) == 1

    blocked = SubscriptionProvisioning(
        user_id=user.id, status="dispatching", baseline={}, entitlement={},
        request_snapshot=snapshot, dispatch_started_at=datetime.now(timezone.utc),
    )
    db.add(blocked)
    await db.commit()
    blocked_id = blocked.id
    counts = await panel_delivery.process_panel_deliveries(factory)
    await db.refresh(blocked)
    assert counts["reconciled"] == 1 and blocked.status == "reconciliation_required"
    assert len(calls) == 1


async def test_legacy_heleket_paid_without_amount_snapshot_is_fenced(db, make_user, monkeypatch):
    user = await make_user(balance=Decimal("0"))
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="heleket",
                      external_id="legacy-order", provider_order_id=None, provider_amount=None,
                      payment_type="balance", status="pending")
    db.add(payment)
    await db.commit()
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    monkeypatch.setattr(payment_checker, "AsyncSessionFactory", factory)

    async def info(order_id):
        return {"order_id": order_id, "currency": "RUB", "status": "paid", "amount": "100.00"}

    monkeypatch.setattr(payment_checker.heleket_svc, "get_payment_info", info)
    assert await payment_checker.check_payment_by_id(payment.id, "manual_check") == "processing"
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.status == "reconciliation" and user.balance == Decimal("0")


async def test_panel_ambiguous_failure_keeps_local_state_and_fences_new_snapshot(db, make_user, monkeypatch):
    user = await make_user(telegram_id=930000010, remnawave_numeric_id=570,
                           balance=Decimal("100.00"))
    from app.services.subscription_state import build_restore_baseline
    baseline = await build_restore_baseline(db, user)
    user.balance = Decimal("40.00")
    await db.flush()
    snapshot = panel_delivery.serialize_panel_update(
        {"remnawave_id": 570, "status": "DISABLED", "active_internal_squads": []}
    )
    intent = await panel_delivery.stage_panel_delivery(db, user, snapshot, baseline=baseline)
    await db.commit()
    intent_id = intent.id
    factory = async_sessionmaker(db.bind, expire_on_commit=False)

    async def unavailable(**kwargs):
        raise remnawave.RemnawaveUnavailable("timeout")

    monkeypatch.setattr(remnawave, "update_user", unavailable)
    with pytest.raises(remnawave.RemnawaveUnavailable):
        await panel_delivery.dispatch_panel_delivery(intent_id, session_factory=factory)
    await db.refresh(intent)
    await db.refresh(user)
    assert intent.status == "reconciliation_required"
    assert user.balance == Decimal("40.00")

    newer_snapshot = panel_delivery.serialize_panel_update(
        {"remnawave_id": 570, "status": "ACTIVE", "active_internal_squads": []}
    )
    staged = await panel_delivery.stage_panel_delivery(db, user, newer_snapshot)
    await db.commit()
    await db.refresh(intent)
    assert staged.id == intent.id
    assert intent.status == "reconciliation_required"
    assert intent.request_snapshot == snapshot
    assert intent.baseline["_pending_request_snapshot"] == newer_snapshot


async def test_panel_definitive_rejection_restores_baseline_and_fails(db, make_user, monkeypatch):
    from app.services.subscription_state import build_restore_baseline
    user = await make_user(
        telegram_id=930000011, remnawave_numeric_id=571, balance=Decimal("100.00"),
        subscription_status="active",
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=10),
        current_plan_name="PLUS",
    )
    original_expiry = user.subscription_expires_at
    baseline = await build_restore_baseline(db, user)
    user.balance = Decimal("40.00")
    user.subscription_expires_at = original_expiry + timedelta(days=30)
    await db.flush()
    snapshot = panel_delivery.serialize_panel_update(
        {"remnawave_id": 571, "status": "ACTIVE", "active_internal_squads": []}
    )
    intent = await panel_delivery.stage_panel_delivery(db, user, snapshot, baseline=baseline)
    await db.commit()
    intent_id = intent.id
    factory = async_sessionmaker(db.bind, expire_on_commit=False)

    async def rejected(**kwargs):
        raise remnawave.RemnawaveError("confirmed validation failure")

    monkeypatch.setattr(remnawave, "update_user", rejected)
    with pytest.raises(remnawave.RemnawaveError):
        await panel_delivery.dispatch_panel_delivery(intent_id, session_factory=factory)
    await db.refresh(intent)
    await db.refresh(user)
    assert intent.status == "failed"
    assert user.balance == Decimal("100.00")
    assert user.subscription_expires_at == original_expiry


async def test_expired_plan_removal_preserves_remaining_segments_and_active_delivery(db, make_user):
    from app.tasks import expired_plan_removal
    plan, period = await _plan(db)
    now = datetime.now(timezone.utc)
    buyer = await make_user(balance=Decimal("-100.00"))
    paused = await make_user(
        telegram_id=930000012, remnawave_numeric_id=572,
        subscription_status="inactive", subscription_expires_at=now,
        current_plan_name=plan.name, current_plan_period_id=period.id,
    )
    purchase = Payment(user_id=buyer.id, amount=Decimal("300.00"), currency="RUB", provider="balance",
                       payment_type="gift", status="completed")
    db.add(purchase)
    await db.flush()
    gift = GiftCode(code="GIFT-EXPIREHOLD", payment_id=purchase.id, purchaser_user_id=buyer.id,
                    plan_id=plan.id, plan_period_id=period.id, purchased_duration_days=30,
                    status="activated", activated_by_user_id=paused.id, activated_at=now)
    db.add(gift)
    await db.flush()
    await grant_gift_time(db, paused, 30 * 86400, gift.id, now)
    delivered = await make_user(
        telegram_id=930000013, remnawave_numeric_id=573,
        subscription_status="expired", subscription_expires_at=now - timedelta(days=45),
        current_plan_name=plan.name,
    )
    db.add(SubscriptionProvisioning(
        user_id=delivered.id, status="prepared", baseline={}, entitlement={},
        request_snapshot={},
    ))
    await db.commit()
    assert await expired_plan_removal.remove_long_expired_plans(db, now=now) == 0
    await db.refresh(paused)
    await db.refresh(delivered)
    assert paused.current_plan_name == plan.name
    assert delivered.current_plan_name == plan.name
    rows = (await db.scalars(select(SubscriptionSegment).where(
        SubscriptionSegment.user_id == paused.id))).all()
    assert len(rows) == 1 and rows[0].remaining_seconds == 30 * 86400


async def test_delayed_new_profile_creation_repairs_concurrent_ban_without_duplicate(
    db, make_user, monkeypatch,
):
    from app.models import SubscriptionProvisioning
    from app.services import panel_delivery, remnawave
    from app.services.user.provisioning import prepare_remnawave_push
    plan, period = await _plan(db, squad_ids=["sq-a"])
    user = await make_user(
        telegram_id=930000020, remnawave_numeric_id=None,
        subscription_status="active",
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=30),
        current_plan_name=plan.name, current_plan_period_id=period.id,
        balance=Decimal("1000.00"),
    )
    push = await prepare_remnawave_push(
        db, user, user.subscription_expires_at,
        traffic_limit_bytes=plan.traffic_limit_bytes, plan=plan,
    )
    snapshot = panel_delivery.serialize_push(push, require_panel_success=True)
    from app.services.subscription_provisioning import snapshot_user_entitlement
    intent = await panel_delivery.stage_panel_delivery(
        db, user, snapshot, entitlement=snapshot_user_entitlement(user),
    )
    await db.commit()
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    user_id = user.id
    calls = []
    started = __import__("asyncio").Event()
    release = __import__("asyncio").Event()

    async def create_user(**kwargs):
        calls.append(("create", kwargs))
        started.set()
        await release.wait()
        now = datetime.now(timezone.utc) + timedelta(days=30)
        return {
            "id": 575, "username": kwargs["username"], "shortUuid": "new-uuid",
            "subscriptionUrl": "https://panel/sub/575", "status": "ACTIVE",
            "expireAt": now.isoformat(), "trafficLimitBytes": kwargs.get("traffic_limit_bytes") or 0,
            "activeInternalSquads": kwargs.get("active_internal_squads", []),
            "hwidDeviceLimit": kwargs.get("hwid_device_limit"), "trafficLimitStrategy": "NO_RESET",
            "tag": kwargs.get("tag"),
        }

    async def update_user(**kwargs):
        calls.append(("update", kwargs))
        return {
            "id": kwargs["remnawave_id"], "username": push.username, "shortUuid": "new-uuid",
            "subscriptionUrl": "https://panel/sub/575",
            "status": kwargs.get("status", "ACTIVE"),
            "expireAt": kwargs["expire_at"].isoformat(),
            "trafficLimitBytes": kwargs.get("traffic_limit_bytes") or 0,
            "activeInternalSquads": kwargs.get("active_internal_squads", []),
            "hwidDeviceLimit": kwargs.get("hwid_device_limit"),
            "trafficLimitStrategy": "NO_RESET", "tag": kwargs.get("tag"),
        }

    monkeypatch.setattr(remnawave, "create_user", create_user)
    monkeypatch.setattr(remnawave, "update_user", update_user)
    task = __import__("asyncio").create_task(
        panel_delivery.dispatch_panel_delivery(intent.id, session_factory=factory)
    )
    await __import__("asyncio").wait_for(started.wait(), 5)
    async with factory() as concurrent:
        banned = await concurrent.get(User, user_id)
        banned.is_banned = True
        await concurrent.commit()
    release.set()
    outcome = await __import__("asyncio").wait_for(task, 10)
    assert outcome.status == "completed"
    assert [kind for kind, _ in calls] == ["create", "update"]
    assert calls[1][1]["remnawave_id"] == 575
    assert calls[1][1]["status"] == "DISABLED"
    assert calls[1][1]["active_internal_squads"] == []
    await db.refresh(user)
    assert user.is_banned is True and user.remnawave_numeric_id == 575


async def test_partial_update_merged_with_pending_push_keeps_full_entitlement(
    db, make_user, monkeypatch,
):
    from app.services import panel_delivery, remnawave
    from app.services.subscription_provisioning import snapshot_user_entitlement
    from app.services.user.provisioning import prepare_remnawave_push
    plan, period = await _plan(db, squad_ids=["sq-a"])
    user = await make_user(
        telegram_id=930000021, remnawave_numeric_id=576,
        subscription_status="active",
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=30),
        current_plan_name=plan.name, current_plan_period_id=period.id,
        is_banned=False, balance=Decimal("1000.00"),
    )
    push = await prepare_remnawave_push(
        db, user, user.subscription_expires_at,
        traffic_limit_bytes=plan.traffic_limit_bytes, plan=plan,
    )
    await panel_delivery.stage_panel_delivery(
        db, user, panel_delivery.serialize_push(push),
        entitlement=snapshot_user_entitlement(user),
    )
    user.is_banned = True
    await db.flush()
    await panel_delivery.stage_panel_delivery(
        db, user,
        panel_delivery.serialize_panel_update({
            "remnawave_id": 576, "status": "DISABLED", "active_internal_squads": [],
        }),
        entitlement=snapshot_user_entitlement(user),
    )
    await db.commit()
    calls = []

    async def update_user(**kwargs):
        calls.append(kwargs)
        return {
            "id": 576, "username": push.username, "shortUuid": "merged-uuid",
            "subscriptionUrl": "https://panel/sub/576",
            "status": kwargs.get("status", "ACTIVE"),
            "expireAt": kwargs["expire_at"].isoformat(),
            "trafficLimitBytes": kwargs.get("traffic_limit_bytes") or 0,
            "activeInternalSquads": kwargs.get("active_internal_squads", []),
            "hwidDeviceLimit": kwargs.get("hwid_device_limit"),
            "trafficLimitStrategy": kwargs.get("traffic_limit_strategy"),
            "tag": kwargs.get("tag"),
        }

    monkeypatch.setattr(remnawave, "update_user", update_user)
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    from app.models import SubscriptionProvisioning
    intent = await db.scalar(select(SubscriptionProvisioning).where(
        SubscriptionProvisioning.user_id == user.id,
        SubscriptionProvisioning.status.in_(("prepared", "dispatching")),
    ))
    outcome = await panel_delivery.dispatch_panel_delivery(intent.id, session_factory=factory)
    assert outcome.status == "completed"
    assert len(calls) == 1
    assert calls[0]["remnawave_id"] == 576
    assert calls[0]["status"] == "DISABLED"
    assert calls[0]["active_internal_squads"] == []
    assert calls[0]["expire_at"] == user.subscription_expires_at
    assert calls[0]["traffic_limit_bytes"] == plan.traffic_limit_bytes


async def test_remove_plan_skips_local_cleanup_after_concurrent_subscription_change(
    db, make_user, monkeypatch,
):
    from app.services.user import subscriptions
    from app.services.subscription_provisioning import snapshot_user_entitlement
    plan, period = await _plan(db)
    original_expiry = datetime.now(timezone.utc) + timedelta(days=10)
    user = await make_user(
        telegram_id=930000022, remnawave_numeric_id=580,
        subscription_status="active", subscription_expires_at=original_expiry,
        current_plan_name=plan.name, current_plan_period_id=period.id,
        balance=Decimal("100.00"),
    )
    factory = async_sessionmaker(db.bind, expire_on_commit=False)

    async def concurrent_change(*args, **kwargs):
        async with factory() as other:
            current = await other.get(User, user.id)
            current.subscription_expires_at = original_expiry + timedelta(days=30)
            current.subscription_status = "active"
            await other.commit()

    monkeypatch.setattr(subscriptions, "dispatch_panel_intents_error_tolerant", concurrent_change)
    result = await subscriptions.remove_user_plan(db, user)
    await db.refresh(result)
    assert result.current_plan_name == plan.name
    assert result.subscription_expires_at == original_expiry + timedelta(days=30)
    assert result.subscription_status == "active"


async def test_gift_first_then_personal_grant_is_accessible_while_gift_is_held(db, make_user):
    from app.services.subscription_segments import _load_segment_terms
    plan, period = await _plan(db)
    buyer = await make_user(balance=Decimal("-100.00"))
    recipient = await make_user()
    now = datetime.now(timezone.utc)
    purchase = Payment(user_id=buyer.id, amount=Decimal("300.00"), currency="RUB", provider="balance",
                       payment_type="gift", status="completed")
    db.add(purchase)
    await db.flush()
    gift = GiftCode(code="GIFT-GIFTFIRST", payment_id=purchase.id, purchaser_user_id=buyer.id,
                    plan_id=plan.id, plan_period_id=period.id, purchased_duration_days=30,
                    status="activated", activated_by_user_id=recipient.id, activated_at=now)
    db.add(gift)
    await db.flush()
    await grant_gift_time(db, recipient, 30 * 86400, gift.id, now)
    await db.commit()
    await db.refresh(recipient)
    assert await gift_hold_status_for_user(db, recipient, now) == GIFT_HOLD_PAUSED

    accessible, hold = await grant_personal_time(db, recipient, 10 * 86400, now)
    await db.commit()
    await db.refresh(recipient)
    terms = await _load_segment_terms(db, recipient.id, for_update=False)
    assert terms == (
        TermSegment(10 * 86400),
        TermSegment(30 * 86400, frozenset({gift.id})),
    )
    assert accessible == 10 * 86400 and hold == GIFT_HOLD_PERSONAL
    assert recipient.subscription_status == "active"
    assert abs((recipient.subscription_expires_at - (now + timedelta(days=10))).total_seconds()) < 5


async def test_plan_switch_preserves_paused_gift_segments(db, make_user):
    from app.services.subscription_segments import _load_segment_terms, switch_or_grant_term
    plan, period = await _plan(db)
    buyer = await make_user(balance=Decimal("-100.00"))
    recipient = await make_user()
    now = datetime.now(timezone.utc)
    purchase = Payment(user_id=buyer.id, amount=Decimal("300.00"), currency="RUB", provider="balance",
                       payment_type="gift", status="completed")
    db.add(purchase)
    await db.flush()
    gift = GiftCode(code="GIFT-SWITCHKEEP", payment_id=purchase.id, purchaser_user_id=buyer.id,
                    plan_id=plan.id, plan_period_id=period.id, purchased_duration_days=30,
                    status="activated", activated_by_user_id=recipient.id, activated_at=now)
    db.add(gift)
    await db.flush()
    await grant_gift_time(db, recipient, 30 * 86400, gift.id, now)
    await grant_personal_time(db, recipient, 10 * 86400, now)
    await db.commit()
    await db.refresh(recipient)

    accessible, hold = await switch_or_grant_term(
        db, recipient, now,
        old_remaining_seconds=5 * 86400,
        new_seconds=30 * 86400,
    )
    await db.commit()
    terms = await _load_segment_terms(db, recipient.id, for_update=False)
    assert sum(term.seconds for term in terms if not term.gift_ids) == 35 * 86400
    assert [term for term in terms if term.gift_ids] == [
        TermSegment(30 * 86400, frozenset({gift.id}))
    ]
    assert accessible == 35 * 86400 and hold == GIFT_HOLD_PERSONAL


async def test_ambiguous_balance_purchase_returns_committed_user_without_retry_error(
    db, make_user, monkeypatch,
):
    from app.services.user import checkout
    plan, period = await _plan(db)
    user = await make_user(telegram_id=930000023, balance=Decimal("1000.00"))
    monkeypatch.setattr("app.services.user.checkout.require_remnawave_online", lambda: None)
    monkeypatch.setattr("app.services.notify._send", lambda *a, **k: __import__("asyncio").sleep(0))

    async def unavailable(**kwargs):
        raise remnawave.RemnawaveUnavailable("timeout")

    monkeypatch.setattr(remnawave, "create_user", unavailable)
    monkeypatch.setattr(remnawave, "update_user", unavailable)
    updated = await checkout.purchase_from_balance(
        db, user, plan, period, amount=plan.price, promo_code=None,
        device_addon_target=0, device_addon_quantity=0,
    )
    await db.refresh(updated)
    assert updated.balance == Decimal("700.00")
    payments = (await db.scalars(select(Payment).where(Payment.user_id == user.id))).all()
    assert len(payments) == 1 and payments[0].status == "completed"
    intent = await db.scalar(select(SubscriptionProvisioning).where(
        SubscriptionProvisioning.user_id == user.id,
        SubscriptionProvisioning.status == "reconciliation_required",
    ))
    assert intent is not None


async def test_admin_reconciliation_endpoints_fence_and_retry_pending_delivery(
    db, client, make_user, cabinet_auth, monkeypatch,
):
    from app.config import settings
    admin = await make_user(telegram_id=930000030)
    user = await make_user(telegram_id=930000031)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    original = panel_delivery.serialize_panel_update(
        {"remnawave_id": 580, "status": "DISABLED", "active_internal_squads": []}
    )
    pending = panel_delivery.serialize_panel_update(
        {"remnawave_id": 580, "status": "ACTIVE", "active_internal_squads": []}
    )
    intent = SubscriptionProvisioning(
        user_id=user.id, status="reconciliation_required", baseline={
            "_pending_request_snapshot": pending,
        },
        entitlement={"subscription_status": "active"},
        request_snapshot=original,
    )
    db.add(intent)
    await db.commit()
    headers = cabinet_auth(admin)
    listing = await client.get(
        "/api/admin/invoice-reconciliations/subscription-deliveries", headers=headers,
    )
    assert listing.status_code == 200 and listing.json()[0]["id"] == intent.id
    missing_confirm = await client.post(
        f"/api/admin/invoice-reconciliations/subscription-deliveries/{intent.id}/resolve",
        headers=headers, json={"action": "retry", "confirmed_remote_state": False},
    )
    assert missing_confirm.status_code == 422
    blocked_complete = await client.post(
        f"/api/admin/invoice-reconciliations/subscription-deliveries/{intent.id}/resolve",
        headers=headers, json={"action": "complete", "confirmed_remote_state": True},
    )
    assert blocked_complete.status_code == 409
    assert blocked_complete.json()["detail"] == "subscription_delivery_pending_state"
    resolved = await client.post(
        f"/api/admin/invoice-reconciliations/subscription-deliveries/{intent.id}/resolve",
        headers=headers, json={"action": "retry", "confirmed_remote_state": True},
    )
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["status"] == "prepared"
    await db.refresh(intent)
    assert intent.status == "prepared" and intent.request_snapshot == pending
    assert "_pending_request_snapshot" not in intent.baseline


async def test_admin_can_release_stranded_creating_payment_after_verification(
    db, client, make_user, cabinet_auth, monkeypatch,
):
    from app.config import settings
    admin = await make_user(telegram_id=930000032)
    user = await make_user(telegram_id=930000033)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    payment = Payment(user_id=user.id, amount=Decimal("100.00"), currency="RUB",
                      provider="anore", status="creating", payment_type="balance",
                      provider_order_id="ttx_stranded")
    db.add(payment)
    await db.commit()
    response = await client.post(
        f"/api/admin/invoice-reconciliations/{payment.id}/resolve",
        headers=cabinet_auth(admin),
        json={"action": "mark_failed", "confirmed_remote_state": True},
    )
    assert response.status_code == 200 and response.json()["status"] == "failed"
    await db.refresh(payment)
    assert payment.status == "failed" and payment.terminal_at is not None


async def test_ambiguous_unfreeze_keeps_local_unfrozen_state_without_blind_retry(
    db, make_user, monkeypatch,
):
    from app.services.user import subscription_freeze
    plan, period = await _plan(db)
    now = datetime.now(timezone.utc)
    user = await make_user(
        telegram_id=930000034, balance=Decimal("10.00"), remnawave_numeric_id=590,
        current_plan_name=plan.name, current_plan_period_id=period.id,
        subscription_status="inactive", subscription_expires_at=None,
        subscription_frozen_at=now - timedelta(days=1),
        subscription_frozen_seconds=10 * 86400,
        subscription_state_locked=True,
        subscription_segments_accounted_at=now - timedelta(days=1),
    )
    calls = []

    async def unavailable(*args, **kwargs):
        calls.append((args, kwargs))
        raise remnawave.RemnawaveUnavailable("panel timeout")

    monkeypatch.setattr(subscription_freeze, "provision_remnawave", unavailable)
    assert await subscription_freeze.enforce_balance_hold(db, user.id) == subscription_freeze.UNFROZEN
    await db.refresh(user)
    assert user.subscription_frozen_at is None and user.subscription_state_locked is False
    assert len(calls) == 1
    assert await subscription_freeze.enforce_balance_hold(db, user.id) == subscription_freeze.UNCHANGED
    assert len(calls) == 1


async def test_device_addon_definitive_panel_rejection_restores_balance_payment_and_addon(
    db, make_user, monkeypatch,
):
    from app.services.user import provisioning
    plan, period = await _plan(db)
    plan.device_addon_price_per_30_days = Decimal("50.00")
    await db.commit()
    expiry = datetime.now(timezone.utc) + timedelta(days=10)
    user = await make_user(
        telegram_id=930000040, remnawave_numeric_id=601, balance=Decimal("100.00"),
        subscription_status="active", subscription_expires_at=expiry,
        current_plan_name=plan.name, current_plan_period_id=period.id,
        device_addon_count=0,
    )

    async def rejected(**kwargs):
        raise remnawave.RemnawaveSquadNotFound("missing squad")

    async def quiet(*args, **kwargs):
        return None

    old_payment = Payment(user_id=user.id, amount=Decimal("10.00"), currency="RUB",
                          provider="balance", status="completed", payment_type="balance")
    db.add(old_payment)
    await db.commit()
    old_payment_id = old_payment.id
    monkeypatch.setattr(remnawave, "update_user", rejected)
    monkeypatch.setattr(provisioning, "_auto_disable_plan_for_squad_failure", quiet)
    with pytest.raises(remnawave.RemnawaveSquadNotFound):
        await provisioning.apply_device_addon(db, user, plan, 1)
    await db.refresh(user)
    payment_rows = (await db.scalars(select(Payment).where(Payment.user_id == user.id))).all()
    assert user.balance == Decimal("100.00")
    assert user.device_addon_count == 0
    assert [row.id for row in payment_rows] == [old_payment_id]


async def test_promo_definitive_panel_rejection_rolls_back_use_payment_and_grant(
    db, make_user, monkeypatch,
):
    from app.models import PromoCode, PromoCodeUse
    from app.services import user_service
    plan, period = await _plan(db)
    expires = datetime.now(timezone.utc) + timedelta(days=10)
    user = await make_user(
        telegram_id=930000041, remnawave_numeric_id=602, balance=Decimal("0.00"),
        subscription_status="active", subscription_expires_at=expires,
        current_plan_name=plan.name, current_plan_period_id=period.id,
    )
    promo = PromoCode(
        code="RELEASEDAYS", promo_type="subscription_days", subscription_days=7,
        max_uses=0, is_active=True, expires_at=expires + timedelta(days=30),
    )
    old_payment = Payment(user_id=user.id, amount=Decimal("100.00"), currency="RUB",
                          provider="balance", status="completed", payment_type="balance")
    db.add_all([promo, old_payment])
    await db.commit()
    old_payment_id = old_payment.id

    async def rejected(**kwargs):
        raise remnawave.RemnawaveSquadNotFound("missing squad")

    async def quiet(*args, **kwargs):
        return None

    monkeypatch.setattr(remnawave, "update_user", rejected)
    monkeypatch.setattr("app.services.user.provisioning._auto_disable_plan_for_squad_failure", quiet)
    result = await user_service.apply_promo_code(db, user, "RELEASEDAYS")
    assert result["status"] == "error" and result["reason"] == "plan_unavailable"
    refreshed_user = await db.get(User, user.id, populate_existing=True)
    refreshed_promo = await db.get(PromoCode, promo.id, populate_existing=True)
    use_rows = (await db.scalars(select(PromoCodeUse).where(PromoCodeUse.promo_code_id == promo.id))).all()
    payment_rows = (await db.scalars(select(Payment).where(Payment.user_id == user.id))).all()
    assert refreshed_user.subscription_expires_at == expires
    assert refreshed_user.subscription_segments_accounted_at is None
    assert refreshed_promo.uses_count == 0
    assert use_rows == []
    assert [row.id for row in payment_rows] == [old_payment_id]


async def test_pending_retry_restores_pending_baseline_not_original(
    db, client, make_user, cabinet_auth, monkeypatch,
):
    from app.config import settings
    from app.services.subscription_state import build_restore_baseline
    admin = await make_user(telegram_id=930000042)
    user = await make_user(telegram_id=930000043, remnawave_numeric_id=603, balance=Decimal("100.00"))
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    first_baseline = await build_restore_baseline(db, user)
    user.balance = Decimal("90.00")
    await db.flush()
    first_snapshot = panel_delivery.serialize_panel_update(
        {"remnawave_id": 603, "status": "DISABLED", "active_internal_squads": []}
    )
    intent = await panel_delivery.stage_panel_delivery(db, user, first_snapshot, baseline=first_baseline)
    await db.commit()
    factory = async_sessionmaker(db.bind, expire_on_commit=False)

    async def unavailable(**kwargs):
        raise remnawave.RemnawaveUnavailable("timeout")

    monkeypatch.setattr(remnawave, "update_user", unavailable)
    with pytest.raises(remnawave.RemnawaveUnavailable):
        await panel_delivery.dispatch_panel_delivery(intent.id, session_factory=factory)
    await db.refresh(intent)
    assert intent.status == "reconciliation_required"

    second_baseline = await build_restore_baseline(db, user)
    user.balance = Decimal("80.00")
    await db.flush()
    second_snapshot = panel_delivery.serialize_panel_update(
        {"remnawave_id": 603, "status": "ACTIVE", "active_internal_squads": []}
    )
    await panel_delivery.stage_panel_delivery(db, user, second_snapshot, baseline=second_baseline)
    await db.commit()
    resolved = await client.post(
        f"/api/admin/invoice-reconciliations/subscription-deliveries/{intent.id}/resolve",
        headers=cabinet_auth(admin),
        json={"action": "retry", "confirmed_remote_state": True},
    )
    assert resolved.status_code == 200, resolved.text

    async def rejected(**kwargs):
        raise remnawave.RemnawaveError("confirmed validation failure")

    monkeypatch.setattr(remnawave, "update_user", rejected)
    with pytest.raises(remnawave.RemnawaveError):
        await panel_delivery.dispatch_panel_delivery(intent.id, session_factory=factory)
    await db.refresh(intent)
    await db.refresh(user)
    assert intent.status == "failed"
    assert user.balance == Decimal("90.00")


async def test_admin_fail_is_rejected_after_gift_activation_completed(
    db, client, make_user, cabinet_auth, monkeypatch,
):
    from app.config import settings
    admin = await make_user(telegram_id=930000044)
    user = await make_user(telegram_id=930000045)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    plan, period = await _plan(db)
    payment = Payment(user_id=user.id, amount=Decimal("0.00"), currency="RUB", provider="gift",
                      status="completed", payment_type="subscription")
    db.add(payment)
    await db.flush()
    gift = GiftCode(code="GIFT-ACTIVATEDFAIL", plan_id=plan.id, plan_period_id=period.id,
                    purchased_duration_days=30, status="activated", activated_by_user_id=user.id,
                    activation_payment_id=payment.id, payment_id=None)
    db.add(gift)
    await db.flush()
    intent = SubscriptionProvisioning(
        user_id=user.id, status="reconciliation_required",
        baseline={
            "_restore_on_failure": True,
            "_restore_fields": [],
            "_gift": {"id": gift.id, "status": "available", "activated_by_user_id": None,
                      "activated_at": None, "activation_payment_id": None},
            "_payment": {"id": payment.id, "was_new": True},
        },
        entitlement={}, request_snapshot=panel_delivery.serialize_panel_update(
            {"remnawave_id": 604, "status": "DISABLED", "active_internal_squads": []}
        ),
    )
    db.add(intent)
    await db.commit()
    payment_id, gift_id = payment.id, gift.id
    response = await client.post(
        f"/api/admin/invoice-reconciliations/subscription-deliveries/{intent.id}/resolve",
        headers=cabinet_auth(admin),
        json={"action": "fail", "confirmed_remote_state": True},
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "subscription_delivery_baseline_conflict"
    statuses = (await db.execute(select(GiftCode.status).where(GiftCode.id == gift_id))).one()
    assert statuses[0] == "activated"
    assert (await db.scalar(select(Payment.id).where(Payment.id == payment_id))) is not None


async def test_admin_retry_verifies_remote_profile_by_username_for_ambiguous_create(
    db, client, make_user, cabinet_auth, monkeypatch,
):
    from app.config import settings
    admin = await make_user(telegram_id=930000046)
    user = await make_user(telegram_id=930000047, remnawave_numeric_id=None)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    intent = SubscriptionProvisioning(
        user_id=user.id, status="reconciliation_required", baseline={},
        entitlement={}, request_snapshot={"kind": "push", "username": f"ttx{user.id}"},
    )
    db.add(intent)
    await db.commit()
    looked_up = []

    async def find_user(username):
        looked_up.append(username)
        return {"id": 610, "shortUuid": "remote-uuid", "subscriptionUrl": "https://panel/sub/610"}

    monkeypatch.setattr(remnawave, "find_user_by_username", find_user)
    response = await client.post(
        f"/api/admin/invoice-reconciliations/subscription-deliveries/{intent.id}/resolve",
        headers=cabinet_auth(admin),
        json={"action": "retry", "confirmed_remote_state": True},
    )
    assert response.status_code == 200, response.text
    assert looked_up == [f"ttx{user.id}"]
    await db.refresh(user)
    await db.refresh(intent)
    assert user.remnawave_numeric_id == 610
    assert user.remnawave_short_uuid == "remote-uuid"
    assert user.subscription_url == "https://panel/sub/610"
    assert intent.status == "prepared"


async def test_admin_requeue_rejects_creating_payment_without_provider_id(
    db, client, make_user, cabinet_auth, monkeypatch,
):
    from app.config import settings
    admin = await make_user(telegram_id=930000048)
    user = await make_user(telegram_id=930000049)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    payment = Payment(user_id=user.id, amount=Decimal("100.00"), currency="RUB",
                      provider="platega", status="creating", payment_type="balance",
                      external_id=None, provider_order_id="ttx_no_external")
    db.add(payment)
    await db.commit()
    response = await client.post(
        f"/api/admin/invoice-reconciliations/{payment.id}/resolve",
        headers=cabinet_auth(admin),
        json={"action": "requeue", "confirmed_remote_state": True},
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "payment_requeue_requires_external_id"


async def test_ambiguous_unfreeze_real_panel_path_can_be_failed_back_to_frozen(
    db, client, make_user, cabinet_auth, monkeypatch,
):
    from app.config import settings
    from app.services import remnawave as remnawave_module
    from app.services.user import subscription_freeze
    admin = await make_user(telegram_id=930000050)
    plan, period = await _plan(db)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    now = datetime.now(timezone.utc)
    user = await make_user(
        telegram_id=930000051, balance=Decimal("10.00"), remnawave_numeric_id=611,
        current_plan_name=plan.name, current_plan_period_id=period.id,
        subscription_status="inactive", subscription_expires_at=None,
        subscription_frozen_at=now - timedelta(days=1),
        subscription_frozen_seconds=10 * 86400,
        subscription_state_locked=True,
        subscription_segments_accounted_at=now - timedelta(days=1),
    )

    async def unavailable(**kwargs):
        raise remnawave_module.RemnawaveUnavailable("panel timeout")

    monkeypatch.setattr(remnawave_module, "update_user", unavailable)
    assert await subscription_freeze.enforce_balance_hold(db, user.id) == subscription_freeze.UNFROZEN
    await db.refresh(user)
    assert user.subscription_frozen_at is None
    intent = await db.scalar(select(SubscriptionProvisioning).where(
        SubscriptionProvisioning.user_id == user.id,
        SubscriptionProvisioning.status == "reconciliation_required",
    ))
    assert intent is not None and intent.baseline.get("_restore_on_failure") is True
    response = await client.post(
        f"/api/admin/invoice-reconciliations/subscription-deliveries/{intent.id}/resolve",
        headers=cabinet_auth(admin),
        json={"action": "fail", "confirmed_remote_state": True},
    )
    assert response.status_code == 200, response.text
    await db.refresh(user)
    assert user.subscription_frozen_at is not None
    assert user.subscription_frozen_seconds == 10 * 86400
    assert user.subscription_state_locked is True
    assert user.subscription_expires_at is None


async def test_panel_expiry_adoption_preserves_paused_gift_segments(db, make_user, monkeypatch):
    from app.services.subscription_segments import _load_segment_terms
    from app.tasks import expired_plan_removal
    plan, period = await _plan(db)
    buyer = await make_user(balance=Decimal("-100.00"))
    recipient = await make_user(
        telegram_id=930000060, remnawave_numeric_id=620,
        current_plan_name=plan.name, current_plan_period_id=period.id,
    )
    now = datetime.now(timezone.utc)
    purchase = Payment(user_id=buyer.id, amount=Decimal("300.00"), currency="RUB", provider="balance",
                       payment_type="gift", status="completed")
    db.add(purchase)
    await db.flush()
    gift = GiftCode(code="GIFT-ADOPTHOLD", payment_id=purchase.id, purchaser_user_id=buyer.id,
                    plan_id=plan.id, plan_period_id=period.id, purchased_duration_days=30,
                    status="activated", activated_by_user_id=recipient.id, activated_at=now)
    db.add(gift)
    await db.flush()
    await grant_gift_time(db, recipient, 30 * 86400, gift.id, now)
    await grant_personal_time(db, recipient, 10 * 86400, now)
    await db.commit()
    await db.refresh(recipient)
    new_expiry = now + timedelta(days=45)
    await expired_plan_removal._adopt_panel_expiry(db, recipient.id, now, new_expiry)
    await db.refresh(recipient)
    terms = await _load_segment_terms(db, recipient.id, for_update=False)
    assert sum(term.seconds for term in terms if not term.gift_ids) == 15 * 86400
    assert [term for term in terms if term.gift_ids] == [
        TermSegment(30 * 86400, frozenset({gift.id}))
    ]
    await db.refresh(recipient)
    assert recipient.subscription_status == "active"
    assert abs((recipient.subscription_expires_at - (now + timedelta(days=15))).total_seconds()) < 5
    assert await gift_hold_status_for_user(db, recipient, now) == GIFT_HOLD_PERSONAL
    captured = {}

    async def update_user(**kwargs):
        captured.update(kwargs)
        return {"id": kwargs["remnawave_id"], "status": kwargs.get("status"),
                "expireAt": kwargs["expire_at"].isoformat() if kwargs.get("expire_at") else None,
                "activeInternalSquads": kwargs.get("active_internal_squads", [])}

    monkeypatch.setattr(remnawave, "update_user", update_user)
    await expired_plan_removal._restore_plan_squads(
        db, recipient.id, 620, expire_at=recipient.subscription_expires_at,
    )
    assert captured["expire_at"] == recipient.subscription_expires_at
    assert captured["status"] == "ACTIVE"


async def test_admin_retry_promotes_pending_payment_id_and_restores_correct_payment(
    db, client, make_user, cabinet_auth, monkeypatch,
):
    from app.config import settings
    from app.services.subscription_state import build_restore_baseline
    admin = await make_user(telegram_id=930000070)
    user = await make_user(telegram_id=930000071, remnawave_numeric_id=630, balance=Decimal("100.00"))
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    user_id = user.id
    old_payment = Payment(user_id=user_id, amount=Decimal("10.00"), currency="RUB",
                          provider="balance", status="completed", payment_type="balance")
    db.add(old_payment)
    await db.flush()
    first_intent = SubscriptionProvisioning(
        user_id=user.id, payment_id=old_payment.id, status="reconciliation_required",
        baseline={"_restore_on_failure": True, "_restore_fields": [],
                  "_payment": {"id": old_payment.id, "was_new": True}},
        entitlement={}, request_snapshot=panel_delivery.serialize_panel_update(
            {"remnawave_id": 630, "status": "DISABLED", "active_internal_squads": []}
        ),
    )
    db.add(first_intent)
    await db.commit()
    new_payment = Payment(user_id=user.id, amount=Decimal("20.00"), currency="RUB",
                          provider="balance", status="completed", payment_type="balance")
    db.add(new_payment)
    await db.flush()
    baseline = await build_restore_baseline(db, user)
    baseline["_payment"] = {"was_new": True}
    second_snapshot = panel_delivery.serialize_panel_update(
        {"remnawave_id": 630, "status": "ACTIVE", "active_internal_squads": []}
    )
    await panel_delivery.stage_panel_delivery(
        db, user, second_snapshot, baseline=baseline, payment=new_payment,
    )
    await db.commit()
    new_payment_id = new_payment.id
    response = await client.post(
        f"/api/admin/invoice-reconciliations/subscription-deliveries/{first_intent.id}/resolve",
        headers=cabinet_auth(admin),
        json={"action": "retry", "confirmed_remote_state": True},
    )
    assert response.status_code == 200, response.text
    await db.refresh(first_intent)
    assert first_intent.payment_id == new_payment_id

    async def rejected(**kwargs):
        raise remnawave.RemnawaveError("confirmed validation failure")

    monkeypatch.setattr(remnawave, "update_user", rejected)
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    with pytest.raises(remnawave.RemnawaveError):
        await panel_delivery.dispatch_panel_delivery(first_intent.id, session_factory=factory)
    remaining = (await db.scalars(select(Payment).where(Payment.user_id == user_id))).all()
    assert [payment.id for payment in remaining] == [old_payment.id]


async def test_admin_retry_replaces_stale_local_profile_identity(
    db, client, make_user, cabinet_auth, monkeypatch,
):
    from app.config import settings
    admin = await make_user(telegram_id=930000072)
    user = await make_user(
        telegram_id=930000073, remnawave_numeric_id=700,
        remnawave_short_uuid="old-short", subscription_url="https://panel/sub/700",
    )
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    intent = SubscriptionProvisioning(
        user_id=user.id, status="reconciliation_required", baseline={},
        entitlement={}, request_snapshot={"kind": "push", "username": f"ttx{user.id}"},
    )
    db.add(intent)
    await db.commit()

    async def find_user(username):
        return {"id": 701, "shortUuid": "new-short", "subscriptionUrl": "https://panel/sub/701"}

    monkeypatch.setattr(remnawave, "find_user_by_username", find_user)
    response = await client.post(
        f"/api/admin/invoice-reconciliations/subscription-deliveries/{intent.id}/resolve",
        headers=cabinet_auth(admin),
        json={"action": "retry", "confirmed_remote_state": True},
    )
    assert response.status_code == 200, response.text
    await db.refresh(user)
    assert user.remnawave_numeric_id == 701
    assert user.remnawave_short_uuid == "new-short"
    assert user.subscription_url == "https://panel/sub/701"


async def test_definitive_squad_rejection_unfreeze_keeps_frozen_state(
    db, make_user, monkeypatch,
):
    from app.services.user import subscription_freeze
    plan, period = await _plan(db)
    now = datetime.now(timezone.utc)
    user = await make_user(
        telegram_id=930000080, balance=Decimal("10.00"), remnawave_numeric_id=640,
        current_plan_name=plan.name, current_plan_period_id=period.id,
        subscription_status="inactive", subscription_expires_at=None,
        subscription_frozen_at=now - timedelta(days=1),
        subscription_frozen_seconds=10 * 86400,
        subscription_state_locked=True,
        subscription_segments_accounted_at=now - timedelta(days=1),
    )

    async def rejected(**kwargs):
        raise remnawave.RemnawaveSquadNotFound("missing squad")

    async def quiet(*args, **kwargs):
        return None

    monkeypatch.setattr(remnawave, "update_user", rejected)
    monkeypatch.setattr("app.services.user.provisioning._auto_disable_plan_for_squad_failure", quiet)
    assert await subscription_freeze.enforce_balance_hold(db, user.id) == subscription_freeze.UNCHANGED
    await db.refresh(user)
    assert user.subscription_frozen_at == now - timedelta(days=1)
    assert user.subscription_state_locked is True
    assert user.subscription_expires_at is None


async def test_overlapping_operations_compose_rollback_journal_for_payments_promo_and_gift(
    db, make_user, monkeypatch,
):
    from app.services.subscription_state import build_restore_baseline

    plan, period = await _plan(db)
    now = datetime.now(timezone.utc)
    expires = now + timedelta(days=10)
    user = await make_user(
        telegram_id=930000090, remnawave_numeric_id=650, balance=Decimal("100.00"),
        subscription_status="active", subscription_expires_at=expires,
        current_plan_name=plan.name, current_plan_period_id=period.id,
    )
    old_payment = Payment(user_id=user.id, amount=Decimal("10.00"), currency="RUB",
                          provider="balance", status="completed", payment_type="balance")
    promo = PromoCode(
        code="OVERLAPPROMO", promo_type="discount", discount_percent=10,
        discount_duration_hours=24, max_uses=0, is_active=True,
        expires_at=expires + timedelta(days=30),
    )
    db.add_all([old_payment, promo])
    await db.flush()
    old_payment_id = old_payment.id

    # First paid operation: gift activation (payment + gift state + expiry/balance).
    baseline_a = await build_restore_baseline(db, user)
    user.balance = Decimal("70.00")
    user.subscription_expires_at = expires + timedelta(days=10)
    payment_a = Payment(user_id=user.id, amount=Decimal("0.00"), currency="RUB", provider="gift",
                        status="completed", payment_type="subscription", payment_method="gift")
    db.add(payment_a)
    await db.flush()
    gift = GiftCode(
        code="GIFT-OVERLAP", plan_id=plan.id, plan_period_id=period.id,
        purchased_duration_days=30, status="activating", activated_by_user_id=user.id,
        activation_payment_id=payment_a.id,
    )
    db.add(gift)
    await db.flush()
    baseline_a["_gift"] = {
        "id": gift.id, "status": "available", "activated_by_user_id": None,
        "activated_at": None, "activation_payment_id": None,
    }
    baseline_a["_payment"] = {"id": payment_a.id, "was_new": True}
    intent = await panel_delivery.stage_panel_delivery(
        db, user,
        panel_delivery.serialize_panel_update({
            "remnawave_id": 650, "status": "ACTIVE", "active_internal_squads": ["sq-a"],
        }),
        baseline=baseline_a, payment=payment_a,
    )
    await db.commit()
    intent_id, gift_id = intent.id, gift.id

    # Second overlapping paid operation while the first intent is still open:
    # device/balance change plus promo use.
    baseline_b = await build_restore_baseline(db, user)
    user.balance = Decimal("40.00")
    user.subscription_expires_at = expires + timedelta(days=30)
    user.active_discount_promo_code = promo.code
    user.active_discount_percent = 10
    user.active_discount_plan_id = plan.id
    user.active_discount_expires_at = now + timedelta(hours=24)
    payment_b = Payment(user_id=user.id, amount=Decimal("30.00"), currency="RUB", provider="balance",
                        status="completed", payment_type="device_addon", payment_method="balance")
    db.add(payment_b)
    await db.flush()
    promo.uses_count = 1
    db.add(PromoCodeUse(promo_code_id=promo.id, user_id=user.id))
    baseline_b["_payment"] = {"was_new": True}
    baseline_b["_promo_rollback"] = {"promo_id": promo.id, "user_id": user.id}
    restaged = await panel_delivery.stage_panel_delivery(
        db, user,
        panel_delivery.serialize_panel_update({
            "remnawave_id": 650, "status": "DISABLED", "active_internal_squads": [],
        }),
        baseline=baseline_b, payment=payment_b,
    )
    await db.commit()
    await db.refresh(restaged)
    assert restaged.id == intent_id
    assert len(restaged.baseline["_rollback_layers"]) == 2
    payment_b_id = payment_b.id

    async def rejected(**kwargs):
        raise remnawave.RemnawaveError("confirmed validation failure")

    monkeypatch.setattr(remnawave, "update_user", rejected)
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    with pytest.raises(remnawave.RemnawaveError):
        await panel_delivery.dispatch_panel_delivery(intent_id, session_factory=factory)

    await db.refresh(restaged)
    await db.refresh(user)
    await db.refresh(gift)
    await db.refresh(promo)
    assert restaged.status == "failed"
    assert user.balance == Decimal("100.00")
    assert user.subscription_expires_at == expires
    assert user.active_discount_promo_code is None
    assert user.active_discount_percent is None
    assert gift.status == "available"
    assert gift.activated_by_user_id is None
    assert gift.activation_payment_id is None
    assert promo.uses_count == 0
    uses = (await db.scalars(select(PromoCodeUse).where(PromoCodeUse.promo_code_id == promo.id))).all()
    assert uses == []
    remaining_payments = (await db.scalars(select(Payment).where(Payment.user_id == user.id))).all()
    assert [payment.id for payment in remaining_payments] == [old_payment_id]
    assert payment_a.id not in {p.id for p in remaining_payments}
    assert payment_b_id not in {p.id for p in remaining_payments}


async def test_successful_panel_write_drops_applied_rollback_layer_before_newer_rejection(
    db, make_user, monkeypatch,
):
    import asyncio

    from app.services.subscription_segments import lock_accounting
    from app.services.subscription_state import build_restore_baseline

    plan, period = await _plan(db)
    now = datetime.now(timezone.utc)
    expires = now + timedelta(days=10)
    user = await make_user(
        telegram_id=930000092, remnawave_numeric_id=660, balance=Decimal("100.00"),
        subscription_status="active", subscription_expires_at=expires,
        current_plan_name=plan.name, current_plan_period_id=period.id,
    )
    user_id = user.id
    baseline_a = await build_restore_baseline(db, user)
    user.balance = Decimal("80.00")
    expiry_a = expires + timedelta(days=10)
    user.subscription_expires_at = expiry_a
    payment_a = Payment(user_id=user_id, amount=Decimal("20.00"), currency="RUB", provider="balance",
                        status="completed", payment_type="device_addon", payment_method="balance")
    db.add(payment_a)
    await db.flush()
    payment_a_id = payment_a.id
    baseline_a["_payment"] = {"was_new": True}
    intent = await panel_delivery.stage_panel_delivery(
        db, user,
        panel_delivery.serialize_panel_update({
            "remnawave_id": 660, "status": "ACTIVE", "active_internal_squads": ["sq-a"],
        }),
        baseline=baseline_a, payment=payment_a,
    )
    await db.commit()
    intent_id = intent.id
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    started = asyncio.Event()
    release = asyncio.Event()
    calls = []

    async def update_user(**kwargs):
        calls.append(dict(kwargs))
        if len(calls) == 1:
            started.set()
            await release.wait()
            return {
                "id": kwargs["remnawave_id"], "username": f"ttx{user_id}", "shortUuid": "u1",
                "subscriptionUrl": "https://panel/sub/660", "status": "ACTIVE",
                "expireAt": (
                    kwargs["expire_at"].isoformat() if kwargs.get("expire_at") is not None
                    else expires.isoformat()
                ),
                "trafficLimitBytes": kwargs.get("traffic_limit_bytes") or 0,
                "activeInternalSquads": kwargs.get("active_internal_squads", []),
                "hwidDeviceLimit": kwargs.get("hwid_device_limit"),
                "trafficLimitStrategy": "NO_RESET", "tag": kwargs.get("tag"),
            }
        raise remnawave.RemnawaveError("confirmed validation failure")

    monkeypatch.setattr(remnawave, "update_user", update_user)
    task = asyncio.create_task(panel_delivery.dispatch_panel_delivery(intent_id, session_factory=factory))
    await asyncio.wait_for(started.wait(), 5)

    # Stage paid operation B while A's panel request is in flight.
    async with factory() as concurrent:
        await lock_accounting(concurrent)
        locked_user = await concurrent.scalar(
            select(User).where(User.id == user_id).with_for_update()
            .execution_options(populate_existing=True)
        )
        baseline_b = await build_restore_baseline(concurrent, locked_user)
        locked_user.balance = Decimal("60.00")
        locked_user.subscription_expires_at = expires + timedelta(days=20)
        payment_b = Payment(user_id=user_id, amount=Decimal("20.00"), currency="RUB", provider="balance",
                            status="completed", payment_type="device_addon", payment_method="balance")
        concurrent.add(payment_b)
        await concurrent.flush()
        payment_b_id = payment_b.id
        baseline_b["_payment"] = {"was_new": True}
        restaged = await panel_delivery.stage_panel_delivery(
            concurrent, locked_user,
            panel_delivery.serialize_panel_update({
                "remnawave_id": 660, "status": "DISABLED", "active_internal_squads": [],
            }),
            baseline=baseline_b, payment=payment_b,
        )
        await concurrent.commit()
        assert restaged.id == intent_id
        assert len(restaged.baseline["_rollback_layers"]) == 2

    release.set()
    with pytest.raises(remnawave.RemnawaveError):
        await asyncio.wait_for(task, 10)

    await db.refresh(user)
    latest_intent = await db.scalar(
        select(SubscriptionProvisioning).where(SubscriptionProvisioning.id == intent_id)
        .execution_options(populate_existing=True)
    )
    assert latest_intent.status == "failed"
    assert len(calls) == 2
    assert calls[1]["status"] == "DISABLED"
    remaining = (await db.scalars(select(Payment).where(Payment.user_id == user_id))).all()
    assert [payment.id for payment in remaining] == [payment_a_id]
    assert payment_b_id not in {payment.id for payment in remaining}
    assert user.balance == Decimal("80.00")
    assert user.subscription_expires_at == expiry_a


async def test_repeated_identical_pending_baseline_does_not_duplicate_rollback_layers(
    db, make_user, monkeypatch,
):
    from app.services.subscription_state import build_restore_baseline

    user = await make_user(
        telegram_id=930000093, remnawave_numeric_id=665, balance=Decimal("100.00"),
    )
    baseline = await build_restore_baseline(db, user)
    user.balance = Decimal("80.00")
    await db.flush()
    snapshot = panel_delivery.serialize_panel_update({
        "remnawave_id": 665, "status": "DISABLED", "active_internal_squads": [],
    })
    intent = await panel_delivery.stage_panel_delivery(db, user, snapshot, baseline=baseline)
    await db.commit()
    factory = async_sessionmaker(db.bind, expire_on_commit=False)

    async def unavailable(**kwargs):
        raise remnawave.RemnawaveUnavailable("timeout")

    monkeypatch.setattr(remnawave, "update_user", unavailable)
    with pytest.raises(remnawave.RemnawaveUnavailable):
        await panel_delivery.dispatch_panel_delivery(intent.id, session_factory=factory)
    await db.refresh(intent)
    assert intent.status == "reconciliation_required"

    # The same operation retried while fenced must keep one pending layer.
    await panel_delivery.stage_panel_delivery(db, user, snapshot, baseline=baseline)
    await db.commit()
    await panel_delivery.stage_panel_delivery(db, user, snapshot, baseline=baseline)
    await db.commit()
    await db.refresh(intent)
    pending = intent.baseline["_pending_baseline"]
    pending_layers = pending.get("_rollback_layers", [pending])
    assert len(pending_layers) == 1
