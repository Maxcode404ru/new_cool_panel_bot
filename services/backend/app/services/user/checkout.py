from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import Payment, PaymentMethod, PaymentMethodOption, Plan, PlanPeriod, User
from app.services import community_discount
from app.services import payment_methods as payment_methods_svc
from app.services import platega as platega_svc
from app.services.health import health
from app.services.payment_settings import get_payment_settings
from app.services.renewal_period import current_plan
from app.services.remnawave import RemnawaveSquadNotFound
from app.services.user.pricing import plan_purchasable_by_user, plan_visible_to_user
from app.services.user.subscriptions import complete_subscription_payment
from app.services.plan_purchase_lock import lock_purchase_terms


# ─── Preconditions ───────────────────────────────────────────────────────────

def require_remnawave_online(detail: str = "Remnawave unavailable") -> None:
    if not health.remnawave_online:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=detail)


async def refresh_membership_for_pricing(db: AsyncSession, user: User) -> bool | None:
    try:
        return await community_discount.refresh_for_pricing(db, user)
    except community_discount.CommunityMembershipUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="community_membership_unavailable",
            headers={"Retry-After": "30"},
        ) from exc


async def load_purchasable_plan(
    db: AsyncSession,
    user: User,
    plan_id: int,
    period_id: int | None,
    *,
    periodic_only: bool,
    is_gift: bool = False,
) -> tuple[Plan, PlanPeriod | None]:
    plan = (await db.execute(
        select(Plan).options(selectinload(Plan.periods)).where(Plan.id == plan_id)
    )).scalar_one_or_none()
    now = datetime.now(timezone.utc)
    if (
        not plan
        or not plan_visible_to_user(plan, user)
        or not plan_purchasable_by_user(plan, user, now)
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan not found")
    if is_gift and not plan.is_public:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="gift_plan_not_public"
        )
    if periodic_only and plan.plan_type != "periodic":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only periodic plans support cabinet checkout",
        )
    if period_id is None and not periodic_only:
        return plan, None
    period = next((p for p in plan.periods if p.id == period_id), None)
    if not period:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan period not found")
    return plan, period


async def require_current_plan(db: AsyncSession, user: User) -> Plan:
    plan = await current_plan(db, user)
    if plan is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="no_active_subscription")
    return plan


# ─── Provider methods ────────────────────────────────────────────────────────

async def require_heleket_method(db: AsyncSession) -> PaymentMethod:
    method = await payment_methods_svc.get_heleket_method(db)
    if not method or not method.enabled:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Heleket disabled")
    return method


def require_heleket_option(method: PaymentMethod, currency: str) -> PaymentMethodOption:
    requested_currency = currency.upper()
    option = payment_methods_svc.find_heleket_option(method, requested_currency)
    if not option or not option.enabled or option.option_key.upper().split(":", 1)[0] != "USDT":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Currency {requested_currency} not enabled",
        )
    return option


async def require_platega_method(db: AsyncSession, method_id: int) -> PaymentMethod:
    if method_id not in platega_svc.METHOD_SLUGS:
        # Removed international-card (12) and ERIP (3) ids, or an unknown id:
        # the method no longer exists, so retrying cannot succeed.
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="payment_method_unavailable"
        )
    method = await payment_methods_svc.get_platega_method(db, method_id)
    if not method or not method.enabled:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Platega disabled")
    return method


async def require_moxin_method(db: AsyncSession, method_key: str, *, scope: str) -> PaymentMethod:
    method = await payment_methods_svc.get_enabled_method_by_provider_key(
        db, "moxin", method_key, scope=scope,
    )
    if not method:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="payment_method_disabled")
    return method


async def require_2328pay_method(db: AsyncSession, *, scope: str) -> PaymentMethod:
    method = await payment_methods_svc.get_enabled_method_by_provider_key(
        db, "2328pay", "crypto", scope=scope,
    )
    if not method:
        raise HTTPException(status_code=503, detail="payment_method_disabled")
    return method


async def require_cispay_method(db: AsyncSession, method_key: str, *, scope: str) -> PaymentMethod:
    method = await payment_methods_svc.get_enabled_method_by_provider_key(
        db, "cispay", method_key, scope=scope,
    )
    if not method:
        raise HTTPException(status_code=503, detail="payment_method_disabled")
    return method


async def require_anore_method(db: AsyncSession, method_key: str, *, scope: str) -> PaymentMethod:
    method = await payment_methods_svc.get_enabled_method_by_provider_key(
        db, "anore", method_key, scope=scope,
    )
    if not method:
        raise HTTPException(status_code=503, detail="payment_method_disabled")
    return method


async def require_rollypay_method(db: AsyncSession, method_key: str, *, scope: str) -> PaymentMethod:
    method = await payment_methods_svc.get_enabled_method_by_provider_key(
        db, "rollypay", method_key, scope=scope,
    )
    if not method:
        raise HTTPException(status_code=503, detail="payment_method_disabled")
    return method


async def require_topup_within_maximum(db: AsyncSession, amount: Decimal | float) -> None:
    maximum = (await get_payment_settings(db)).balance_topup_max_amount
    if Decimal(str(amount)) > maximum:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="payment_amount_above_maximum")


# ─── Payment rows ────────────────────────────────────────────────────────────

def subscription_payment(
    user: User,
    plan: Plan,
    period: PlanPeriod | None,
    *,
    amount: Decimal,
    provider: str,
    currency: str,
    payment_method: str,
    promo_code: str | None,
    device_addon_target: int | None,
    device_addon_quantity: int = 0,
    gift: bool = False,
    **extra,
) -> Payment:
    return Payment(
        user_id=user.id,
        plan_id=plan.id,
        plan_period_id=period.id if period else None,
        amount=amount,
        currency=currency,
        provider=provider,
        status="pending",
        payment_type="gift" if gift else "subscription",
        payment_method=payment_method,
        promo_code=promo_code,
        device_addon_target=device_addon_target,
        device_addon_quantity=device_addon_quantity,
        **extra,
    )


def topup_payment(
    user: User,
    *,
    amount: Decimal,
    provider: str,
    currency: str,
    payment_method: str,
    **extra,
) -> Payment:
    return Payment(
        user_id=user.id,
        plan_id=None,
        amount=amount,
        currency=currency,
        provider=provider,
        status="pending",
        payment_type="balance",
        payment_method=payment_method,
        **extra,
    )


# ─── Balance purchase ────────────────────────────────────────────────────────

async def purchase_from_balance(
    db: AsyncSession,
    user: User,
    plan: Plan,
    period: PlanPeriod | None,
    *,
    amount: Decimal,
    promo_code: str | None,
    device_addon_target: int | None,
    device_addon_quantity: int = 0,
) -> User:
    from app.services.subscription_segments import lock_accounting
    await lock_accounting(db)
    if amount < 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid_quoted_plan_price")
    if user.balance < amount:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail={
                "code": "insufficient_balance",
                "price": str(amount),
                "required_topup": str(amount - user.balance),
            },
        )

    await lock_purchase_terms(db, plan, period)
    from app.services.subscription_state import dispatch_panel_intents, mutate_user_balance
    plan_snapshot = SimpleNamespace(id=plan.id, name=plan.name, config_revision=plan.config_revision,
                                    squad_ids=list(plan.squad_ids or []))
    payment = subscription_payment(
        user, plan, period,
        amount=amount, provider="balance", currency="RUB", payment_method="balance",
        promo_code=promo_code, device_addon_target=device_addon_target,
        device_addon_quantity=device_addon_quantity,
    )
    payment._baseline_balance_before_debit = str(user.balance)
    balance_intents = await mutate_user_balance(db, user, delta=-amount)
    db.add(payment)
    await db.flush()

    try:
        updated_user = await complete_subscription_payment(db, payment, confirmation_method="balance")
    except RemnawaveSquadNotFound:
        await db.rollback()
        from app.services.user.provisioning import _auto_disable_plan_for_squad_failure

        await _auto_disable_plan_for_squad_failure(plan_snapshot, attempts=3)
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="plan_unavailable")
    await dispatch_panel_intents(db, balance_intents)
    if not updated_user:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Failed to activate subscription")
    return updated_user
