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

logger = logging.getLogger(__name__)

REMOVED_PLAN_PANEL_EXPIRY = timedelta(minutes=1)


async def get_current_plan(db: AsyncSession, user: User) -> Plan | None:
    return await current_plan(db, user)


async def add_subscription_days(db: AsyncSession, user: User, days: int) -> User:
    now = datetime.now(timezone.utc)
    base = user.subscription_expires_at if (user.subscription_expires_at and user.subscription_expires_at > now) else now
    new_expires = base + timedelta(days=days)
    plan = await get_current_plan(db, user)
    return await provision_remnawave(
        db, user, expire_at=new_expires, traffic_limit_bytes=plan.traffic_limit_bytes if plan else None, plan=plan,
    )


async def deduct_subscription_days(db: AsyncSession, user: User, days: int) -> User:
    now = datetime.now(timezone.utc)
    if user.subscription_expires_at and user.subscription_expires_at > now:
        new_expires = max(now, user.subscription_expires_at - timedelta(days=days))
    else:
        new_expires = now
    plan = await get_current_plan(db, user)
    return await provision_remnawave(
        db, user, expire_at=new_expires, traffic_limit_bytes=plan.traffic_limit_bytes if plan else None, plan=plan,
    )


async def change_user_plan(db: AsyncSession, user: User, plan: Plan) -> User:
    now = datetime.now(timezone.utc)
    expire_at = user.subscription_expires_at or now
    active_now = user.subscription_expires_at is not None and user.subscription_expires_at > now
    if user.current_plan_name != plan.name or not active_now:
        traffic_reset.ensure_traffic_reset_anchor(user, plan, now, restart=True)
    stored = await db.get(PlanPeriod, user.current_plan_period_id) if user.current_plan_period_id else None
    if stored is None or stored.plan_id != plan.id:
        periods = list((await db.scalars(select(PlanPeriod).where(PlanPeriod.plan_id == plan.id))).all())
        period = period_for_remaining_days(periods, remaining_subscription_days(user))
        user.current_plan_period_id = period.id if period is not None and plan.plan_type == "periodic" else None
    return await provision_remnawave(
        db, user, expire_at=expire_at, traffic_limit_bytes=plan.traffic_limit_bytes, plan=plan,
        clear_admin_device_override=True,
    )


async def remove_user_plan(db: AsyncSession, user: User) -> User:
    if user.remnawave_numeric_id:
        try:
            await remnawave.update_user(
                remnawave_id=user.remnawave_numeric_id,
                expire_at=datetime.now(timezone.utc) + REMOVED_PLAN_PANEL_EXPIRY,
                active_internal_squads=[],
            )
        except remnawave.RemnawaveNotFound:
            logger.warning(
                "Remnawave profile for user %s (id=%s) not found while removing the plan; "
                "clearing local plan state only",
                user.id, user.remnawave_numeric_id,
            )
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
        Payment.payment_type == "subscription",
        Payment.status == "completed",
        Payment.promo_code == payment.promo_code,
    ))))


async def _reject_consumed_discount(
    db: AsyncSession, payment: Payment, user: User, confirmation_method: str
) -> None:
    now = datetime.now(timezone.utc)
    if payment.provider == "balance":
        user.balance = user.balance + payment.amount
        payment.status = "failed"
    else:
        payment.status = "wrong_amount"
    payment.terminal_at = now
    payment.completed_at = now
    payment.confirmation_method = confirmation_method
    await db.commit()
    logger.warning(
        "Payment %s quoted with already used discount %s; not activating the subscription",
        payment.id, payment.promo_code,
    )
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
) -> User | None:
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

    plan_result = await db.execute(select(Plan).where(Plan.id == payment.plan_id))
    plan = plan_result.scalar_one_or_none()
    if not plan:
        await mark_payment_failed(db, payment, confirmation_method)
        return None

    duration_days, price = plan.duration_days, plan.price
    period = None
    if payment.plan_period_id:
        period_result = await db.execute(select(PlanPeriod).where(PlanPeriod.id == payment.plan_period_id))
        period = period_result.scalar_one_or_none()
        if period:
            duration_days, price = period.duration_days, period.price

    was_active = user.subscription_status == "active"
    had_plan = user.current_plan_name is not None

    now = datetime.now(timezone.utc)
    is_active_now = was_active and user.subscription_expires_at is not None and user.subscription_expires_at > now
    is_plan_switch = had_plan and is_active_now and user.current_plan_name != plan.name

    if is_plan_switch:
        old_plan = await get_current_plan(db, user)
        remaining_days = (user.subscription_expires_at - now).days
        converted_days = compute_plan_switch_days(old_plan, remaining_days, price, duration_days) if old_plan else 0
        new_expires = now + timedelta(days=duration_days + converted_days)
    else:
        base = user.subscription_expires_at if is_active_now else now
        new_expires = base + timedelta(days=duration_days)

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
            if plan.device_limit_max is not None:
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
