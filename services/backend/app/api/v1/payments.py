from dataclasses import asdict
import hashlib
import json
import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from typing import Literal
from types import SimpleNamespace
from uuid import UUID
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, InternalAuth, reject_banned_user
from app.api.v1.users_common import bot_user_read
from app.config import settings
from app.models import LegacyStarsRate, Payment, Plan, PlanPeriod, StarsReceipt, StarsReceiptObservation, User
from app.schemas.payment import (
    MoxinInvoiceResponse, moxin_invoice_response,
    HeleketInvoiceResponse,
    PaymentCheckResponse,
    PlategaInvoiceResponse,
    heleket_invoice_response,
    platega_invoice_response,
)
from app.schemas.user import UserRead
from app.services import device_addon, gifts, payment_invoice
from app.services import payment_methods as payment_methods_svc
from app.services import platega as platega_svc
from app.services import user_service
from app.services.user import checkout
from app.services.payment_invoice import check_payment_cooldown
from app.services.payment_provider_settings import require_provider_enabled
from app.services.plan_labels import localized_plan_name, resolve_language
from app.services.remnawave import RemnawaveSquadNotFound
from app.services.exchange_rate import compute_payment_usd_fields
from app.services.subscription_segments import lock_accounting
from app.services.subscription_state import dispatch_panel_intents, mutate_user_balance

router = APIRouter(prefix="/payments", tags=["payments"])
logger = logging.getLogger(__name__)


async def _get_user_locked(db: AsyncSession, telegram_id: int) -> User:
    from app.services.subscription_segments import lock_accounting
    await lock_accounting(db)
    result = await db.execute(
        select(User).where(User.telegram_id == telegram_id).with_for_update().execution_options(populate_existing=True)
    )
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    from app.services.user.moderation import is_ban_active
    if is_ban_active(user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="user_banned")
    return user


async def _price_subscription_purchase(
    db: AsyncSession,
    user: User,
    plan: Plan,
    period: PlanPeriod | None,
    community_membership_override: bool | None = None,
    *,
    device_addon_quantity: int = 0,
    is_gift: bool = False,
) -> tuple[Decimal, str | None, str | None, int | None]:
    if is_gift and period is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="gift_period_required"
        )
    if period is None:
        amount, discount_code = await user_service.compute_discounted_price(
            db, user, plan.id, plan.price, community_membership_override=community_membership_override
        )
        return amount, discount_code, None, None
    if is_gift:
        quote = await gifts.quote_gift_purchase(
            db, user, plan, period, device_addon_quantity, community_membership_override
        )
    else:
        quote = await user_service.quote_subscription_purchase(
            db, user, plan, period, device_addon_quantity, community_membership_override
        )
    return quote.total, quote.discount_code, quote.error_code, quote.resulting_device_addon_count


async def _prepare_subscription_purchase(
    db: AsyncSession, telegram_id: int,
) -> tuple[User, bool | None]:
    user = await user_service.get_user_by_telegram_id(db, telegram_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    await reject_banned_user(db, user)
    membership_override = await checkout.refresh_membership_for_pricing(db, user)
    return await _get_user_locked(db, telegram_id), membership_override


async def _resolve_plan_period(
    db: AsyncSession, user: User, plan_id: int, period_id: int | None, *, is_gift: bool = False
) -> tuple[Plan, PlanPeriod | None]:
    return await checkout.load_purchasable_plan(
        db, user, plan_id, period_id, periodic_only=False, is_gift=is_gift
    )


# ─── Subscription quote ───────────────────────────────────────────────────────

class SubscriptionQuoteRequest(BaseModel):
    telegram_id: int
    plan_id: int
    period_id: int | None = None
    device_addon_quantity: int = Field(default=0, ge=0)
    is_gift: bool = False


class SubscriptionQuoteResponse(BaseModel):
    mode: str
    plan_price: Decimal
    discount_percent: int | None = None
    discount_amount: Decimal = Decimal("0")
    explicit_addon_price: Decimal = Decimal("0")
    auto_renew_addon_price: Decimal
    switch_addon_surcharge: Decimal
    total: Decimal
    converted_days: int
    resulting_device_addon_count: int
    promo_code: str | None = None
    error_code: str | None = None


@router.post("/subscription/quote", response_model=SubscriptionQuoteResponse, dependencies=[InternalAuth])
async def quote_subscription(body: SubscriptionQuoteRequest, db: AsyncSession = DB):
    user_result = await db.execute(select(User).where(User.telegram_id == body.telegram_id))
    user = user_result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    membership_override = await checkout.refresh_membership_for_pricing(db, user)
    plan, period = await _resolve_plan_period(
        db, user, body.plan_id, body.period_id, is_gift=body.is_gift
    )
    if period is None:
        if body.is_gift:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="gift_period_required"
            )
        discounted = await user_service.resolve_discounted_price(
            db, user, plan.id, plan.price, None,
            community_membership_override=membership_override,
        )
        return SubscriptionQuoteResponse(
            mode="fresh", plan_price=discounted.price,
            discount_percent=discounted.discount_percent,
            discount_amount=max(Decimal("0"), plan.price - discounted.price),
            explicit_addon_price=Decimal("0"),
            auto_renew_addon_price=Decimal("0"),
            switch_addon_surcharge=Decimal("0"), total=discounted.price,
            converted_days=0, resulting_device_addon_count=0,
            promo_code=discounted.discount_code,
        )
    if body.is_gift:
        quote = await gifts.quote_gift_purchase(
            db, user, plan, period, body.device_addon_quantity, membership_override
        )
    else:
        quote = await user_service.quote_subscription_purchase(
            db, user, plan, period, body.device_addon_quantity, membership_override
        )
    return SubscriptionQuoteResponse(
        mode=quote.mode,
        plan_price=quote.plan_price,
        discount_percent=quote.discount_percent,
        discount_amount=max(Decimal("0"), period.price - quote.plan_price),
        explicit_addon_price=quote.explicit_addon_price,
        auto_renew_addon_price=quote.auto_renew_addon_price,
        switch_addon_surcharge=quote.switch_addon_surcharge,
        total=quote.total,
        converted_days=quote.converted_days,
        resulting_device_addon_count=quote.resulting_device_addon_count,
        promo_code=quote.discount_code,
        error_code=quote.error_code,
    )


# ─── Telegram Stars ───────────────────────────────────────────────────────────

async def _find_stars_payment(db: AsyncSession, telegram_charge_id: str) -> Payment | None:
    result = await db.execute(
        select(Payment).where(
            Payment.provider == "telegram_stars", Payment.external_id == telegram_charge_id
        )
    )
    return result.scalar_one_or_none()


class StarsActivateRequest(BaseModel):
    telegram_id: int
    plan_id: int
    period_id: int | None = None
    telegram_charge_id: str
    stars_amount: int
    quoted_plan_price_rub: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    quoted_total_rub: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    promo_code: str | None = Field(default=None, max_length=64)
    device_addon_quantity: int = Field(default=0, ge=0)
    is_gift: bool = False


class StarsTopupRequest(BaseModel):
    telegram_id: int
    telegram_charge_id: str
    stars_amount: int


async def _record_stars_receipt(db: AsyncSession, body: BaseModel, kind: str) -> None:
    """Commit the charge identity before any fallible fulfillment operation."""
    payload = body.model_dump(mode="json")
    charge_id = payload["telegram_charge_id"]
    if not charge_id or len(charge_id) > 256 or payload["stars_amount"] <= 0:
        raise HTTPException(status_code=400, detail="invalid_stars_receipt")
    result = await db.execute(
        insert(StarsReceipt).values(charge_id=charge_id, kind=kind, payload=payload)
        .on_conflict_do_nothing(index_elements=[StarsReceipt.charge_id])
        .returning(StarsReceipt.id)
    )
    inserted = result.scalar_one_or_none()
    if inserted is None:
        existing = await db.scalar(select(StarsReceipt).where(StarsReceipt.charge_id == charge_id))
        if existing is None or existing.kind != kind or existing.payload != payload:
            raise HTTPException(status_code=409, detail="stars_charge_conflict")
    await db.commit()


async def _observe_stars_receipt(db: AsyncSession, body: BaseModel) -> None:
    payload = body.model_dump(mode="json")
    if not payload["telegram_charge_id"] or len(payload["telegram_charge_id"]) > 256 or payload["stars_amount"] <= 0:
        raise HTTPException(status_code=400, detail="invalid_stars_receipt")
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    await db.execute(insert(StarsReceiptObservation).values(
        fingerprint=hashlib.sha256(encoded).hexdigest(), charge_id=payload["telegram_charge_id"], payload=payload,
    ).on_conflict_do_nothing(index_elements=[StarsReceiptObservation.fingerprint]))
    await db.commit()


class StarsReserveRequest(BaseModel):
    request_id: UUID
    telegram_id: int
    payment_type: Literal["subscription", "gift", "balance"]
    plan_id: int | None = None
    period_id: int | None = None
    amount_rub: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)
    device_addon_quantity: int = Field(default=0, ge=0)


class StarsPreCheckoutRequest(BaseModel):
    reservation_id: UUID
    telegram_id: int
    stars_amount: int = Field(gt=0)
    pre_checkout_id: str = Field(min_length=1, max_length=64)


class StarsSettlementRequest(BaseModel):
    reservation_id: UUID
    telegram_id: int
    stars_amount: int = Field(gt=0)
    telegram_charge_id: str = Field(min_length=1, max_length=256)


class StarsSettlementResponse(BaseModel):
    status: Literal["completed", "balance_refunded"]
    user: UserRead


@router.post("/stars/reserve", dependencies=[InternalAuth])
async def reserve_stars(body: StarsReserveRequest, db: AsyncSession = DB):
    fingerprint = hashlib.sha256(json.dumps(body.model_dump(mode="json"), sort_keys=True,
                                           separators=(",", ":")).encode()).hexdigest()
    existing = await db.scalar(select(Payment).join(User, Payment.user_id == User.id).where(
        Payment.stars_request_key == body.request_id, User.telegram_id == body.telegram_id,
    ))
    if existing is not None:
        if existing.stars_request_hash != fingerprint:
            raise HTTPException(status_code=409, detail="stars_request_conflict")
        return {"reservation_id": str(existing.uuid), "stars_amount": int(existing.provider_amount),
                "amount_rub": str(existing.amount), "expires_at": existing.provider_expires_at,
                "status": existing.status}
    method = await payment_methods_svc.get_stars_method(db)
    if method is None or not method.enabled:
        raise HTTPException(status_code=503, detail="stars_unavailable")
    rate = method.rate_to_rub if method.rate_to_rub is not None else Decimal(str(settings.stars_to_rub_rate))
    rate = Decimal(str(rate))
    if rate <= 0:
        raise HTTPException(status_code=503, detail="stars_unavailable")
    if body.payment_type == "balance":
        user, membership = await _get_user_locked(db, body.telegram_id), None
    else:
        user, membership = await _prepare_subscription_purchase(db, body.telegram_id)
    existing = await db.scalar(select(Payment).where(Payment.stars_request_key == body.request_id))
    if existing is not None:
        if existing.user_id != user.id or existing.stars_request_hash != fingerprint:
            raise HTTPException(status_code=409, detail="stars_request_conflict")
        return {"reservation_id": str(existing.uuid), "stars_amount": int(existing.provider_amount),
                "amount_rub": str(existing.amount), "expires_at": existing.provider_expires_at,
                "status": existing.status}
    plan = period = None
    discount = None
    target = None
    if body.payment_type == "balance":
        if body.amount_rub is None or body.plan_id is not None or body.period_id is not None or body.device_addon_quantity:
            raise HTTPException(status_code=400, detail="invalid_stars_reservation")
        amount = body.amount_rub
    else:
        checkout.require_remnawave_online()
        if body.plan_id is None or body.amount_rub is not None:
            raise HTTPException(status_code=400, detail="invalid_stars_reservation")
        if body.payment_type == "subscription" and body.device_addon_quantity:
            raise HTTPException(status_code=400, detail="stars_addon_unavailable")
        plan, period = await _resolve_plan_period(db, user, body.plan_id, body.period_id, is_gift=body.payment_type == "gift")
        amount, discount, error, target = await _price_subscription_purchase(
            db, user, plan, period, membership,
            device_addon_quantity=body.device_addon_quantity, is_gift=body.payment_type == "gift",
        )
        if error:
            raise HTTPException(status_code=400, detail=error)
    stars = max(1, int((amount / rate).to_integral_value(rounding=ROUND_CEILING)))
    if stars > 9_999_999_999:
        raise HTTPException(status_code=400, detail="invalid_stars_amount")
    charged_rub = (Decimal(stars) * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if charged_rub > Decimal("9999999999.99"):
        raise HTTPException(status_code=400, detail="invalid_stars_amount")
    if body.payment_type == "balance":
        amount = charged_rub
    payment = Payment(
        user_id=user.id, plan_id=plan.id if plan else None, plan_period_id=period.id if period else None,
        amount=amount, currency="XTR", provider="telegram_stars", payment_type=body.payment_type,
        provider_amount=Decimal(stars), provider_rub_amount=charged_rub,
        provider_expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
        payment_method="stars", promo_code=discount, device_addon_quantity=body.device_addon_quantity,
        device_addon_target=target, stars_request_key=body.request_id, stars_request_hash=fingerprint,
    )
    try:
        await payment_invoice._reserve_plan_invoice(
            db, payment, payment_invoice._new_provider_reference(), initial_status="stars_reserved"
        )
    except IntegrityError:
        await db.rollback()
        existing = await db.scalar(select(Payment).where(Payment.stars_request_key == body.request_id))
        if existing is None:
            raise
        if existing.stars_request_hash != fingerprint:
            raise HTTPException(status_code=409, detail="stars_request_conflict")
        owner = await db.get(User, existing.user_id) if existing.user_id is not None else None
        if owner is None or owner.telegram_id != body.telegram_id:
            raise HTTPException(status_code=409, detail="stars_request_conflict")
        return {"reservation_id": str(existing.uuid), "stars_amount": int(existing.provider_amount),
                "amount_rub": str(existing.amount), "expires_at": existing.provider_expires_at,
                "status": existing.status}
    return {"reservation_id": str(payment.uuid), "stars_amount": stars, "amount_rub": str(amount),
            "expires_at": payment.provider_expires_at, "status": payment.status}


async def _locked_stars_payment(db: AsyncSession, reservation_id: UUID) -> tuple[Payment, User]:
    from app.services.subscription_segments import lock_accounting
    await lock_accounting(db)
    owner_id = await db.scalar(select(Payment.user_id).where(
        Payment.uuid == reservation_id, Payment.provider == "telegram_stars"
    ))
    if owner_id is None:
        raise HTTPException(status_code=404, detail="stars_reservation_not_found")
    user = await db.scalar(select(User).where(User.id == owner_id).with_for_update()
                           .execution_options(populate_existing=True))
    payment = await db.scalar(select(Payment).where(
        Payment.uuid == reservation_id, Payment.provider == "telegram_stars"
    ).with_for_update().execution_options(populate_existing=True))
    if user is None or payment is None or payment.user_id != user.id or user.merged_into_user_id is not None:
        raise HTTPException(status_code=409, detail="account_changed_retry")
    return payment, user


@router.post("/stars/pre-checkout", dependencies=[InternalAuth])
async def pre_checkout_stars(body: StarsPreCheckoutRequest, db: AsyncSession = DB):
    payment, user = await _locked_stars_payment(db, body.reservation_id)
    if user is None or user.telegram_id != body.telegram_id or payment.provider_amount != body.stars_amount:
        raise HTTPException(status_code=409, detail="stars_reservation_mismatch")
    if (payment.status == "stars_approved" and payment.provider_order_id == body.pre_checkout_id
            and payment.provider_expires_at > datetime.now(timezone.utc)):
        return {"status": "approved"}
    if payment.status != "stars_reserved" or payment.provider_expires_at <= datetime.now(timezone.utc):
        raise HTTPException(status_code=409, detail="stars_reservation_expired")
    from app.services.user.moderation import is_ban_active
    if is_ban_active(user):
        raise HTTPException(status_code=403, detail="user_banned")
    if payment.payment_type != "balance":
        checkout.require_remnawave_online()
    payment.status = "stars_approved"
    payment.provider_expires_at = datetime.now(timezone.utc) + timedelta(minutes=15)
    payment.provider_order_id = body.pre_checkout_id
    await db.commit()
    return {"status": "approved"}


@router.post("/stars/settle", response_model=StarsSettlementResponse, dependencies=[InternalAuth])
async def settle_stars(body: StarsSettlementRequest, db: AsyncSession = DB):
    # Keep even mismatched bot submissions without claiming the charge ID.
    await _observe_stars_receipt(db, body)
    payment, user = await _locked_stars_payment(db, body.reservation_id)
    if user.telegram_id != body.telegram_id or payment.provider_amount != body.stars_amount:
        raise HTTPException(status_code=409, detail="stars_reservation_mismatch")
    if payment.external_id not in (None, body.telegram_charge_id):
        raise HTTPException(status_code=409, detail="stars_charge_conflict")
    if payment.status not in ("stars_approved", "pending", "completed", "refunded") and not (
        payment.status == "failed" and payment.confirmation_method == "stars_expired"
    ):
        raise HTTPException(status_code=409, detail="stars_reservation_not_approved")
    await _record_stars_receipt(db, body, "reservation")
    payment, user = await _locked_stars_payment(db, body.reservation_id)
    if user.telegram_id != body.telegram_id or payment.provider_amount != body.stars_amount:
        raise HTTPException(status_code=409, detail="stars_reservation_mismatch")
    if payment.external_id not in (None, body.telegram_charge_id):
        raise HTTPException(status_code=409, detail="stars_charge_conflict")
    if payment.status in ("completed", "refunded"):
        return StarsSettlementResponse(status="completed" if payment.status == "completed" else "balance_refunded",
                                       user=await bot_user_read(db, user))
    if payment.status == "stars_approved" and payment.provider_expires_at <= datetime.now(timezone.utc):
        payment.status = "failed"
        payment.confirmation_method = "stars_expired"
        payment.terminal_at = datetime.now(timezone.utc)
    if payment.status == "failed" and payment.confirmation_method == "stars_expired":
        # A charge can arrive after the hold expired. Return its recorded RUB
        # purchase amount rather than fulfilling changed or deleted terms.
        payment.external_id = body.telegram_charge_id
        payment.status = "refunded"
        payment.completed_at = datetime.now(timezone.utc)
        refund_amount = payment.amount if payment.payment_type == "gift" else payment.provider_rub_amount
        if refund_amount is None:
            raise HTTPException(status_code=409, detail="stars_rate_reconciliation_required")
        balance_intents = await mutate_user_balance(db, user, delta=refund_amount)
        db.add(Payment(user_id=user.id, amount=refund_amount, currency="RUB", provider="stars_refund",
                       external_id=f"stars:{payment.id}", status="completed", payment_type="balance",
                       confirmation_method="stars_refund", completed_at=payment.completed_at))
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            raise HTTPException(status_code=409, detail="stars_charge_conflict")
        await dispatch_panel_intents(db, balance_intents)
        return StarsSettlementResponse(status="balance_refunded", user=await bot_user_read(db, user))
    if payment.status not in ("stars_approved", "pending"):
        raise HTTPException(status_code=409, detail="stars_reservation_not_approved")
    payment.external_id = body.telegram_charge_id
    payment.status = "pending"
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="stars_charge_conflict")
    payment, user = await _locked_stars_payment(db, body.reservation_id)
    if payment.status == "completed":
        return StarsSettlementResponse(status="completed", user=await bot_user_read(db, await db.get(User, payment.user_id)))
    if payment.payment_type == "balance":
        updated = await user_service.complete_balance_payment(db, payment, confirmation_method="stars")
    elif payment.payment_type == "gift":
        updated, _ = await gifts.complete_gift_payment(db, payment, confirmation_method="stars")
    else:
        delivery_plan = await db.get(Plan, payment.plan_id) if payment.plan_id is not None else None
        plan_snapshot = (SimpleNamespace(id=delivery_plan.id, name=delivery_plan.name,
                                         config_revision=delivery_plan.config_revision,
                                         squad_ids=list(delivery_plan.squad_ids or [])) if delivery_plan else None)
        try:
            updated = await user_service.complete_subscription_payment(db, payment, confirmation_method="stars")
        except RemnawaveSquadNotFound:
            await db.rollback()
            if plan_snapshot is not None:
                from app.services.user.provisioning import _auto_disable_plan_for_squad_failure

                try:
                    await _auto_disable_plan_for_squad_failure(plan_snapshot, attempts=3)
                except Exception:
                    logger.exception("Failed to disable plan %s after Stars delivery failed", plan_snapshot.id)
            payment, user = await _locked_stars_payment(db, body.reservation_id)
            if (payment.status == "pending" and payment.external_id == body.telegram_charge_id
                    and payment.provider_amount == body.stars_amount and user.telegram_id == body.telegram_id):
                amount = payment.provider_rub_amount
                if amount is None or amount <= 0:
                    raise HTTPException(status_code=409, detail="stars_rate_reconciliation_required")
                now = datetime.now(timezone.utc)
                payment.status = "refunded"
                payment.terminal_at = payment.completed_at = now
                payment.confirmation_method = "stars_refund"
                balance_intents = await mutate_user_balance(db, user, delta=amount)
                db.add(Payment(user_id=user.id, amount=amount, currency="RUB", provider="stars_refund",
                               external_id=f"stars:{payment.id}", status="completed", payment_type="balance",
                               confirmation_method="stars_refund", completed_at=now))
                from app.services import user_notify

                await user_notify.add_notification(db, user, "payment_refunded",
                                                   message=f"Покупка недоступна. На баланс возвращено {amount} ₽.")
                await db.commit()
                await dispatch_panel_intents(db, balance_intents)
            elif payment.status not in ("completed", "refunded"):
                raise HTTPException(status_code=409, detail="stars_charge_conflict")
            return StarsSettlementResponse(status="completed" if payment.status == "completed" else "balance_refunded",
                                           user=await bot_user_read(db, user))
    if updated is None:
        await db.refresh(payment)
        if payment.status == "refunded":
            refreshed_user = await db.get(User, payment.user_id, populate_existing=True)
            return StarsSettlementResponse(status="balance_refunded", user=await bot_user_read(db, refreshed_user))
        raise HTTPException(status_code=503, detail="stars_fulfillment_pending")
    return StarsSettlementResponse(status="completed", user=await bot_user_read(db, updated))


async def _resume_legacy_stars_payment(db: AsyncSession, payment: Payment, user: User) -> User:
    await lock_accounting(db)
    locked_user = await db.scalar(select(User).where(User.id == payment.user_id).with_for_update()
                                  .execution_options(populate_existing=True))
    current = await db.scalar(select(Payment).where(Payment.id == payment.id).with_for_update()
                              .execution_options(populate_existing=True))
    if locked_user is None or current is None or current.user_id != locked_user.id or locked_user.merged_into_user_id is not None:
        raise HTTPException(status_code=409, detail="account_changed_retry")
    if current.status == "completed":
        return locked_user
    if current.status == "refunded":
        raise HTTPException(status_code=409, detail="payment_refunded_to_balance")
    if current.status != "pending":
        raise HTTPException(status_code=409, detail="stars_fulfillment_unavailable")
    if current.payment_type == "balance":
        updated = await user_service.complete_balance_payment(db, current, confirmation_method="stars")
    elif current.payment_type == "gift":
        updated, _ = await gifts.complete_gift_payment(db, current, confirmation_method="stars")
    else:
        updated = await user_service.complete_subscription_payment(db, current, confirmation_method="stars")
    if updated is None:
        await db.refresh(current)
        if current.status == "refunded":
            detail = "gift_refunded_to_balance" if current.payment_type == "gift" else "payment_refunded_to_balance"
            raise HTTPException(status_code=409, detail=detail)
        raise HTTPException(status_code=503, detail="stars_fulfillment_pending")
    return updated


@router.post("/stars/topup", response_model=UserRead, dependencies=[InternalAuth])
async def topup_stars(body: StarsTopupRequest, db: AsyncSession = DB):
    await _observe_stars_receipt(db, body)
    await _record_stars_receipt(db, body, "topup")
    await lock_accounting(db)
    user = await user_service.get_user_by_telegram_id(db, body.telegram_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    existing = await _find_stars_payment(db, body.telegram_charge_id)
    if existing:
        if existing.user_id != user.id or existing.payment_type != "balance":
            raise HTTPException(status_code=409, detail="stars_charge_conflict")
        resumed = await _resume_legacy_stars_payment(db, existing, user)
        return await bot_user_read(db, resumed)

    # A Stars charge has already occurred. Preserve the funds even if the
    # buyer was banned after Telegram pre-checkout.
    original_user_id = user.id
    user = await db.scalar(select(User).where(User.telegram_id == body.telegram_id).with_for_update()
                           .execution_options(populate_existing=True))
    if user is None or user.id != original_user_id or user.merged_into_user_id is not None:
        raise HTTPException(status_code=409, detail="account_changed_retry")

    legacy_rate = await db.get(LegacyStarsRate, 1)
    if legacy_rate is None or legacy_rate.rate_to_rub <= 0:
        raise HTTPException(status_code=409, detail="stars_rate_reconciliation_required")
    rub_amount = (Decimal(body.stars_amount) * legacy_rate.rate_to_rub).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if rub_amount > Decimal("9999999999.99"):
        raise HTTPException(status_code=409, detail="stars_rate_reconciliation_required")

    payment = Payment(
        user_id=user.id,
        plan_id=None,
        amount=rub_amount,
        currency="XTR",
        provider="telegram_stars",
        external_id=body.telegram_charge_id,
        status="pending",
        payment_type="balance",
        payment_method="stars",
    )
    db.add(payment)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        current_user = await user_service.get_user_by_telegram_id(db, body.telegram_id)
        current_payment = await _find_stars_payment(db, body.telegram_charge_id)
        if current_user is None or current_payment is None or current_payment.user_id != current_user.id:
            raise HTTPException(status_code=409, detail="stars_charge_conflict")
        resumed = await _resume_legacy_stars_payment(db, current_payment, current_user)
        return await bot_user_read(db, resumed)

    updated_user = await user_service.complete_balance_payment(db, payment, confirmation_method="stars")
    if not updated_user:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Failed to credit balance")
    return await bot_user_read(db, updated_user)


async def _refund_unavailable_legacy_stars_purchase(db: AsyncSession, user: User, body: StarsActivateRequest) -> None:
    from app.services import user_notify
    await lock_accounting(db)

    if body.is_gift:
        refund_amount = body.quoted_total_rub
        if refund_amount is None and body.device_addon_quantity == 0:
            refund_amount = body.quoted_plan_price_rub
        if refund_amount is None:
            raise HTTPException(status_code=409, detail="stars_rate_reconciliation_required")
        plan = await db.get(Plan, body.plan_id)
        period = await db.get(PlanPeriod, body.period_id) if body.period_id is not None else None
        base_price = None
        addon_base_price = Decimal("0")
        if plan is not None and period is not None and period.plan_id == plan.id:
            base_price = period.price
            if body.device_addon_quantity > 0:
                if plan.plan_type != "periodic" or plan.device_addon_price_per_30_days is None:
                    base_price = None
                else:
                    addon_base_price = (
                        device_addon.calculate_addon_price(
                            plan.device_addon_price_per_30_days, period.duration_days
                        ) * body.device_addon_quantity
                    )
        if base_price is not None:
            if refund_amount > base_price + addon_base_price:
                raise HTTPException(status_code=400, detail="invalid_quoted_plan_price")
        else:
            legacy_rate = await db.get(LegacyStarsRate, 1)
            if legacy_rate is None or legacy_rate.rate_to_rub <= 0:
                raise HTTPException(status_code=409, detail="stars_rate_reconciliation_required")
            paid_rub = (Decimal(body.stars_amount) * legacy_rate.rate_to_rub).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if refund_amount > paid_rub:
                raise HTTPException(status_code=400, detail="invalid_quoted_plan_price")
        if refund_amount > Decimal("9999999999.99"):
            raise HTTPException(status_code=409, detail="stars_rate_reconciliation_required")
    else:
        legacy_rate = await db.get(LegacyStarsRate, 1)
        if legacy_rate is None or legacy_rate.rate_to_rub <= 0:
            raise HTTPException(status_code=409, detail="stars_rate_reconciliation_required")
        refund_amount = (Decimal(body.stars_amount) * legacy_rate.rate_to_rub).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if refund_amount > Decimal("9999999999.99"):
            raise HTTPException(status_code=409, detail="stars_rate_reconciliation_required")
    user = await db.scalar(select(User).where(User.id == user.id).with_for_update()
                           .execution_options(populate_existing=True))
    if user is None or user.merged_into_user_id is not None:
        raise HTTPException(status_code=409, detail="account_changed_retry")
    existing = await _find_stars_payment(db, body.telegram_charge_id)
    detail = "gift_refunded_to_balance" if body.is_gift else "payment_refunded_to_balance"
    if existing is not None:
        raise HTTPException(status_code=409, detail=detail if existing.status == "refunded" else "stars_charge_conflict")
    now = datetime.now(timezone.utc)
    payment = Payment(user_id=user.id, amount=refund_amount, currency="XTR", provider="telegram_stars",
                      external_id=body.telegram_charge_id, status="refunded",
                      payment_type="gift" if body.is_gift else "subscription",
                      confirmation_method="stars_refund", terminal_at=now, completed_at=now,
                      provider_amount=Decimal(body.stars_amount), provider_rub_amount=refund_amount)
    db.add(payment)
    balance_intents: list[int] = []
    try:
        await db.flush()
        balance_intents = await mutate_user_balance(db, user, delta=refund_amount)
        db.add(Payment(user_id=user.id, amount=refund_amount, currency="RUB", provider="stars_refund",
                       external_id=f"stars:{payment.id}", status="completed", payment_type="balance",
                       confirmation_method="stars_refund", completed_at=now))
        notification_type = "gift_refunded" if body.is_gift else "payment_refunded"
        await user_notify.add_notification(db, user, notification_type,
                                            message=f"Покупка недоступна. На баланс возвращено {refund_amount} ₽.")
        await db.commit()
    except IntegrityError:
        await db.rollback()
        existing = await _find_stars_payment(db, body.telegram_charge_id)
        if existing is None or existing.status != "refunded":
            raise HTTPException(status_code=409, detail="stars_charge_conflict")
    await dispatch_panel_intents(db, balance_intents)
    raise HTTPException(status_code=409, detail=detail)


async def _refund_pending_legacy_stars_purchase(db: AsyncSession, payment: Payment, body: StarsActivateRequest) -> None:
    from app.services import user_notify
    await lock_accounting(db)

    user = await db.scalar(select(User).where(User.id == payment.user_id).with_for_update()
                           .execution_options(populate_existing=True))
    current = await db.scalar(select(Payment).where(Payment.id == payment.id).with_for_update()
                              .execution_options(populate_existing=True))
    if user is None or current is None or current.user_id != user.id or user.merged_into_user_id is not None:
        raise HTTPException(status_code=409, detail="account_changed_retry")
    detail = "gift_refunded_to_balance" if current.payment_type == "gift" else "payment_refunded_to_balance"
    if current.status == "refunded":
        raise HTTPException(status_code=409, detail=detail)
    if current.status != "pending" or current.stars_request_key is not None:
        raise HTTPException(status_code=409, detail="stars_fulfillment_unavailable")
    if current.provider_amount is not None and Decimal(body.stars_amount) != Decimal(current.provider_amount):
        raise HTTPException(status_code=409, detail="stars_charge_conflict")
    if current.payment_type == "gift":
        amount = current.amount
        if amount is None or amount < 0:
            raise HTTPException(status_code=409, detail="stars_rate_reconciliation_required")
    else:
        rate = await db.get(LegacyStarsRate, 1)
        if rate is None or rate.rate_to_rub <= 0:
            raise HTTPException(status_code=409, detail="stars_rate_reconciliation_required")
        amount = (Decimal(body.stars_amount) * rate.rate_to_rub).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if amount > Decimal("9999999999.99"):
        raise HTTPException(status_code=409, detail="stars_rate_reconciliation_required")
    now = datetime.now(timezone.utc)
    current.status, current.terminal_at, current.completed_at = "refunded", now, now
    current.confirmation_method = "stars_refund"
    current.provider_amount, current.provider_rub_amount = Decimal(body.stars_amount), amount
    balance_intents = await mutate_user_balance(db, user, delta=amount)
    db.add(Payment(user_id=user.id, amount=amount, currency="RUB", provider="stars_refund",
                   external_id=f"stars:{current.id}", status="completed", payment_type="balance",
                   confirmation_method="stars_refund", completed_at=now))
    notification_type = "gift_refunded" if current.payment_type == "gift" else "payment_refunded"
    await user_notify.add_notification(db, user, notification_type,
                                       message=f"Покупка недоступна. На баланс возвращено {amount} ₽.")
    await db.commit()
    await dispatch_panel_intents(db, balance_intents)
    raise HTTPException(status_code=409, detail=detail)


@router.post("/stars/activate", response_model=UserRead, dependencies=[InternalAuth])
async def activate_stars(body: StarsActivateRequest, db: AsyncSession = DB):
    await _observe_stars_receipt(db, body)
    await _record_stars_receipt(db, body, "subscription")
    user = await user_service.get_user_by_telegram_id(db, body.telegram_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    existing = await _find_stars_payment(db, body.telegram_charge_id)
    if existing:
        if existing.user_id != user.id or existing.payment_type != ("gift" if body.is_gift else "subscription"):
            raise HTTPException(status_code=409, detail="stars_charge_conflict")
        if existing.status == "refunded":
            detail = "gift_refunded_to_balance" if existing.payment_type == "gift" else "payment_refunded_to_balance"
            raise HTTPException(status_code=409, detail=detail)
        if existing.status == "pending" and existing.stars_request_key is None:
            await _refund_pending_legacy_stars_purchase(db, existing, body)
        resumed = await _resume_legacy_stars_payment(db, existing, user)
        return await bot_user_read(db, resumed)

    # Legacy invoices do not preserve full plan terms, so refund their saved
    # value rather than issuing a gift or subscription on changed conditions.
    await _refund_unavailable_legacy_stars_purchase(db, user, body)


# ─── Heleket ─────────────────────────────────────────────────────────────────

class HeleketInvoiceRequest(BaseModel):
    telegram_id: int
    plan_id: int
    period_id: int | None = None
    currency: str = "USDT"
    device_addon_quantity: int = Field(default=0, ge=0)
    is_gift: bool = False


@router.post("/heleket/create", response_model=HeleketInvoiceResponse, dependencies=[InternalAuth])
async def create_heleket_invoice(body: HeleketInvoiceRequest, db: AsyncSession = DB):
    await require_provider_enabled(db, "heleket")
    method = await checkout.require_heleket_method(db)
    checkout.require_remnawave_online()

    option = checkout.require_heleket_option(method, body.currency)
    currency, networks = payment_methods_svc.heleket_invoice_target(method, option)
    _, markup_pct = payment_methods_svc.effective_min_markup(method, option)

    user, membership_override = await _prepare_subscription_purchase(db, body.telegram_id)
    plan, period = await _resolve_plan_period(
        db, user, body.plan_id, body.period_id, is_gift=body.is_gift
    )
    amount, discount_code, error_code, addon_target = await _price_subscription_purchase(
        db, user, plan, period, membership_override,
        device_addon_quantity=body.device_addon_quantity, is_gift=body.is_gift,
    )
    if error_code:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error_code)

    await check_payment_cooldown(db, user.id, "heleket")

    usd_fields = await compute_payment_usd_fields(db, "heleket", amount)
    payment = checkout.subscription_payment(
        user, plan, period, amount=amount, provider="heleket", currency=currency,
        payment_method=currency.lower(), promo_code=discount_code,
        device_addon_target=addon_target,
        device_addon_quantity=body.device_addon_quantity, gift=body.is_gift,
        **usd_fields,
    )
    result = await payment_invoice.create_heleket_invoice(
        db, payment, user=user, amount_rub=float(amount), currency=currency,
        markup_pct=float(markup_pct), networks=networks,
    )
    return heleket_invoice_response(payment, result, currency=currency, rub_amount=float(amount))


# ─── Platega ─────────────────────────────────────────────────────────────────

class PlategaInvoiceRequest(BaseModel):
    telegram_id: int
    plan_id: int
    period_id: int | None = None
    method_id: int = 2
    device_addon_quantity: int = Field(default=0, ge=0)
    is_gift: bool = False


@router.post("/platega/create", response_model=PlategaInvoiceResponse, dependencies=[InternalAuth])
async def create_platega_invoice(body: PlategaInvoiceRequest, db: AsyncSession = DB):
    await require_provider_enabled(db, "platega")
    method = await checkout.require_platega_method(db, body.method_id)
    checkout.require_remnawave_online()

    _, markup_pct = payment_methods_svc.effective_min_markup(method, None)

    user, membership_override = await _prepare_subscription_purchase(db, body.telegram_id)
    plan, period = await _resolve_plan_period(
        db, user, body.plan_id, body.period_id, is_gift=body.is_gift
    )
    amount, discount_code, error_code, addon_target = await _price_subscription_purchase(
        db, user, plan, period, membership_override,
        device_addon_quantity=body.device_addon_quantity, is_gift=body.is_gift,
    )
    if error_code:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error_code)

    await check_payment_cooldown(db, user.id, "platega")

    payment = checkout.subscription_payment(
        user, plan, period, amount=amount, provider="platega", currency="RUB",
        payment_method=platega_svc.METHOD_SLUGS.get(body.method_id, str(body.method_id)),
        promo_code=discount_code, device_addon_target=addon_target,
        device_addon_quantity=body.device_addon_quantity, gift=body.is_gift,
    )
    result = await payment_invoice.create_platega_invoice(
        db, payment, user=user, amount_rub=float(amount), method_id=body.method_id,
        invoice_type="subscription",
        tariff_name=localized_plan_name(plan, resolve_language(None, user)),
        markup_pct=float(markup_pct),
    )
    return platega_invoice_response(payment, result)


# ─── Balance ─────────────────────────────────────────────────────────────────

class BalancePurchaseRequest(BaseModel):
    telegram_id: int
    plan_id: int
    period_id: int | None = None
    device_addon_quantity: int = Field(default=0, ge=0)
    is_gift: bool = False


@router.post("/balance/purchase", response_model=UserRead, dependencies=[InternalAuth])
async def purchase_balance(body: BalancePurchaseRequest, db: AsyncSession = DB):
    checkout.require_remnawave_online()

    user, membership_override = await _prepare_subscription_purchase(db, body.telegram_id)
    plan, period = await _resolve_plan_period(
        db, user, body.plan_id, body.period_id, is_gift=body.is_gift
    )
    amount, discount_code, error_code, addon_target = await _price_subscription_purchase(
        db, user, plan, period, membership_override,
        device_addon_quantity=body.device_addon_quantity, is_gift=body.is_gift,
    )
    if error_code:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error_code)

    if body.is_gift:
        if period is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="gift_period_required"
            )
        await gifts.purchase_gift_from_balance(
            db, user, plan, period, amount=amount, promo_code=discount_code,
            device_addon_quantity=body.device_addon_quantity,
        )
        return await bot_user_read(db, user)

    return await bot_user_read(db, await checkout.purchase_from_balance(
        db, user, plan, period, amount=amount, promo_code=discount_code,
        device_addon_target=addon_target,
        device_addon_quantity=body.device_addon_quantity,
    ))


# ─── Device add-on ──────────────────────────────────────────────────────────

class DeviceAddonPurchaseRequest(BaseModel):
    telegram_id: int
    quantity: int = 1


class DeviceAddonPurchaseResponse(BaseModel):
    status: str
    price: Decimal
    required_topup: Decimal | None = None
    devices_total: int | None = None
    balance: Decimal


@router.post("/device-addon/purchase", response_model=DeviceAddonPurchaseResponse, dependencies=[InternalAuth])
async def purchase_device_addon(body: DeviceAddonPurchaseRequest, db: AsyncSession = DB):
    if body.quantity < 1 or body.quantity > 20:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid_quantity")
    checkout.require_remnawave_online()

    user = await _get_user_locked(db, body.telegram_id)
    plan = await checkout.require_current_plan(db, user)

    try:
        success, reason, price = await user_service.apply_device_addon(db, user, plan, body.quantity)
    except RemnawaveSquadNotFound:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="plan_unavailable")

    if not success:
        if reason == "insufficient_balance":
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail={"code": reason, "price": str(price), "required_topup": str(price - user.balance)},
            )
        if reason == "device_addon_unavailable":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=reason)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=reason)

    return DeviceAddonPurchaseResponse(
        status="ok",
        price=price,
        devices_total=user_service.compute_remnawave_fields(plan, user)["hwid_device_limit"],
        balance=user.balance,
    )


class DeviceAddonQuoteRequest(BaseModel):
    telegram_id: int
    quantity: int = 1


class DeviceAddonQuoteResponse(BaseModel):
    price: Decimal
    error_code: str | None = None


@router.post("/device-addon/quote", response_model=DeviceAddonQuoteResponse, dependencies=[InternalAuth])
async def quote_device_addon(body: DeviceAddonQuoteRequest, db: AsyncSession = DB):
    user_result = await db.execute(select(User).where(User.telegram_id == body.telegram_id))
    user = user_result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    plan = await checkout.require_current_plan(db, user)

    price, error_code = user_service.price_device_addon_increase(plan, user, body.quantity)
    return DeviceAddonQuoteResponse(price=price, error_code=error_code)


class DeviceAddonDecreaseRequest(BaseModel):
    telegram_id: int
    target_count: int


class DeviceAddonDecreaseResponse(BaseModel):
    status: str
    current_count: int
    pending_target: int | None
    effective_from: str = "next_renewal"


@router.post("/device-addon/decrease", response_model=DeviceAddonDecreaseResponse, dependencies=[InternalAuth])
async def decrease_device_addon(body: DeviceAddonDecreaseRequest, db: AsyncSession = DB):
    user = await _get_user_locked(db, body.telegram_id)
    now = datetime.now(timezone.utc)
    current_count = device_addon.active_addon_count(user, now)
    success, reason = user_service.schedule_device_addon_decrease(user, body.target_count)
    if not success:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=reason)
    await db.commit()
    return DeviceAddonDecreaseResponse(
        status="ok", current_count=current_count, pending_target=user.device_addon_pending_count,
    )


# ─── Heleket Topup ───────────────────────────────────────────────────────────

class HeleketTopupRequest(BaseModel):
    telegram_id: int
    amount_rub: float = Field(gt=0, allow_inf_nan=False)
    currency: str = "USDT"


@router.post("/heleket/topup", response_model=HeleketInvoiceResponse, dependencies=[InternalAuth])
async def create_heleket_topup(body: HeleketTopupRequest, db: AsyncSession = DB):
    await require_provider_enabled(db, "heleket")
    method = await checkout.require_heleket_method(db)

    option = checkout.require_heleket_option(method, body.currency)
    currency, networks = payment_methods_svc.heleket_invoice_target(method, option)

    _, markup_pct = payment_methods_svc.effective_min_markup(method, option)
    await checkout.require_topup_within_maximum(db, body.amount_rub)

    user = await _get_user_locked(db, body.telegram_id)

    await check_payment_cooldown(db, user.id, "heleket", "balance")

    rub_amount = round(body.amount_rub, 2)
    usd_fields = await compute_payment_usd_fields(db, "heleket", Decimal(str(rub_amount)))
    payment = checkout.topup_payment(
        user, amount=Decimal(str(rub_amount)), provider="heleket", currency=currency,
        payment_method=currency.lower(), **usd_fields,
    )
    result = await payment_invoice.create_heleket_invoice(
        db, payment, user=user, amount_rub=rub_amount, currency=currency,
        markup_pct=float(markup_pct), networks=networks,
    )
    return heleket_invoice_response(payment, result, currency=currency, rub_amount=rub_amount)


# ─── Platega Topup ───────────────────────────────────────────────────────────

class PlategaTopupRequest(BaseModel):
    telegram_id: int
    amount_rub: float = Field(gt=0, allow_inf_nan=False)
    method_id: int = 2


@router.post("/platega/topup", response_model=PlategaInvoiceResponse, dependencies=[InternalAuth])
async def create_platega_topup(body: PlategaTopupRequest, db: AsyncSession = DB):
    await require_provider_enabled(db, "platega")
    method = await checkout.require_platega_method(db, body.method_id)

    _, markup_pct = payment_methods_svc.effective_min_markup(method, None)
    await checkout.require_topup_within_maximum(db, body.amount_rub)

    user = await _get_user_locked(db, body.telegram_id)

    await check_payment_cooldown(db, user.id, "platega", "balance")

    rub_amount = round(body.amount_rub, 2)
    payment = checkout.topup_payment(
        user, amount=Decimal(str(rub_amount)), provider="platega", currency="RUB",
        payment_method=platega_svc.METHOD_SLUGS.get(body.method_id, str(body.method_id)),
    )
    result = await payment_invoice.create_platega_invoice(
        db, payment, user=user, amount_rub=rub_amount, method_id=body.method_id,
        invoice_type="topup", tariff_name=None, markup_pct=float(markup_pct),
    )
    return platega_invoice_response(payment, result)


# ─── Moxin ────────────────────────────────────────────────────────────────

class MoxinInvoiceRequest(BaseModel):
    telegram_id: int
    plan_id: int = Field(gt=0)
    period_id: int | None = Field(default=None, gt=0)
    method_key: Literal["sbp", "crypto"] = "sbp"
    device_addon_quantity: int = Field(default=0, ge=0)
    is_gift: bool = False


class MoxinBotTopupRequest(BaseModel):
    telegram_id: int
    amount_rub: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    method_key: Literal["sbp", "crypto"] = "sbp"


@router.post("/moxin/create", response_model=MoxinInvoiceResponse, dependencies=[InternalAuth])
async def create_moxin_invoice(body: MoxinInvoiceRequest, db: AsyncSession = DB):
    await require_provider_enabled(db, "moxin")
    method = await checkout.require_moxin_method(db, body.method_key, scope="bot")
    checkout.require_remnawave_online("remnawave_unavailable")
    user, membership_override = await _prepare_subscription_purchase(db, body.telegram_id)
    plan, period = await _resolve_plan_period(
        db, user, body.plan_id, body.period_id, is_gift=body.is_gift
    )
    amount, discount_code, error_code, addon_target = await _price_subscription_purchase(
        db, user, plan, period, membership_override,
        device_addon_quantity=body.device_addon_quantity, is_gift=body.is_gift,
    )
    if error_code:
        raise HTTPException(status_code=400, detail=error_code)
    await check_payment_cooldown(db, user.id, "moxin")
    payment = checkout.subscription_payment(
        user, plan, period, amount=amount, provider="moxin", currency="RUB",
        payment_method=body.method_key, promo_code=discount_code, device_addon_target=addon_target,
        device_addon_quantity=body.device_addon_quantity, gift=body.is_gift,
    )
    result = await payment_invoice.create_moxin_invoice(
        db, payment, user=user, amount_rub=amount, method_key=body.method_key,
        invoice_type="subscription", markup_pct=method.markup_percent,
    )
    return moxin_invoice_response(payment, result)


@router.post("/moxin/topup", response_model=MoxinInvoiceResponse, dependencies=[InternalAuth])
async def create_moxin_topup(body: MoxinBotTopupRequest, db: AsyncSession = DB):
    await require_provider_enabled(db, "moxin")
    method = await checkout.require_moxin_method(db, body.method_key, scope="bot")
    await checkout.require_topup_within_maximum(db, body.amount_rub)
    user = await _get_user_locked(db, body.telegram_id)
    await check_payment_cooldown(db, user.id, "moxin", "balance")
    payment = checkout.topup_payment(
        user, amount=body.amount_rub, provider="moxin", currency="RUB", payment_method=body.method_key,
    )
    result = await payment_invoice.create_moxin_invoice(
        db, payment, user=user, amount_rub=body.amount_rub, method_key=body.method_key,
        invoice_type="topup", markup_pct=method.markup_percent,
    )
    return moxin_invoice_response(payment, result)


# ─── Manual payment check ────────────────────────────────────────────────────

@router.post("/{provider}/check/{payment_id}", response_model=PaymentCheckResponse, dependencies=[InternalAuth])
async def check_payment(provider: str, payment_id: int, telegram_id: int, db: AsyncSession = DB):
    if provider not in ("heleket", "platega", "moxin", "cispay", "anore", "rollypay"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported provider")

    result = await db.execute(
        select(Payment, User)
        .join(User, Payment.user_id == User.id)
        .where(
            Payment.id == payment_id,
            Payment.provider == provider,
            User.telegram_id == telegram_id,
        )
    )
    owner_payment = result.one_or_none()
    if not owner_payment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment not found")
    payment, owner = owner_payment
    await reject_banned_user(db, owner)

    checked = await payment_invoice.check_payment_status(db, payment)
    return PaymentCheckResponse(**asdict(checked))
