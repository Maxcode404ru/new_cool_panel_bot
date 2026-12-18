from datetime import datetime, timezone
import logging
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Payment, Plan, PlanPeriod, User
from app.services import community_discount
from app.services import campaigns
from app.services import remnawave
from app.services.user.pricing import (
    compute_discounted_price,
    plan_purchasable_by_user,
    plan_visible_to_user,
    quote_subscription_purchase,
)
from app.services.user.privileges import resolve_and_apply_privilege_auto_assign
from app.services.user.referrals import process_referral_payment
from app.services.user import subscription_freeze
from app.services.user.subscriptions import complete_subscription_payment, mark_payment_failed
from app.services.plan_purchase_lock import lock_purchase_terms
from app.services.subscription_segments import lock_accounting
from app.services.subscription_state import dispatch_panel_intents, mutate_user_balance

logger = logging.getLogger(__name__)


async def complete_balance_payment(
    db: AsyncSession,
    payment: Payment,
    confirmation_method: str,
) -> "User | None":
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

    payment.status = "completed"
    payment.completed_at = datetime.now(timezone.utc)
    payment.confirmation_method = confirmation_method

    balance_intents = await mutate_user_balance(db, user, delta=payment.amount)
    await process_referral_payment(db, payment)
    remark_intents = await campaigns.apply_first_topup_cashback(db, user, payment)
    if isinstance(remark_intents, list):
        balance_intents.extend(remark_intents)

    await db.commit()
    await dispatch_panel_intents(db, balance_intents)
    await db.refresh(user)

    if subscription_freeze.is_frozen(user):
        await subscription_freeze.enforce_balance_hold(db, user.id)
        await db.refresh(user)

    await resolve_and_apply_privilege_auto_assign(db, user, payment.amount)

    if payment.pending_purchase_plan_id is not None and payment.pending_purchase_consumed_at is None:
        user = await _attempt_pending_purchase_from_balance(db, user, payment)

    return user


async def _attempt_pending_purchase_from_balance(db: AsyncSession, user: User, payment: Payment) -> User:
    from app.services import gifts

    await lock_accounting(db)
    payment.pending_purchase_consumed_at = datetime.now(timezone.utc)
    await db.commit()

    plan_result = await db.execute(
        select(Plan).where(Plan.id == payment.pending_purchase_plan_id, Plan.is_active.is_(True))
    )
    plan = plan_result.scalar_one_or_none()
    if not plan:
        return user
    if payment.pending_purchase_is_gift and not plan.is_public:
        logger.warning(
            "Pending gift purchase for payment %s skipped: plan %s is not public",
            payment.id, plan.id,
        )
        return user
    if not plan_visible_to_user(plan, user) or not plan_purchasable_by_user(
        plan, user, datetime.now(timezone.utc)
    ):
        logger.warning(
            "Pending purchase for payment %s skipped: plan %s is no longer purchasable by user %s",
            payment.id, plan.id, user.id,
        )
        return user

    period = None
    if payment.pending_purchase_period_id is not None:
        period_result = await db.execute(
            select(PlanPeriod).where(
                PlanPeriod.id == payment.pending_purchase_period_id, PlanPeriod.plan_id == plan.id
            )
        )
        period = period_result.scalar_one_or_none()
    if plan.plan_type == "periodic" and period is None:
        # A deleted period is set NULL by its FK; never substitute a different
        # default duration after the top-up has already succeeded.
        logger.warning("Shortfall purchase skipped for payment %s: purchased period is unavailable", payment.id)
        return user

    if period is not None:
        addon_quantity = payment.pending_purchase_device_addon_quantity
        try:
            membership_override = await community_discount.refresh_for_pricing(db, user)
        except community_discount.CommunityMembershipUnavailable:
            return user
        if payment.pending_purchase_is_gift:
            quote = await gifts.quote_gift_purchase(
                db, user, plan, period, addon_quantity, membership_override
            )
            if quote.error_code:
                addon_quantity = 0
                quote = await gifts.quote_gift_purchase(
                    db, user, plan, period, 0, membership_override
                )
        else:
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
        if payment.pending_purchase_is_gift:
            return user
        try:
            membership_override = await community_discount.refresh_for_pricing(db, user)
        except community_discount.CommunityMembershipUnavailable:
            return user
        price, discount_code = await compute_discounted_price(
            db, user, plan.id, plan.price,
            community_membership_override=membership_override,
        )
        addon_quantity = 0
    if price < 0:
        logger.error("Pending purchase for payment %s has an invalid quoted plan price", payment.id)
        return user
    locked_user = await db.scalar(
        select(User).where(User.id == user.id).with_for_update().execution_options(populate_existing=True)
    )
    if locked_user is None or locked_user.balance < price:
        return locked_user or user
    user = locked_user
    user_id = user.id
    try:
        await lock_purchase_terms(db, plan, period)
    except HTTPException as exc:
        if exc.status_code != 409:
            raise
        await db.rollback()
        logger.warning("Shortfall purchase skipped for user %s: plan changed or is being edited; top-up remains on balance", user_id)
        return await db.get(User, user_id)
    plan_snapshot = SimpleNamespace(id=plan.id, name=plan.name, config_revision=plan.config_revision,
                                    squad_ids=list(plan.squad_ids or []))
    sub_payment = Payment(
        user_id=user.id,
        plan_id=plan.id,
        plan_period_id=period.id if period else None,
        amount=price,
        currency="RUB",
        provider="balance",
        status="pending",
        payment_type="gift" if payment.pending_purchase_is_gift else "subscription",
        payment_method="balance",
        promo_code=discount_code,
        device_addon_quantity=addon_quantity,
    )
    sub_payment._baseline_balance_before_debit = str(user.balance)
    balance_intents = await mutate_user_balance(db, user, delta=-price)
    db.add(sub_payment)
    await db.flush()
    payment.pending_purchase_result_payment_id = sub_payment.id
    await db.flush()

    try:
        if payment.pending_purchase_is_gift:
            updated_user, _ = await gifts.complete_gift_payment(
                db, sub_payment, confirmation_method="topup_shortfall_auto"
            )
        else:
            updated_user = await complete_subscription_payment(
                db, sub_payment, confirmation_method="topup_shortfall_auto"
            )
    except remnawave.RemnawaveSquadNotFound:
        await db.rollback()
        from app.services.user.provisioning import _auto_disable_plan_for_squad_failure

        await _auto_disable_plan_for_squad_failure(plan_snapshot, attempts=3)
        db.expire_all()
        result = await db.get(User, user_id)
        await dispatch_panel_intents(db, balance_intents)
        return result
    except Exception as exc:
        logger.warning(
            "Shortfall auto-purchase failed for user %s, plan %s: %s", user.telegram_id, plan.name, exc
        )
        await db.rollback()
        db.expire_all()
        await db.refresh(user)
        await dispatch_panel_intents(db, balance_intents)
        return user

    await dispatch_panel_intents(db, balance_intents)
    return updated_user or user
