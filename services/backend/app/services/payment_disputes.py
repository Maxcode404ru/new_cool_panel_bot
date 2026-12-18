import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionFactory
from app.models import GiftCode, GiftRefundHold, Payment, User
from app.models.gift import GIFT_STATUS_REVIEW, GIFT_STATUS_REVOKED
from app.services import notify, user_notify
from app.services import platega as platega_svc
from app.services import cispay as cispay_svc
from app.services import rollypay as rollypay_svc
from app.services.user import subscription_freeze
from app.services.subscription_segments import lock_accounting
from app.services.subscription_state import (
    dispatch_panel_intents,
    finish_buyer_hold_transition,
    prepare_buyer_hold_transition,
)

logger = logging.getLogger(__name__)

DISPUTE_CLAIMED_STATUSES = frozenset({platega_svc.DISPUTED_STATUS, platega_svc.CHARGEBACKED_STATUS})
_SETTLED_PROVIDERS = ("platega", "cispay", "rollypay")


def needs_settled_check(payment: Payment, claimed_status: object) -> bool:
    if payment.provider not in _SETTLED_PROVIDERS or payment.status != "completed":
        return False
    if not isinstance(claimed_status, str):
        return False
    if payment.provider == "cispay":
        return claimed_status == "REFUNDED"
    if payment.provider == "rollypay":
        return claimed_status in rollypay_svc.REFUND_STATUSES
    if claimed_status in DISPUTE_CLAIMED_STATUSES:
        return True
    return claimed_status == platega_svc.SUCCESS_STATUS and payment.provider_dispute_status is not None


async def _notify_admins(
    stage: str, payment: Payment, user: User | None, *, subscription_frozen: bool = False
) -> None:
    try:
        await notify.notify_payment_dispute(
            stage,
            name=f"{user.first_name or ''} {user.last_name or ''}".strip() if user else None,
            username=user.username if user else None,
            telegram_id=user.telegram_id if user else None,
            payment_id=payment.id,
            provider=payment.provider,
            amount=payment.amount,
            balance_after=user.balance if user else None,
            subscription_frozen=subscription_frozen,
        )
    except Exception as exc:
        logger.warning("Failed to send the payment dispute notification for %s: %s", payment.id, exc)


async def _reverse_chargeback(
    db: AsyncSession,
    payment: Payment,
    *,
    provider_status: str = platega_svc.CHARGEBACKED_STATUS,
) -> str:
    await lock_accounting(db)
    now = datetime.now(timezone.utc)
    payment_id, amount = payment.id, payment.amount
    user = None
    hold_before = None
    if payment.user_id is not None:
        user = await db.scalar(
            select(User).where(User.id == payment.user_id).with_for_update().execution_options(populate_existing=True)
        )
        if user is not None:
            hold_before = await prepare_buyer_hold_transition(db, user.id, now)
    payment.status = "refunded"
    payment.provider_dispute_status = provider_status
    payment.provider_dispute_at = now
    payment.status_check_requested_at = None
    if user is not None:
        user.balance = user.balance - amount
    gift_payment_ids = {payment.id}
    if payment.pending_purchase_result_payment_id is not None:
        gift_payment_ids.add(payment.pending_purchase_result_payment_id)
    gifts = (await db.execute(
        select(GiftCode)
        .where(GiftCode.payment_id.in_(list(gift_payment_ids)))
        .with_for_update()
        .execution_options(populate_existing=True)
    )).scalars().all()
    for gift in gifts:
        direct_gift = gift.payment_id == payment.id and payment.payment_type == "gift"
        child = await db.get(Payment, gift.payment_id) if gift.payment_id != payment.id else None
        shortfall_gift = bool(
            payment.pending_purchase_is_gift and child is not None
            and child.id == payment.pending_purchase_result_payment_id
            and child.provider == "balance" and child.payment_type == "gift" and child.status == "completed"
            and child.user_id == payment.user_id
        )
        if not (direct_gift or shortfall_gift):
            logger.error("Refund of payment %s has an unverified gift association %s", payment.id, gift.id)
            gift.status = GIFT_STATUS_REVIEW
            continue
        if gift.activated_by_user_id is not None:
            await db.execute(pg_insert(GiftRefundHold).values(gift_id=gift.id, payment_id=payment.id)
                             .on_conflict_do_nothing(index_elements=["gift_id", "payment_id"]))
        if gift.status != GIFT_STATUS_REVOKED:
            gift.status = GIFT_STATUS_REVOKED
            logger.warning(
                "Gift %s was revoked after refund/chargeback of payment %s",
                gift.id, payment_id,
            )
    await db.flush()
    panel_intents = []
    if user is not None:
        panel_intents = await finish_buyer_hold_transition(db, user.id, hold_before, now=now)
    await db.commit()
    await dispatch_panel_intents(db, panel_intents)
    logger.warning(
        "Payment %s (%s) was refunded by the provider: status=%s debited=%s user=%s",
        payment_id, payment.provider, provider_status, amount, payment.user_id,
    )

    frozen = False
    if user is not None:
        outcome = await subscription_freeze.enforce_balance_hold(db, user.id)
        await db.refresh(user)
        frozen = outcome == subscription_freeze.FROZEN or subscription_freeze.is_frozen(user)
        try:
            await user_notify.notify_payment_refunded(user, amount, frozen)
        except Exception as exc:
            logger.warning("Failed to send the refund message to user %s: %s", user.id, exc)
    stage = (
        "refunded"
        if payment.provider == "cispay" or provider_status in ("refunded", "REFUNDED")
        else "chargebacked"
    )
    await _notify_admins(stage, payment, user, subscription_frozen=frozen)
    return "refunded"


async def _record_dispute(db: AsyncSession, payment: Payment) -> str:
    if payment.provider_dispute_status == platega_svc.DISPUTED_STATUS:
        payment.status_check_requested_at = None
        await db.commit()
        return payment.status
    payment.provider_dispute_status = platega_svc.DISPUTED_STATUS
    payment.provider_dispute_at = datetime.now(timezone.utc)
    payment.status_check_requested_at = None
    user = await db.get(User, payment.user_id) if payment.user_id is not None else None
    await db.commit()
    logger.warning("Payment %s (%s) is disputed by the provider", payment.id, payment.provider)
    await _notify_admins("disputed", payment, user)
    return payment.status


async def _record_dispute_resolved(db: AsyncSession, payment: Payment) -> str:
    payment.provider_dispute_status = None
    payment.provider_dispute_at = datetime.now(timezone.utc)
    payment.status_check_requested_at = None
    user = await db.get(User, payment.user_id) if payment.user_id is not None else None
    await db.commit()
    logger.info("Dispute of payment %s (%s) was resolved in favour of the merchant", payment.id, payment.provider)
    await _notify_admins("resolved", payment, user)
    return payment.status


async def _apply_settled_status(db: AsyncSession, payment: Payment, provider_status: str) -> str:
    await lock_accounting(db)
    if payment.provider == "cispay":
        if provider_status == "REFUNDED":
            return await _reverse_chargeback(db, payment, provider_status=provider_status)
        payment.status_check_requested_at = None
        await db.commit()
        return payment.status
    if payment.provider == "rollypay":
        if provider_status in rollypay_svc.REFUND_STATUSES:
            return await _reverse_chargeback(db, payment, provider_status=provider_status)
        if provider_status != rollypay_svc.SUCCESS_STATUS:
            logger.warning(
                "Unexpected provider status %s for settled payment %s (%s); no action taken",
                provider_status or "unknown", payment.id, payment.provider,
            )
        payment.status_check_requested_at = None
        await db.commit()
        return payment.status
    if provider_status == platega_svc.CHARGEBACKED_STATUS:
        return await _reverse_chargeback(db, payment)
    if provider_status == platega_svc.DISPUTED_STATUS:
        return await _record_dispute(db, payment)
    if provider_status == platega_svc.SUCCESS_STATUS and payment.provider_dispute_status is not None:
        return await _record_dispute_resolved(db, payment)
    if provider_status != platega_svc.SUCCESS_STATUS:
        logger.warning(
            "Unexpected provider status %s for settled payment %s (%s); no action taken",
            provider_status or "unknown", payment.id, payment.provider,
        )
    payment.status_check_requested_at = None
    await db.commit()
    return payment.status


async def _lock_payment_with_owner(db: AsyncSession, payment_id: int) -> tuple[Payment | None, bool]:
    owner = (await db.execute(select(Payment.user_id).where(Payment.id == payment_id))).one_or_none()
    if owner is None:
        return None, True
    if owner.user_id is not None:
        await db.scalar(select(User.id).where(User.id == owner.user_id).with_for_update())
    payment = await db.scalar(select(Payment).where(Payment.id == payment_id).with_for_update()
                              .execution_options(populate_existing=True))
    return payment, payment is None or payment.user_id == owner.user_id


async def check_settled_payment(payment_id: int) -> str:
    async with AsyncSessionFactory() as db:
        await lock_accounting(db)
        payment, owner_valid = await _lock_payment_with_owner(db, payment_id)
        if not owner_valid:
            return "processing"
        if payment is None:
            return "not_found"
        if payment.provider not in _SETTLED_PROVIDERS or payment.status != "completed":
            return payment.status
        if payment.status_check_requested_at is None:
            return payment.status
        requested_at = payment.status_check_requested_at
        external_id = payment.external_id
        platega_order_id = payment.provider_order_id
        platega_amount = payment.provider_amount
        provider = payment.provider
        if not external_id:
            payment.status_check_requested_at = None
            await db.commit()
            return payment.status
        if payment.provider == "cispay":
            expected = cispay_svc.expected_payment(payment)
            try:
                credentials = await cispay_svc.get_credentials(db)
            except cispay_svc.CisPayError as exc:
                logger.warning("cisPay refund check cannot load credentials for payment %s: %s", payment_id, exc)
                return "error"
        if payment.provider == "rollypay":
            expected = rollypay_svc.expected_payment(payment)
            try:
                credentials = await rollypay_svc.get_credentials(db)
            except rollypay_svc.RollyPayError as exc:
                logger.warning("RollyPay refund check cannot load credentials for payment %s: %s", payment_id, exc)
                return "error"
        await db.commit()

    try:
        if payment.provider == "cispay":
            provider_status = await cispay_svc.get_payment_status(credentials, expected)
        elif payment.provider == "rollypay":
            provider_status = await rollypay_svc.get_payment_status(credentials, expected)
        else:
            info = await platega_svc.get_transaction_status(external_id)
            provider_status = platega_svc.verified_status(info, external_id, platega_order_id, platega_amount)
    except Exception as exc:
        logger.warning(
            "Settled payment status check failed for payment %s: %s; the check stays queued", payment_id, exc,
        )
        async with AsyncSessionFactory() as db:
            payment = await db.scalar(select(Payment).where(Payment.id == payment_id).with_for_update())
            if payment is not None:
                payment.last_checked_at = datetime.now(timezone.utc)
                payment.check_count += 1
            await db.commit()
        return "error"

    async with AsyncSessionFactory() as db:
        await lock_accounting(db)
        payment, owner_valid = await _lock_payment_with_owner(db, payment_id)
        if not owner_valid:
            return "processing"
        if payment is None or payment.status != "completed" or payment.status_check_requested_at is None:
            return payment.status if payment is not None else "not_found"
        if (payment.provider, payment.external_id, payment.provider_order_id, payment.provider_amount) != (
                provider, external_id, platega_order_id, platega_amount):
            return "processing"
        if payment.status_check_requested_at != requested_at:
            # A newer signed dispute/refund event arrived during the lookup.
            # Do not let an older result clear it or reverse the wrong state.
            return "processing"
        payment.last_checked_at = datetime.now(timezone.utc)
        payment.check_count += 1
        return await _apply_settled_status(db, payment, provider_status)
