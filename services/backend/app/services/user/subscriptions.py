from datetime import datetime, timedelta, timezone
import logging

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Payment, Plan, PlanPeriod, User
from app.services import campaigns, community_discount, device_addon, notify, remnawave, traffic_reset
from app.services.renewal_period import current_plan, period_for_remaining_days, remaining_subscription_days
from app.services.user.pricing import (
    compute_plan_switch_days,
    resolve_renewal_device_addon_target,
)
from app.services.user.provisioning import provision_remnawave
from app.services.user.referrals import process_referral_payment
from app.services.subscription_segments import (
    clear_user_segments,
    consume_from_end_seconds,
    grant_gift_time,
    grant_personal_time,
    lock_accounting,
    settle_user_term,
    switch_or_grant_term,
)
from app.services.subscription_state import build_restore_baseline, dispatch_panel_intents, stage_panel_update

logger = logging.getLogger(__name__)

REMOVED_PLAN_PANEL_EXPIRY = timedelta(minutes=1)


async def get_current_plan(db: AsyncSession, user: User) -> Plan | None:
    return await current_plan(db, user)


async def add_subscription_days(db: AsyncSession, user: User, days: int) -> User:
    await lock_accounting(db)
    baseline = await build_restore_baseline(db, user)
    now = datetime.now(timezone.utc)
    plan = await get_current_plan(db, user)
    old_expiry = user.subscription_expires_at if (
        user.subscription_status == "active" and user.subscription_expires_at is not None
        and user.subscription_expires_at > now
    ) else None
    _, hold_status = await grant_personal_time(db, user, days * 86400, now)
    if hold_status is None and user.subscription_frozen_at is None:
        user.subscription_expires_at = (old_expiry or now) + timedelta(days=days)
    new_expires = user.subscription_expires_at or now
    return await provision_remnawave(
        db, user, expire_at=new_expires, traffic_limit_bytes=plan.traffic_limit_bytes if plan else None, plan=plan,
        baseline=baseline, require_panel_success=True,
    )


async def deduct_subscription_days(db: AsyncSession, user: User, days: int) -> User:
    await lock_accounting(db)
    baseline = await build_restore_baseline(db, user)
    now = datetime.now(timezone.utc)
    plan = await get_current_plan(db, user)
    old_expiry = user.subscription_expires_at if (
        user.subscription_status == "active" and user.subscription_expires_at is not None
        and user.subscription_expires_at > now
    ) else None
    _, hold_status = await consume_from_end_seconds(db, user, days * 86400, now)
    if hold_status is None and user.subscription_frozen_at is None and old_expiry is not None:
        user.subscription_expires_at = max(now, old_expiry - timedelta(days=days))
    elif hold_status is None and user.subscription_frozen_at is None:
        user.subscription_expires_at = now
    new_expires = user.subscription_expires_at or now
    return await provision_remnawave(
        db, user, expire_at=new_expires, traffic_limit_bytes=plan.traffic_limit_bytes if plan else None, plan=plan,
        baseline=baseline, require_panel_success=True,
    )


async def change_user_plan(db: AsyncSession, user: User, plan: Plan) -> User:
    await lock_accounting(db)
    baseline = await build_restore_baseline(db, user)
    now = datetime.now(timezone.utc)
    _, terms, held = await settle_user_term(db, user.id, now)
    active_now = user.subscription_expires_at is not None and user.subscription_expires_at > now
    expire_at = user.subscription_expires_at or now
    if user.current_plan_name != plan.name or not active_now:
        traffic_reset.ensure_traffic_reset_anchor(user, plan, now, restart=True)
    stored = await db.get(PlanPeriod, user.current_plan_period_id) if user.current_plan_period_id else None
    if stored is None or stored.plan_id != plan.id:
        periods = list((await db.scalars(select(PlanPeriod).where(PlanPeriod.plan_id == plan.id))).all())
        period = period_for_remaining_days(periods, remaining_subscription_days(user))
        user.current_plan_period_id = period.id if period is not None and plan.plan_type == "periodic" else None
    return await provision_remnawave(
        db, user, expire_at=expire_at, traffic_limit_bytes=plan.traffic_limit_bytes, plan=plan,
        clear_admin_device_override=True, baseline=baseline, require_panel_success=True,
    )


async def remove_user_plan(db: AsyncSession, user: User) -> User:
    await lock_accounting(db)
    now = datetime.now(timezone.utc)
    user_id = user.id
    before = (
        user.current_plan_name,
        user.current_plan_period_id,
        user.subscription_status,
        user.subscription_expires_at,
        user.subscription_frozen_at,
        user.subscription_frozen_seconds,
        user.subscription_segments_accounted_at,
        user.device_addon_count,
        user.device_addon_expires_at,
    )
    intent_id = None
    if user.remnawave_numeric_id:
        intent_id = await stage_panel_update(
            db, user,
            {"remnawave_id": user.remnawave_numeric_id,
             "expire_at": now + REMOVED_PLAN_PANEL_EXPIRY,
             "active_internal_squads": []},
        )
        await db.commit()
        if intent_id is not None:
            await dispatch_panel_intents_error_tolerant(db, [intent_id])
    user = await db.scalar(select(User).where(User.id == user_id).with_for_update()
                           .execution_options(populate_existing=True))
    if user is None:
        return user
    current = (
        user.current_plan_name,
        user.current_plan_period_id,
        user.subscription_status,
        user.subscription_expires_at,
        user.subscription_frozen_at,
        user.subscription_frozen_seconds,
        user.subscription_segments_accounted_at,
        user.device_addon_count,
        user.device_addon_expires_at,
    )
    if current != before:
        # A concurrent purchase, renewal or hold transition changed the local
        # entitlement while the panel update was in flight. Never overwrite it
        # with the stale plan-removal transaction.
        await db.commit()
        await db.refresh(user)
        logger.warning(
            "Plan removal for user %s skipped local cleanup after a concurrent subscription change",
            user_id,
        )
        return user
    await clear_user_segments(db, user, now)
    user.current_plan_name = None
    user.subscription_status = "inactive"
    user.subscription_expires_at = None
    user.subscription_state_locked = True
    user.subscription_frozen_at = None
    user.subscription_frozen_seconds = None
    user.device_addon_count = 0
    user.device_addon_expires_at = None
    user.device_addon_pending_count = None
    traffic_reset.clear_traffic_reset_anchor(user)
    await db.commit()
    await db.refresh(user)
    return user


async def dispatch_panel_intents_error_tolerant(db: AsyncSession, intent_ids: list[int]) -> None:
    from app.services import panel_delivery

    factory = panel_delivery._session_factory_for(db)
    for intent_id in dict.fromkeys(intent_ids):
        try:
            outcome = await panel_delivery.dispatch_panel_delivery(intent_id, session_factory=factory)
        except remnawave.RemnawaveNotFound:
            logger.warning(
                "Remnawave profile for user was not found while removing the plan; clearing local plan state only",
            )
            continue
        if outcome.status in ("completed", "missing", "busy"):
            continue
        raise remnawave.RemnawaveUnavailable(f"subscription delivery {outcome.status}")


async def mark_payment_failed(db: AsyncSession, payment: Payment, confirmation_method: str) -> None:
    if payment.status in ("completed", "failed", "cancelled", "wrong_amount", "refunded"):
        return
    user = await db.get(User, payment.user_id) if payment.user_id is not None else None
    payment.status = "failed"
    payment.terminal_at = datetime.now(timezone.utc)
    payment.completed_at = payment.terminal_at
    payment.confirmation_method = confirmation_method
    await db.commit()
    try:
        await notify.notify_payment_failed(
            name=f"{user.first_name or ''} {user.last_name or ''}".strip() if user else None,
            username=user.username if user else None,
            telegram_id=user.telegram_id if user else None,
            payment_id=payment.id,
            provider=payment.provider,
            amount=payment.amount,
            reason=confirmation_method,
        )
    except Exception as exc:
        logger.warning("Failed to send payment-failed notification for %s: %s", payment.id, exc)


SHARED_DISCOUNT_CODES = (
    community_discount.COMMUNITY_DISCOUNT_PAYMENT_CODE,
    campaigns.CAMPAIGN_DISCOUNT_PAYMENT_CODE,
)


async def _promo_discount_consumed(db: AsyncSession, payment: Payment, user: User) -> bool:
    if not payment.promo_code or payment.promo_code in SHARED_DISCOUNT_CODES:
        return False
    if user.active_discount_promo_code == payment.promo_code:
        return False
    return bool(await db.scalar(select(exists().where(
        Payment.user_id == user.id,
        Payment.id != payment.id,
        Payment.payment_type.in_(("subscription", "gift")),
        Payment.status == "completed",
        Payment.promo_code == payment.promo_code,
    ))))


async def _reject_consumed_discount(
    db: AsyncSession, payment: Payment, user: User, confirmation_method: str
) -> None:
    from app.services.subscription_state import dispatch_panel_intents, mutate_user_balance
    now = datetime.now(timezone.utc)
    balance_intents: list[int] = []
    if payment.provider == "balance":
        balance_intents = await mutate_user_balance(db, user, delta=payment.amount)
        payment.status = "failed"
    elif payment.provider == "telegram_stars" and (
        payment.payment_type == "gift" or payment.provider_rub_amount is not None
    ):
        refund_amount = payment.amount if payment.payment_type == "gift" else payment.provider_rub_amount
        balance_intents = await mutate_user_balance(db, user, delta=refund_amount)
        payment.status = "refunded"
        db.add(Payment(user_id=user.id, amount=refund_amount, currency="RUB", provider="stars_refund",
                       external_id=f"stars:{payment.id}", status="completed", payment_type="balance",
                       confirmation_method="stars_refund", completed_at=now))
    else:
        # Provider payment may already be settled. Do not mark the paid money
        # as an ordinary failed invoice when the quote can no longer be used.
        payment.status = "reconciliation"
    if payment.status != "reconciliation":
        payment.terminal_at = now
        payment.completed_at = now
    payment.confirmation_method = confirmation_method
    await db.commit()
    await dispatch_panel_intents(db, balance_intents)
    logger.warning(
        "Payment %s quoted with already used discount %s; not fulfilling the purchase",
        payment.id, payment.promo_code,
    )
    if payment.status == "reconciliation":
        logger.error("Paid payment %s needs reconciliation after its discount was consumed", payment.id)
        return
    try:
        await notify.notify_payment_failed(
            name=f"{user.first_name or ''} {user.last_name or ''}".strip(),
            username=user.username,
            telegram_id=user.telegram_id,
            payment_id=payment.id,
            provider=payment.provider,
            amount=payment.amount,
            reason="promo_discount_already_used",
        )
    except Exception as exc:
        logger.warning("Failed to send payment-failed notification for %s: %s", payment.id, exc)


async def complete_subscription_payment(
    db: AsyncSession,
    payment: Payment,
    confirmation_method: str,
    *,
    gift_baseline: dict | None = None,
) -> User | None:
    await lock_accounting(db)
    if payment.status in ("completed", "failed", "refunded"):
        return None

    user_result = await db.execute(
        select(User)
        .where(User.id == payment.user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    user = user_result.scalar_one_or_none()
    if not user:
        await mark_payment_failed(db, payment, confirmation_method)
        return None

    if await _promo_discount_consumed(db, payment, user):
        await _reject_consumed_discount(db, payment, user, confirmation_method)
        return None

    from app.services.subscription_provisioning import snapshot_user_entitlement
    from app.services.subscription_segments import snapshot_segments_raw

    baseline = snapshot_user_entitlement(user)
    baseline["_restore_on_failure"] = True
    baseline["_balance"] = str(getattr(payment, "_baseline_balance_before_debit", user.balance))
    baseline["_segments"] = await snapshot_segments_raw(db, user.id)
    payment_id = payment.id
    was_committed_payment = False
    if payment_id is not None:
        from app.services import panel_delivery
        factory = panel_delivery._session_factory_for(db)
        async with factory() as probe:
            was_committed_payment = (await probe.scalar(
                select(Payment.id).where(Payment.id == payment_id)
            )) is not None
        baseline["_payment"] = {
            "id": payment_id,
            "was_new": not was_committed_payment,
            "status": payment.status,
            "completed_at": payment.completed_at,
            "terminal_at": payment.terminal_at,
            "confirmation_method": payment.confirmation_method,
        }
    elif payment.status == "pending":
        baseline["_payment"] = {"was_new": True}

    plan_result = await db.execute(select(Plan).where(Plan.id == payment.plan_id))
    plan = plan_result.scalar_one_or_none()
    if not plan:
        if payment.provider not in ("balance", "gift"):
            payment.status = "reconciliation"
            logger.error("Paid payment %s has no plan and requires reconciliation", payment.id)
            await db.commit()
        else:
            await mark_payment_failed(db, payment, confirmation_method)
        return None

    duration_days, price = plan.duration_days, plan.price
    period = None
    if payment.plan_period_id:
        period_result = await db.execute(select(PlanPeriod).where(PlanPeriod.id == payment.plan_period_id))
        period = period_result.scalar_one_or_none()
        if period:
            duration_days, price = period.duration_days, period.price
    if payment.provider == "gift" and payment.gift_duration_days is not None:
        if payment.gift_duration_days <= 0:
            await mark_payment_failed(db, payment, confirmation_method)
            return None
        duration_days = payment.gift_duration_days

    from app.models import GiftCode
    gift_id = None
    current_gift_baseline = None
    if payment.provider == "gift":
        gift = await db.scalar(select(GiftCode).where(GiftCode.activation_payment_id == payment.id)
                               .with_for_update().execution_options(populate_existing=True))
        if gift is not None:
            gift_id = gift.id
            current_gift_baseline = {
                "id": gift.id, "status": gift.status,
                "activated_by_user_id": gift.activated_by_user_id,
                "activated_at": gift.activated_at,
                "activation_payment_id": gift.activation_payment_id,
            }
            baseline["_gift"] = current_gift_baseline
    if gift_baseline is not None:
        baseline["_gift"] = {
            key: value for key, value in gift_baseline.items() if not key.startswith("_referral")
        }
        referral_before = gift_baseline.get("_referral_before")
        if isinstance(referral_before, dict):
            baseline["referred_by_id"] = referral_before.get("referred_by_id")
            baseline["was_referred"] = bool(referral_before.get("was_referred"))

    # Freeze and revalidate the plan and period after acquiring the user lock;
    # a rename or price edit must not be applied from a stale ORM snapshot.
    from app.services.plan_purchase_lock import lock_purchase_terms

    await lock_purchase_terms(db, plan, period)
    now = datetime.now(timezone.utc)
    pre_settle_active_expiry = (
        user.subscription_expires_at
        if user.subscription_status == "active" and user.subscription_expires_at is not None
        and user.subscription_expires_at > now
        else None
    )
    # Settle elapsed personal/gift time before granting the new purchase.
    await settle_user_term(db, user.id, now)
    user = await db.scalar(select(User).where(User.id == user.id).with_for_update()
                           .execution_options(populate_existing=True))
    was_active = user.subscription_status == "active"
    had_plan = user.current_plan_name is not None
    is_active_now = was_active and user.subscription_expires_at is not None and user.subscription_expires_at > now
    is_plan_switch = had_plan and is_active_now and user.current_plan_name != plan.name

    duration_seconds = duration_days * 86400
    if is_plan_switch:
        old_plan = await get_current_plan(db, user)
        remaining_days = (user.subscription_expires_at - now).days
        converted_days = compute_plan_switch_days(old_plan, remaining_days, price, duration_days) if old_plan else 0
        _, setup_hold = await switch_or_grant_term(
            db, user, now,
            old_remaining_seconds=converted_days * 86400,
            new_seconds=duration_seconds,
            gift_id=gift_id if payment.provider == "gift" else None,
        )
        if setup_hold is None:
            new_expires = now + timedelta(days=duration_days + converted_days)
        else:
            new_expires = user.subscription_expires_at or now
    else:
        old_active_expiry = pre_settle_active_expiry
        if payment.provider == "gift" and gift_id is not None:
            _, hold_status = await grant_gift_time(db, user, duration_seconds, gift_id, now)
        else:
            _, hold_status = await grant_personal_time(db, user, duration_seconds, now)
        if hold_status is None and user.subscription_frozen_at is None:
            new_expires = (old_active_expiry or now) + timedelta(days=duration_days)
            user.subscription_expires_at = new_expires
        else:
            new_expires = user.subscription_expires_at or now

    if not had_plan or is_plan_switch or not is_active_now:
        traffic_reset.ensure_traffic_reset_anchor(user, plan, now, restart=True)

    payment.status = "completed"
    payment.completed_at = now
    payment.confirmation_method = confirmation_method
    if period is not None:
        user.current_plan_period_id = period.id

    if payment.promo_code and user.active_discount_promo_code == payment.promo_code:
        user.active_discount_percent = None
        user.active_discount_plan_id = None
        user.active_discount_expires_at = None
        user.active_discount_promo_code = None

    resulting_addon_count = 0
    if payment.provider != "telegram_stars":
        if is_plan_switch:
            carried = device_addon.active_addon_count(user, now)
            if carried or payment.device_addon_quantity:
                user.device_addon_count = carried + payment.device_addon_quantity
                user.device_addon_expires_at = new_expires
            resulting_addon_count = user.device_addon_count
        else:
            target = resolve_renewal_device_addon_target(user, plan) + payment.device_addon_quantity
            if plan.device_limit_max is not None and payment.provider != "gift":
                target = min(target, max(plan.device_limit_max - plan.device_limit_default, 0))
            if payment.device_addon_target is not None:
                target = min(target, payment.device_addon_target)
            user.device_addon_pending_count = None
            if target or user.device_addon_count:
                user.device_addon_count = target
                user.device_addon_expires_at = new_expires if target else None
            resulting_addon_count = target

    user = await provision_remnawave(
        db=db,
        user=user,
        expire_at=new_expires,
        traffic_limit_bytes=plan.traffic_limit_bytes,
        plan=plan,
        clear_non_permanent_overrides=True,
        require_panel_success=True,
        baseline=baseline,
        panel_payment=payment,
    )

    await process_referral_payment(db, payment)
    await db.commit()
    name = f"{user.first_name or ''} {user.last_name or ''}".strip() or "Пользователь"
    try:
        if had_plan:
            await notify.notify_subscription_renewal(
                name=name,
                username=user.username,
                telegram_id=user.telegram_id,
                was_active=was_active,
                plan_name=plan.name,
                duration_days=duration_days,
                expires_at=new_expires,
                price=payment.amount,
                balance_after=user.balance,
                device_addon_count=resulting_addon_count,
            )
        else:
            await notify.notify_subscription_purchase(
                name=name,
                username=user.username,
                telegram_id=user.telegram_id,
                plan_name=plan.name,
                duration_days=duration_days,
                expires_at=new_expires,
                price=payment.amount,
                balance_after=user.balance,
                device_addon_count=resulting_addon_count,
            )
    except Exception as exc:
        logger.error("Failed to send subscription notification for user %s: %s", user.telegram_id, exc)

    return user