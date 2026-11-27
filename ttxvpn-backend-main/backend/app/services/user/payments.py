from datetime import datetime, timezone
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Payment, Plan, PlanPeriod, User
from app.services import community_discount
from app.services import campaigns
from app.services.user.pricing import compute_discounted_price, quote_subscription_purchase
from app.services.user.privileges import resolve_and_apply_privilege_auto_assign
from app.services.user.referrals import process_referral_payment
from app.services.user import subscription_freeze
from app.services.user.subscriptions import complete_subscription_payment, mark_payment_failed

logger = logging.getLogger(__name__)


async def complete_balance_payment(
    db: AsyncSession,
    payment: Payment,
    confirmation_method: str,
) -> "User | None":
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

    payment.status = "completed"
    payment.completed_at = datetime.now(timezone.utc)
    payment.confirmation_method = confirmation_method

    user.balance = user.balance + payment.amount
    await process_referral_payment(db, payment)
    await campaigns.apply_first_topup_cashback(db, user, payment)

    await db.commit()
    await db.refresh(user)

    if subscription_freeze.is_frozen(user):
        await subscription_freeze.enforce_balance_hold(db, user.id)
        await db.refresh(user)

    await resolve_and_apply_privilege_auto_assign(db, user, payment.amount)

    if payment.pending_purchase_plan_id is not None and payment.pending_purchase_consumed_at is None:
        user = await _attempt_pending_purchase_from_balance(db, user, payment)

    return user


async def _attempt_pending_purchase_from_balance(db: AsyncSession, user: User, payment: Payment) -> User:
    payment.pending_purchase_consumed_at = datetime.now(timezone.utc)
    await db.commit()

    plan_result = await db.execute(
        select(Plan).where(Plan.id == payment.pending_purchase_plan_id, Plan.is_active.is_(True))
    )
    plan = plan_result.scalar_one_or_none()
    if not plan:
        return user

    period = None
    if payment.pending_purchase_period_id is not None:
        period_result = await db.execute(
            select(PlanPeriod).where(
                PlanPeriod.id == payment.pending_purchase_period_id, PlanPeriod.plan_id == plan.id
            )
        )
        period = period_result.scalar_one_or_none()

    if period is not None:
        addon_quantity = payment.pending_purchase_device_addon_quantity
        try:
            membership_override = await community_discount.refresh_for_pricing(db, user)
        except community_discount.CommunityMembershipUnavailable:
            return user
        quote = await quote_subscription_purchase(
            db, user, plan, period, addon_quantity, membership_override
        )
        if quote.error_code:
            addon_quantity = 0
            quote = await quote_subscription_purchase(
                db, user, plan, period, 0, membership_override
            )
        price, discount_code, addon_quantity = quote.total, quote.discount_code, addon_quantity
    else:
        try:
            membership_override = await community_discount.refresh_for_pricing(db, user)
        except community_discount.CommunityMembershipUnavailable:
            return user
        price, discount_code = await compute_discounted_price(
            db, user, plan.id, plan.price,
            community_membership_override=membership_override,
        )
        addon_quantity = 0
    locked_user = await db.scalar(
        select(User).where(User.id == user.id).with_for_update().execution_options(populate_existing=True)
    )
    if locked_user is None or locked_user.balance < price:
        return locked_user or user
    user = locked_user
    user.balance = user.balance - price
    sub_payment = Payment(
        user_id=user.id,
        plan_id=plan.id,
        plan_period_id=period.id if period else None,
        amount=price,
        currency="RUB",
        provider="balance",
        status="pending",
        payment_type="subscription",
        payment_method="balance",
        promo_code=discount_code,
        device_addon_quantity=addon_quantity,
    )
    db.add(sub_payment)
    await db.flush()

    try:
        updated_user = await complete_subscription_payment(db, sub_payment, confirmation_method="topup_shortfall_auto")
    except Exception as exc:
        logger.warning(
            "Shortfall auto-purchase failed for user %s, plan %s: %s", user.telegram_id, plan.name, exc
        )
        await db.rollback()
        await db.refresh(user)
        return user

    return updated_user or user
