from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
import html
import logging
import secrets
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status as http_status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import DBAPIError

from app.config import settings
from app.models import GiftCode, Payment, Plan, PlanPeriod, User
from app.models.gift import (
    GIFT_STATUS_ACTIVATED,
    GIFT_STATUS_ACTIVATING,
    GIFT_STATUS_AVAILABLE,
    GIFT_STATUS_REVOKED,
    GIFT_STATUS_REVIEW,
)
from app.services import remnawave, user_notify
from app.services.refund_observation_lock import has_refund_observation, lock_refund_observation
from app.services.status_observations import has_conflicting_status_observation
from app.services.plan_purchase_lock import lock_purchase_terms
from app.services.user.pricing import (
    PurchaseQuote,
    price_bundled_device_addon,
    quote_subscription_purchase,
    resolve_discounted_price,
)
from app.services.user.referrals import process_referral_payment
from app.services.user.subscriptions import (
    _promo_discount_consumed,
    _reject_consumed_discount,
    complete_subscription_payment,
    mark_payment_failed,
)

logger = logging.getLogger(__name__)

GIFT_CODE_PREFIX = "GIFT-"
GIFT_CODE_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
GIFT_CODE_LENGTH = 14
GIFT_CODE_GEN_MAX_ATTEMPTS = 20
GIFT_PAYMENT_PROVIDER = "gift"


def _normalize_code(code: str | None) -> str:
    return (code or "").strip().upper()


def _generate_gift_code_candidate() -> str:
    suffix = "".join(secrets.choice(GIFT_CODE_ALPHABET) for _ in range(GIFT_CODE_LENGTH))
    return f"{GIFT_CODE_PREFIX}{suffix}"


async def generate_unique_gift_code(db: AsyncSession) -> str:
    for _ in range(GIFT_CODE_GEN_MAX_ATTEMPTS):
        candidate = _generate_gift_code_candidate()
        exists = await db.scalar(select(GiftCode.id).where(GiftCode.code == candidate))
        if exists is None:
            return candidate
    raise RuntimeError("failed to generate a unique gift code after max attempts")


def _duration_days(plan: Plan, period: PlanPeriod) -> int:
    return period.duration_days


def _display_plan_name(plan: Plan) -> str:
    return plan.name_ru or plan.name_en or plan.name


def _format_date(value: datetime) -> str:
    try:
        tz = ZoneInfo(settings.notify_timezone)
    except Exception:
        tz = timezone.utc
    return value.astimezone(tz).strftime("%d.%m.%Y")


def _device_suffix(quantity: int) -> str:
    return f", +{quantity} уст." if quantity else ""


def _not_public_gift_quote() -> PurchaseQuote:
    zero = Decimal("0")
    return PurchaseQuote(
        mode="gift",
        plan_price=zero,
        explicit_addon_price=zero,
        auto_renew_addon_price=zero,
        switch_addon_surcharge=zero,
        total=zero,
        converted_days=0,
        resulting_device_addon_count=0,
        discount_code=None,
        discount_percent=None,
        error_code="gift_plan_not_public",
    )


async def quote_gift_purchase(
    db: AsyncSession,
    user: User,
    plan: Plan,
    period: PlanPeriod,
    explicit_quantity: int,
    community_membership_override: bool | None = None,
) -> PurchaseQuote:
    if not plan.is_public:
        return _not_public_gift_quote()
    discount = await resolve_discounted_price(
        db, user, plan.id, period.price, period.id, community_membership_override
    )
    addon_price, error_code = price_bundled_device_addon(plan, period, explicit_quantity)
    return PurchaseQuote(
        mode="gift",
        plan_price=discount.price,
        explicit_addon_price=addon_price,
        auto_renew_addon_price=Decimal("0"),
        switch_addon_surcharge=Decimal("0"),
        total=discount.price + addon_price,
        converted_days=0,
        resulting_device_addon_count=explicit_quantity,
        discount_code=discount.discount_code,
        discount_percent=discount.discount_percent,
        error_code=error_code,
    )


def _consume_payment_discount(user: User, payment: Payment) -> None:
    if payment.promo_code and user.active_discount_promo_code == payment.promo_code:
        user.active_discount_percent = None
        user.active_discount_plan_id = None
        user.active_discount_expires_at = None
        user.active_discount_promo_code = None


def _gift_info(gift: GiftCode, plan: Plan, period: PlanPeriod) -> dict:
    return {
        "code": gift.code,
        "plan_id": plan.id,
        "plan_name": plan.name,
        "plan_name_ru": plan.name_ru,
        "plan_name_en": plan.name_en,
        "plan_icon_revision": plan.icon_revision,
        "period_id": period.id,
        "duration_days": _duration_days(plan, period),
        "device_addon_quantity": gift.device_addon_quantity,
    }


def _project_expiry(
    user: User, quote: PurchaseQuote, duration_days: int, now: datetime
) -> datetime:
    if quote.mode == "switch":
        return now + timedelta(days=duration_days + quote.converted_days)
    base = (
        user.subscription_expires_at
        if user.subscription_status == "active"
        and user.subscription_expires_at is not None
        and user.subscription_expires_at > now
        else now
    )
    return base + timedelta(days=duration_days)


def _change_payload(
    user: User,
    plan: Plan,
    period: PlanPeriod,
    quote: PurchaseQuote,
    new_expires_at: datetime,
    effective_quantity: int,
    *,
    mode: str | None = None,
) -> dict:
    return {
        "mode": mode or quote.mode,
        "current_plan_name": user.current_plan_name,
        "current_plan_expires_at": (
            user.subscription_expires_at.isoformat() if user.subscription_expires_at else None
        ),
        "new_plan_name": plan.name,
        "new_expires_at": new_expires_at.isoformat(),
        "converted_days": quote.converted_days,
        "duration_days": _duration_days(plan, period),
        "device_addon_quantity": effective_quantity,
        "resulting_device_addon_count": quote.resulting_device_addon_count,
    }


def _purchase_message(gift: GiftCode, plan: Plan, period: PlanPeriod) -> str:
    days = _duration_days(plan, period)
    return (
        f"Подарок на тариф «{_display_plan_name(plan)}» на {days} дн."
        f"{_device_suffix(gift.device_addon_quantity)}. "
        f"Код: {gift.code}. Активируйте его в разделе «Промокод»."
    )


def _purchase_telegram_text(gift: GiftCode, plan: Plan, period: PlanPeriod) -> str:
    days = _duration_days(plan, period)
    devices = (
        f"📱 Устройств дополнительно: <b>{gift.device_addon_quantity}</b>\n"
        if gift.device_addon_quantity
        else ""
    )
    return (
        "🎁 <b>Подарок оформлен</b>\n\n"
        f"Тариф: <b>{html.escape(_display_plan_name(plan))}</b> — {days} дн.\n"
        f"{devices}"
        f"Код: <code>{gift.code}</code>\n\n"
        "Передайте код получателю. Активация — в разделе «Промокод»."
    )


def _activated_message(plan: Plan, expires_at: datetime) -> str:
    return (
        f"Подарок активирован: тариф «{_display_plan_name(plan)}» "
        f"до {_format_date(expires_at)}."
    )


def _activated_telegram_text(plan: Plan, expires_at: datetime) -> str:
    return (
        "🎁 <b>Подарок активирован</b>\n\n"
        f"Тариф: <b>{html.escape(_display_plan_name(plan))}</b>\n"
        f"Действует до: <b>{_format_date(expires_at)}</b>"
    )


async def complete_gift_payment(
    db: AsyncSession, payment: Payment, confirmation_method: str
) -> tuple[User | None, GiftCode | None]:
    existing_gift = await db.scalar(
        select(GiftCode).where(GiftCode.payment_id == payment.id)
    )
    user = await db.get(User, payment.user_id) if payment.user_id is not None else None
    if existing_gift is not None:
        if payment.status in ("failed", "refunded", "cancelled", "wrong_amount"):
            return user, existing_gift
        if payment.status != "completed":
            payment.status = "completed"
            payment.completed_at = payment.completed_at or datetime.now(timezone.utc)
            payment.confirmation_method = confirmation_method
            await db.commit()
        return user, existing_gift

    if payment.status in ("completed", "failed", "refunded", "cancelled", "wrong_amount"):
        return user, None

    user = await db.scalar(
        select(User)
        .where(User.id == payment.user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if user is None:
        await mark_payment_failed(db, payment, confirmation_method)
        return None, None

    if await _promo_discount_consumed(db, payment, user):
        await _reject_consumed_discount(db, payment, user, confirmation_method)
        return None, None

    plan = await db.get(Plan, payment.plan_id) if payment.plan_id is not None else None
    period = (
        await db.get(PlanPeriod, payment.plan_period_id)
        if payment.plan_period_id is not None
        else None
    )
    if plan is None or period is None or period.plan_id != plan.id:
        logger.error(
            "Gift payment %s references a missing or mismatched plan/period (plan=%s period=%s)",
            payment.id, payment.plan_id, payment.plan_period_id,
        )
        balance_intents = []
        if payment.provider == "balance":
            from app.services.subscription_state import mutate_user_balance
            balance_intents = await mutate_user_balance(db, user, delta=payment.amount)
        await mark_payment_failed(db, payment, confirmation_method)
        if balance_intents:
            from app.services.subscription_state import dispatch_panel_intents
            await dispatch_panel_intents(db, balance_intents)
        return None, None

    payment.status = "completed"
    payment.completed_at = datetime.now(timezone.utc)
    payment.confirmation_method = confirmation_method
    _consume_payment_discount(user, payment)

    gift = GiftCode(
        code=await generate_unique_gift_code(db),
        payment_id=payment.id,
        purchaser_user_id=user.id,
        plan_id=plan.id,
        plan_period_id=period.id,
        purchased_duration_days=period.duration_days,
        device_addon_quantity=max(payment.device_addon_quantity, 0),
        status=GIFT_STATUS_AVAILABLE,
    )
    db.add(gift)
    await db.flush()
    notification = await user_notify.add_notification(
        db,
        user,
        "gift_purchased",
        message=_purchase_message(gift, plan, period),
    )
    await db.commit()
    try:
        await user_notify.deliver_notification(
            db,
            user,
            notification,
            telegram_text=_purchase_telegram_text(gift, plan, period),
            disable_notification=user.notifications_muted,
        )
    except Exception as exc:
        logger.warning(
            "Gift purchase notification delivery failed for payment %s: %s", payment.id, exc
        )

    try:
        await process_referral_payment(db, payment)
    except Exception as exc:
        logger.warning(
            "Referral reward processing failed for gift payment %s: %s", payment.id, exc
        )
    return user, gift


async def purchase_gift_from_balance(
    db: AsyncSession,
    user: User,
    plan: Plan,
    period: PlanPeriod,
    *,
    amount: Decimal,
    promo_code: str | None,
    device_addon_quantity: int,
) -> GiftCode:
    from app.services.subscription_segments import lock_accounting
    await lock_accounting(db)
    if not plan.is_public:
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail="gift_plan_not_public",
        )
    if amount < 0:
        raise HTTPException(
            status_code=http_status.HTTP_400_BAD_REQUEST,
            detail="invalid_quoted_plan_price",
        )
    if user.balance < amount:
        raise HTTPException(
            status_code=http_status.HTTP_402_PAYMENT_REQUIRED,
            detail={
                "code": "insufficient_balance",
                "price": str(amount),
                "required_topup": str(amount - user.balance),
            },
        )

    await lock_purchase_terms(db, plan, period)
    from app.services.subscription_state import mutate_user_balance, dispatch_panel_intents
    balance_intents = await mutate_user_balance(db, user, delta=-amount)
    payment = Payment(
        user_id=user.id,
        plan_id=plan.id,
        plan_period_id=period.id,
        amount=amount,
        currency="RUB",
        provider="balance",
        status="pending",
        payment_type="gift",
        payment_method="balance",
        promo_code=promo_code,
        device_addon_quantity=device_addon_quantity,
    )
    db.add(payment)
    await db.flush()

    updated_user, gift = await complete_gift_payment(
        db, payment, confirmation_method="balance"
    )
    await dispatch_panel_intents(db, balance_intents)
    if updated_user is None or gift is None:
        raise HTTPException(
            status_code=http_status.HTTP_502_BAD_GATEWAY,
            detail="Failed to create gift code",
        )
    return gift


async def _lock_user(db: AsyncSession, user_id: int) -> User | None:
    return await db.scalar(
        select(User)
        .where(User.id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


async def _gift_purchaser_canonical_id(db: AsyncSession, user_id: int | None) -> int | None:
    seen = set()
    while user_id is not None and user_id not in seen and len(seen) < 20:
        seen.add(user_id)
        row = (await db.execute(select(User.id, User.merged_into_user_id).where(User.id == user_id))).one_or_none()
        if row is None:
            return None
        if row.merged_into_user_id is None:
            return row.id
        user_id = row.merged_into_user_id
    return None


async def _activation_quote(
    db: AsyncSession, user: User, plan: Plan, period: PlanPeriod, quantity: int
) -> tuple[PurchaseQuote, int]:
    effective = max(quantity, 0)
    # Purchased add-ons are an entitlement, even if the current plan no longer
    # sells that many. Calculate current plan/switch terms without selling them.
    quote = await quote_subscription_purchase(db, user, plan, period, 0)
    quote.resulting_device_addon_count += effective
    return quote, effective


async def _bind_gift_referral(db: AsyncSession, gift: GiftCode, user: User, purchaser_id: int | None) -> None:
    if purchaser_id is None or purchaser_id == user.id:
        return
    if user.referred_by_id is not None or user.was_referred:
        return
    from app.services.account_merge import _walk_referrer_chain_has_cycle

    if await _walk_referrer_chain_has_cycle(db, purchaser_id, user.id):
        logger.warning("Gift %s referral binding would create a cycle", gift.id)
        return
    user.referred_by_id = purchaser_id
    user.was_referred = True
    logger.info(
        "Gift %s bound recipient user:%s to purchaser user:%s",
        gift.id, user.id, purchaser_id,
    )


async def _mark_activated(
    db: AsyncSession,
    gift_id: int,
    user: User,
    plan: Plan,
    period: PlanPeriod,
    payment_id: int,
    expires_at: datetime,
) -> GiftCode:
    # Notification insertion references this user and obtains an implicit FK
    # lock, so take the user lock before the gift lock explicitly.
    locked_user = await _lock_user(db, user.id)
    if locked_user is None or locked_user.merged_into_user_id is not None:
        raise RuntimeError("gift recipient changed during activation")
    user = locked_user
    gift = await db.scalar(
        select(GiftCode)
        .where(GiftCode.id == gift_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if gift is None:
        raise RuntimeError("gift disappeared during activation")
    if gift.status in (GIFT_STATUS_REVOKED, GIFT_STATUS_REVIEW):
        raise RuntimeError("gift was revoked or requires review during activation")
    if gift.status == GIFT_STATUS_ACTIVATED:
        if gift.activated_by_user_id != user.id:
            raise RuntimeError("gift was activated by another user")
        return gift
    gift.status = GIFT_STATUS_ACTIVATED
    gift.activated_at = datetime.now(timezone.utc)
    gift.activation_payment_id = payment_id
    notification = await user_notify.add_notification(
        db,
        user,
        "gift_activated",
        message=_activated_message(plan, expires_at),
    )
    await db.commit()
    try:
        await user_notify.deliver_notification(
            db,
            user,
            notification,
            telegram_text=_activated_telegram_text(plan, expires_at),
            disable_notification=user.notifications_muted,
        )
    except Exception as exc:
        logger.warning(
            "Gift activation notification delivery failed for gift %s: %s", gift_id, exc
        )
    return gift


async def _recover_activating_gift(
    db: AsyncSession,
    gift: GiftCode,
    user: User,
    plan: Plan,
    period: PlanPeriod,
) -> dict:
    locked_user = await _lock_user(db, user.id)
    if locked_user is not None:
        user = locked_user
    locked_gift = await db.scalar(
        select(GiftCode)
        .where(GiftCode.id == gift.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked_gift is not None:
        gift = locked_gift
    if gift.status == GIFT_STATUS_REVIEW:
        return {"status": "error", "promo_type": "gift", "reason": "gift_review_required", "gift": None}
    if gift.status == GIFT_STATUS_REVOKED:
        return {
            "status": "ineligible",
            "promo_type": "gift",
            "reason": "revoked",
            "gift": _gift_info(gift, plan, period),
        }
    if gift.status == GIFT_STATUS_ACTIVATED:
        if gift.activated_by_user_id != user.id:
            return {
                "status": "ineligible",
                "promo_type": "gift",
                "reason": "already_used",
                "gift": _gift_info(gift, plan, period),
            }
        return {
            "status": "success",
            "promo_type": "gift",
            "gift": _gift_info(gift, plan, period),
            "change": {
                "mode": "already_activated",
                "current_plan_name": user.current_plan_name,
                "current_plan_expires_at": (
                    user.subscription_expires_at.isoformat()
                    if user.subscription_expires_at
                    else None
                ),
                "new_plan_name": plan.name,
                "new_expires_at": (
                    user.subscription_expires_at.isoformat()
                    if user.subscription_expires_at
                    else None
                ),
                "converted_days": 0,
                "duration_days": _duration_days(plan, period),
                "device_addon_quantity": gift.device_addon_quantity,
                "resulting_device_addon_count": user.device_addon_count,
            },
        }
    payment = (
        await db.get(Payment, gift.activation_payment_id)
        if gift.activation_payment_id is not None
        else None
    )
    if (
        payment is not None
        and payment.status == "completed"
        and gift.activated_by_user_id == user.id
    ):
        gift = await _mark_activated(
            db, gift.id, user, plan, period, payment.id,
            user.subscription_expires_at or datetime.now(timezone.utc),
        )
        return {
            "status": "success",
            "promo_type": "gift",
            "gift": _gift_info(gift, plan, period),
            "change": {
                "mode": "already_activated",
                "current_plan_name": user.current_plan_name,
                "current_plan_expires_at": (
                    user.subscription_expires_at.isoformat()
                    if user.subscription_expires_at
                    else None
                ),
                "new_plan_name": plan.name,
                "new_expires_at": (
                    user.subscription_expires_at.isoformat()
                    if user.subscription_expires_at
                    else None
                ),
                "converted_days": 0,
                "duration_days": _duration_days(plan, period),
                "device_addon_quantity": gift.device_addon_quantity,
                "resulting_device_addon_count": user.device_addon_count,
            },
        }
    # Recovery may run after a transaction rollback without the purchase's
    # refund gate. Do not make the gift available on incomplete evidence; the
    # guarded failure path can reset it after checking the purchase.
    return {
        "status": "ineligible",
        "promo_type": "gift",
        "reason": "activation_in_progress",
        "gift": _gift_info(gift, plan, period),
    }


async def apply_gift_code(
    db: AsyncSession, user: User, code: str, *, confirm: bool = False
) -> dict | None:
    from app.services.subscription_segments import lock_accounting
    await lock_accounting(db)
    code = _normalize_code(code)
    gift = await db.scalar(select(GiftCode).where(GiftCode.code == code))
    if gift is None:
        return None

    plan_id_snapshot = gift.plan_id
    purchase_identity = None
    if gift.payment_id is not None:
        purchase_identity = (await db.execute(select(Payment.id, Payment.provider, Payment.external_id,
                                                     Payment.provider_order_id)
                                               .where(Payment.id == gift.payment_id))).one_or_none()
        if purchase_identity is not None:
            await lock_refund_observation(db, purchase_identity.provider, purchase_identity.external_id)

    # Referral binding can take an FK lock on the buyer, so both accounts must
    # be locked in a stable order before either the purchase or gift rows.
    purchaser_id = gift.purchaser_user_id
    canonical_purchaser_id = await _gift_purchaser_canonical_id(db, purchaser_id)
    if purchaser_id is not None and canonical_purchaser_id is None:
        return {"status": "error", "promo_type": "gift", "reason": "gift_activation_failed", "gift": None}
    user_ids = {user.id}
    if canonical_purchaser_id is not None:
        user_ids.add(canonical_purchaser_id)
    locked_users = (await db.scalars(select(User).where(User.id.in_(user_ids)).order_by(User.id)
                                    .with_for_update().execution_options(populate_existing=True))).all()
    locked_user = next((candidate for candidate in locked_users if candidate.id == user.id), None)
    if locked_user is None:
        return {"status": "error", "promo_type": "gift", "reason": "not_found", "gift": None}
    from app.services.user.moderation import ban_detail, is_ban_active

    if is_ban_active(locked_user):
        raise HTTPException(status_code=http_status.HTTP_403_FORBIDDEN, detail=ban_detail(locked_user))
    if (locked_user.merged_into_user_id is not None or len(locked_users) != len(user_ids)
            or await _gift_purchaser_canonical_id(db, purchaser_id) != canonical_purchaser_id):
        return {"status": "error", "promo_type": "gift", "reason": "gift_activation_failed", "gift": None}
    user = locked_user

    # Plan edits lock Plan before touching periods, payments or gifts. Take
    # the same plan lock before the purchase and gift rows and revalidate it.
    if plan_id_snapshot is not None:
        try:
            await db.scalar(select(Plan).where(Plan.id == plan_id_snapshot).with_for_update(nowait=True)
                            .execution_options(populate_existing=True))
        except DBAPIError as exc:
            cause = exc.orig
            code = getattr(cause, "sqlstate", None) or getattr(getattr(cause, "__cause__", None), "sqlstate", None)
            if code != "55P03":
                raise
            await db.rollback()
            raise HTTPException(status_code=http_status.HTTP_409_CONFLICT, detail="account_changed_retry") from exc

    if gift.payment_id is not None:
        purchase_payment = await db.scalar(
            select(Payment)
            .where(Payment.id == gift.payment_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if purchase_payment is None or purchase_payment.status != "completed":
            gift = await db.scalar(
                select(GiftCode)
                .where(GiftCode.id == gift.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if gift is not None and gift.status == GIFT_STATUS_REVIEW:
                return {"status": "error", "promo_type": "gift", "reason": "gift_review_required", "gift": None}
            if gift is not None and gift.status != GIFT_STATUS_REVOKED:
                gift.status = GIFT_STATUS_REVOKED
                await db.commit()
            return {
                "status": "ineligible",
                "promo_type": "gift",
                "reason": "revoked",
                "gift": None,
            }
        if (purchase_identity is None or (purchase_payment.id, purchase_payment.provider, purchase_payment.external_id,
                purchase_payment.provider_order_id) != tuple(purchase_identity)):
            return {"status": "error", "promo_type": "gift", "reason": "gift_review_required", "gift": None}
        if (purchase_payment.provider_dispute_status is not None
                or purchase_payment.status_check_requested_at is not None
                or await has_refund_observation(db, purchase_payment)
                or await has_conflicting_status_observation(db, purchase_payment)):
            return {"status": "error", "promo_type": "gift", "reason": "gift_review_required", "gift": None}

    gift = await db.scalar(
        select(GiftCode)
        .where(GiftCode.id == gift.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if gift is None:
        return None
    if gift.purchaser_user_id != purchaser_id:
        return {"status": "error", "promo_type": "gift", "reason": "gift_activation_failed", "gift": None}
    if gift.plan_id != plan_id_snapshot:
        return {"status": "error", "promo_type": "gift", "reason": "gift_activation_failed", "gift": None}
    if gift.payment_id != (purchase_identity.id if purchase_identity is not None else None):
        return {"status": "error", "promo_type": "gift", "reason": "gift_review_required", "gift": None}

    if gift.status == GIFT_STATUS_REVIEW:
        return {"status": "error", "promo_type": "gift", "reason": "gift_review_required", "gift": None}
    if gift.status == GIFT_STATUS_REVOKED:
        return {"status": "ineligible", "promo_type": "gift", "reason": "revoked", "gift": None}

    plan = await db.get(Plan, gift.plan_id) if gift.plan_id is not None else None
    period = (
        await db.get(PlanPeriod, gift.plan_period_id)
        if gift.plan_period_id is not None
        else None
    )
    if plan is not None and period is None and gift.purchased_duration_days:
        # A retired catalog period can no longer be bought, but an existing
        # gift retains its paid duration and uses the current plan settings.
        period = SimpleNamespace(id=None, plan_id=plan.id, duration_days=gift.purchased_duration_days,
                                 price=plan.price)
    if plan is None or period is None or period.plan_id != plan.id:
        return {
            "status": "error",
            "promo_type": "gift",
            "reason": "gift_plan_missing",
            "gift": None,
        }

    info = _gift_info(gift, plan, period)
    if gift.status == GIFT_STATUS_REVOKED or gift.status not in (
        GIFT_STATUS_AVAILABLE, GIFT_STATUS_ACTIVATING, GIFT_STATUS_ACTIVATED
    ):
        return {
            "status": "ineligible",
            "promo_type": "gift",
            "reason": "revoked",
            "gift": info,
        }

    if gift.status == GIFT_STATUS_ACTIVATED:
        if gift.activated_by_user_id == user.id:
            return {
                "status": "success",
                "promo_type": "gift",
                "gift": info,
                "change": {
                    "mode": "already_activated",
                    "current_plan_name": user.current_plan_name,
                    "current_plan_expires_at": (
                        user.subscription_expires_at.isoformat()
                        if user.subscription_expires_at
                        else None
                    ),
                    "new_plan_name": plan.name,
                    "new_expires_at": (
                        user.subscription_expires_at.isoformat()
                        if user.subscription_expires_at
                        else None
                    ),
                    "converted_days": 0,
                    "duration_days": _duration_days(plan, period),
                    "device_addon_quantity": gift.device_addon_quantity,
                    "resulting_device_addon_count": user.device_addon_count,
                },
            }
        return {
            "status": "ineligible",
            "promo_type": "gift",
            "reason": "already_used",
            "gift": info,
        }

    if gift.status == GIFT_STATUS_ACTIVATING:
        return await _recover_activating_gift(db, gift, user, plan, period)

    quote, effective_quantity = await _activation_quote(
        db, user, plan, period, gift.device_addon_quantity
    )
    if quote.error_code:
        return {
            "status": "error",
            "promo_type": "gift",
            "reason": quote.error_code,
            "gift": info,
        }

    now = datetime.now(timezone.utc)
    new_expires_at = _project_expiry(user, quote, _duration_days(plan, period), now)
    change = _change_payload(
        user, plan, period, quote, new_expires_at, effective_quantity
    )
    has_active_subscription = (
        user.subscription_status == "active"
        and user.subscription_expires_at is not None
        and user.subscription_expires_at > now
    )
    if has_active_subscription and not confirm:
        return {
            "status": "confirmation_required",
            "promo_type": "gift",
            "gift": info,
            "change": change,
        }

    from app.services.subscription_segments import settle_user_term
    # Bootstrap any legacy term before this gift becomes the in-progress
    # activation that safe legacy initialization refuses to classify.
    await settle_user_term(db, user.id, now)
    gift_id = gift.id
    purchase_payment_id = gift.payment_id
    plan_id = plan.id
    disable_plan_snapshot = SimpleNamespace(id=plan.id, name=plan.name, config_revision=plan.config_revision,
                                            squad_ids=list(plan.squad_ids or []))
    period_id = period.id
    user_id = user.id
    gift_baseline = {
        "id": gift.id, "status": gift.status,
        "activated_by_user_id": gift.activated_by_user_id,
        "activated_at": gift.activated_at,
        "activation_payment_id": gift.activation_payment_id,
        "_referral_before": {
            "referred_by_id": user.referred_by_id,
            "was_referred": user.was_referred,
        },
    }
    gift.status = GIFT_STATUS_ACTIVATING
    gift.activated_by_user_id = user.id
    await _bind_gift_referral(db, gift, user, canonical_purchaser_id)

    payment = Payment(
        user_id=user.id,
        plan_id=plan.id,
        plan_period_id=period.id,
        gift_duration_days=_duration_days(plan, period),
        amount=Decimal("0.00"),
        currency="RUB",
        provider=GIFT_PAYMENT_PROVIDER,
        status="pending",
        payment_type="subscription",
        payment_method=GIFT_PAYMENT_PROVIDER,
        device_addon_quantity=effective_quantity,
        device_addon_target=quote.resulting_device_addon_count,
    )
    db.add(payment)
    await db.flush()
    gift.activation_payment_id = payment.id

    try:
        updated_user = await complete_subscription_payment(
            db, payment, confirmation_method=GIFT_PAYMENT_PROVIDER,
            gift_baseline=gift_baseline,
        )
    except remnawave.RemnawaveSquadNotFound:
        logger.warning(
            "Gift activation for gift %s failed: plan squad is unavailable", gift_id
        )
        await db.rollback()
        db.expire_all()
        # The first side-session attempt can be blocked by our plan lock. Once
        # the failed activation has rolled back, retry the disable safely.
        from app.services.user.provisioning import _auto_disable_plan_for_squad_failure

        await _auto_disable_plan_for_squad_failure(disable_plan_snapshot, attempts=3)
        return {
            "status": "error",
            "promo_type": "gift",
            "reason": "plan_unavailable",
            "gift": info,
        }
    except Exception:
        logger.exception("Gift activation failed for gift %s (payment %s)", gift_id, payment.id)
        await db.rollback()
        rolled_back_gift = await db.get(GiftCode, gift_id)
        rolled_back_user = await db.get(User, user_id)
        rolled_back_plan = await db.get(Plan, plan_id)
        rolled_back_period = await db.get(PlanPeriod, period_id) if period_id is not None else None
        if (rolled_back_period is None and rolled_back_gift is not None and rolled_back_plan is not None
                and rolled_back_gift.purchased_duration_days):
            rolled_back_period = SimpleNamespace(
                id=None, plan_id=rolled_back_plan.id, duration_days=rolled_back_gift.purchased_duration_days,
                price=rolled_back_plan.price,
            )
        if (
            rolled_back_gift is not None
            and rolled_back_user is not None
            and rolled_back_plan is not None
            and rolled_back_period is not None
        ):
            recovered = await _recover_activating_gift(
                db, rolled_back_gift, rolled_back_user, rolled_back_plan, rolled_back_period
            )
            if recovered["status"] == "success":
                return recovered
        raise

    if updated_user is None:
        failed_payment = await db.get(Payment, payment.id)
        if failed_payment is not None and failed_payment.status == "completed":
            recovered = await _recover_activating_gift(db, gift, user, plan, period)
            if recovered["status"] == "success":
                return recovered
        # Completion can commit before reporting failure. Reacquire the same
        # locks and never undo a concurrent refund, review or activation.
        if purchase_identity is not None:
            await lock_refund_observation(db, purchase_identity.provider, purchase_identity.external_id)
        await _lock_user(db, user_id)
        purchase_payment = None
        if purchase_payment_id is not None:
            purchase_payment = await db.scalar(select(Payment).where(
                Payment.id == purchase_payment_id
            ).with_for_update().execution_options(populate_existing=True))
        failed_payment = await db.scalar(select(Payment).where(
            Payment.id == payment.id
        ).with_for_update().execution_options(populate_existing=True))
        gift = await db.scalar(
            select(GiftCode)
            .where(GiftCode.id == gift_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if (gift is not None and gift.status == GIFT_STATUS_ACTIVATING
                and gift.activation_payment_id == payment.id and gift.activated_by_user_id == user_id
                and failed_payment is not None and failed_payment.status in ("failed", "cancelled", "wrong_amount")
                and purchase_payment is not None and gift.payment_id == purchase_payment.id
                and purchase_identity is not None and (purchase_payment.id, purchase_payment.provider,
                    purchase_payment.external_id, purchase_payment.provider_order_id) == tuple(purchase_identity)
                and purchase_payment.status == "completed" and purchase_payment.provider_dispute_status is None
                and purchase_payment.status_check_requested_at is None
                and not await has_refund_observation(db, purchase_payment)
                and not await has_conflicting_status_observation(db, purchase_payment)):
            gift.status = GIFT_STATUS_AVAILABLE
            gift.activated_by_user_id = None
            gift.activation_payment_id = None
            await db.commit()
        return {
            "status": "error",
            "promo_type": "gift",
            "reason": "gift_activation_failed",
            "gift": info,
        }

    expires_at = updated_user.subscription_expires_at or new_expires_at
    try:
        activated_gift = await _mark_activated(
            db, gift_id, updated_user, plan, period, payment.id, expires_at
        )
    except RuntimeError:
        logger.warning("Gift %s was revoked during activation", gift_id)
        return {
            "status": "ineligible",
            "promo_type": "gift",
            "reason": "revoked",
            "gift": info,
        }
    change["new_expires_at"] = expires_at.isoformat()
    return {
        "status": "success",
        "promo_type": "gift",
        "gift": _gift_info(activated_gift, plan, period),
        "change": change,
    }
