from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Payment, Plan, PromoCode, PromoCodeUse, User
from app.services import remnawave
from app.services.renewal_period import current_plan
from app.services.user.provisioning import provision_remnawave
from app.services.subscription_segments import (
    grant_personal_time,
    lock_accounting,
    switch_or_grant_term,
)
from app.services.subscription_state import (
    build_restore_baseline,
    dispatch_panel_intents,
    mutate_user_balance,
)


async def apply_promo_code(db: AsyncSession, user: User, code: str) -> dict:
    code = (code or "").strip().upper()
    await lock_accounting(db)

    locked_user = await db.scalar(
        select(User).where(User.id == user.id).with_for_update().execution_options(populate_existing=True)
    )
    if locked_user is None:
        return {"status": "invalid", "reason": "not_found"}
    user = locked_user

    promo_result = await db.execute(
        select(PromoCode).where(PromoCode.code == code).with_for_update().execution_options(populate_existing=True)
    )
    promo = promo_result.scalar_one_or_none()
    if not promo:
        return {"status": "invalid", "reason": "not_found"}
    if not promo.is_active:
        return {"status": "invalid", "reason": "disabled"}

    now = datetime.now(timezone.utc)
    if promo.expires_at < now:
        return {"status": "invalid", "reason": "expired"}
    if promo.max_uses != 0 and promo.uses_count >= promo.max_uses:
        return {"status": "invalid", "reason": "exhausted"}

    already_used = await db.execute(
        select(PromoCodeUse).where(PromoCodeUse.promo_code_id == promo.id, PromoCodeUse.user_id == user.id)
    )
    if already_used.scalar_one_or_none():
        return {"status": "ineligible", "reason": "already_used"}

    has_active_subscription = (
        user.subscription_status == "active"
        and user.subscription_expires_at is not None
        and user.subscription_expires_at > now
    )
    if promo.promo_type == "subscription_days" and not has_active_subscription:
        return {"status": "ineligible", "reason": "requires_active_subscription"}
    if promo.promo_type == "full_plan" and has_active_subscription:
        return {"status": "ineligible", "reason": "requires_no_active_subscription"}

    baseline = await build_restore_baseline(db, user)
    promo.uses_count += 1
    db.add(PromoCodeUse(promo_code_id=promo.id, user_id=user.id))

    if promo.promo_type == "balance_topup":
        balance_intents = await mutate_user_balance(db, user, delta=promo.balance_amount)
        db.add(Payment(
            user_id=user.id, amount=promo.balance_amount, currency="RUB", provider="promo",
            status="completed", payment_type="promo", payment_method="promo",
            completed_at=now, confirmation_method="promo",
            promo_code=promo.code, promo_type=promo.promo_type,
        ))
        await db.commit()
        await dispatch_panel_intents(db, balance_intents)
        return {"status": "success", "promo_type": "balance_topup", "amount": str(promo.balance_amount)}

    if promo.promo_type == "subscription_days":
        plan = await current_plan(db, user)
        old_expiry = user.subscription_expires_at
        _, hold_status = await grant_personal_time(db, user, promo.subscription_days * 86400, now)
        if hold_status is None and user.subscription_frozen_at is None:
            new_expires = old_expiry + timedelta(days=promo.subscription_days)
            user.subscription_expires_at = new_expires
        else:
            new_expires = user.subscription_expires_at or now
        payment = Payment(
            user_id=user.id, amount=Decimal("0.00"), currency="RUB", provider="promo",
            status="completed", payment_type="promo", payment_method="promo",
            completed_at=now, confirmation_method="promo",
            promo_code=promo.code, promo_type=promo.promo_type, promo_days=promo.subscription_days,
        )
        db.add(payment)
        promo_baseline = dict(baseline)
        promo_baseline["_payment"] = {"was_new": True}
        promo_baseline["_promo_rollback"] = {"promo_id": promo.id, "user_id": user.id}
        try:
            user = await provision_remnawave(
                db, user, expire_at=new_expires,
                traffic_limit_bytes=plan.traffic_limit_bytes if plan else None, plan=plan,
                baseline=promo_baseline, panel_payment=payment, require_panel_success=True,
            )
        except remnawave.RemnawaveError:
            await db.rollback()
            await db.refresh(user)
            return {"status": "error", "reason": "plan_unavailable"}
        return {
            "status": "success", "promo_type": "subscription_days",
            "days": promo.subscription_days, "new_expires_at": user.subscription_expires_at.isoformat(),
        }

    if promo.promo_type == "full_plan":
        plan = await db.get(Plan, promo.plan_id)
        if plan is None:
            await db.rollback()
            return {"status": "error", "reason": "promo_plan_missing"}
        await switch_or_grant_term(
            db, user, now, old_remaining_seconds=None,
            new_seconds=promo.plan_duration_days * 86400,
        )
        new_expires = now + timedelta(days=promo.plan_duration_days)
        payment = Payment(
            user_id=user.id, amount=Decimal("0.00"), currency="RUB", provider="promo",
            status="completed", payment_type="promo", payment_method="promo",
            completed_at=now, confirmation_method="promo",
            promo_code=promo.code, promo_type=promo.promo_type, promo_days=promo.plan_duration_days,
            promo_plan_id=plan.id,
        )
        db.add(payment)
        promo_baseline = dict(baseline)
        promo_baseline["_payment"] = {"was_new": True}
        promo_baseline["_promo_rollback"] = {"promo_id": promo.id, "user_id": user.id}
        try:
            user = await provision_remnawave(
                db, user, expire_at=new_expires, traffic_limit_bytes=plan.traffic_limit_bytes,
                plan=plan, clear_non_permanent_overrides=True,
                baseline=promo_baseline, panel_payment=payment, require_panel_success=True,
            )
        except remnawave.RemnawaveError:
            await db.rollback()
            await db.refresh(user)
            return {"status": "error", "reason": "plan_unavailable"}
        return {
            "status": "success", "promo_type": "full_plan",
            "plan_name_ru": plan.name_ru, "plan_name_en": plan.name_en,
            "days": promo.plan_duration_days, "new_expires_at": user.subscription_expires_at.isoformat(),
        }

    discount_expires_at = now + timedelta(hours=promo.discount_duration_hours) if promo.discount_duration_hours else None
    user.active_discount_percent = promo.discount_percent
    user.active_discount_plan_id = promo.discount_plan_id
    user.active_discount_expires_at = discount_expires_at
    user.active_discount_promo_code = promo.code

    plan_name_ru = plan_name_en = None
    if promo.discount_plan_id:
        discount_plan = await db.get(Plan, promo.discount_plan_id)
        if discount_plan:
            plan_name_ru, plan_name_en = discount_plan.name_ru, discount_plan.name_en

    db.add(Payment(
        user_id=user.id, amount=Decimal("0.00"), currency="RUB", provider="promo",
        status="completed", payment_type="promo", payment_method="promo",
        completed_at=now, confirmation_method="promo",
        promo_code=promo.code, promo_type=promo.promo_type,
        promo_plan_id=promo.discount_plan_id, promo_discount_percent=promo.discount_percent,
    ))
    await db.commit()
    return {
        "status": "success", "promo_type": "discount",
        "discount_percent": promo.discount_percent,
        "plan_name_ru": plan_name_ru, "plan_name_en": plan_name_en,
        "discount_expires_at": discount_expires_at.isoformat() if discount_expires_at else None,
    }
