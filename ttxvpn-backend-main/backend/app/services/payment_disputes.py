import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionFactory
from app.models import Payment, User
from app.services import notify, user_notify
from app.services import platega as platega_svc
from app.services import cispay as cispay_svc
from app.services.user import subscription_freeze

logger = logging.getLogger(__name__)

DISPUTE_CLAIMED_STATUSES = frozenset({platega_svc.DISPUTED_STATUS, platega_svc.CHARGEBACKED_STATUS})
_SETTLED_PROVIDERS = ("platega", "cispay")


def needs_settled_check(payment: Payment, claimed_status: object) -> bool:
    if payment.provider not in _SETTLED_PROVIDERS or payment.status != "completed":
        return False
    if not isinstance(claimed_status, str):
        return False
    if payment.provider == "cispay":
        return claimed_status == "REFUNDED"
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
    now = datetime.now(timezone.utc)
    payment_id, amount = payment.id, payment.amount
    user = None
    if payment.user_id is not None:
        user = await db.scalar(
            select(User).where(User.id == payment.user_id).with_for_update().execution_options(populate_existing=True)
        )
    payment.status = "refunded"
    payment.provider_dispute_status = provider_status
    payment.provider_dispute_at = now
    payment.status_check_requested_at = None
    if user is not None:
        user.balance = user.balance - amount
    await db.commit()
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
    stage = "refunded" if payment.provider == "cispay" else "chargebacked"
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
    if payment.provider == "cispay":
        if provider_status == "REFUNDED":
            return await _reverse_chargeback(db, payment, provider_status=provider_status)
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


async def check_settled_payment(payment_id: int) -> str:
    async with AsyncSessionFactory() as db:
        payment = await db.scalar(select(Payment).where(Payment.id == payment_id).with_for_update())
        if payment is None:
            return "not_found"
        if payment.provider not in _SETTLED_PROVIDERS or payment.status != "completed":
            return payment.status
        if payment.status_check_requested_at is None:
            return payment.status
        external_id = payment.external_id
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
        await db.commit()

    try:
        if payment.provider == "cispay":
            provider_status = await cispay_svc.get_payment_status(credentials, expected)
        else:
            info = await platega_svc.get_transaction_status(external_id)
            provider_status = info.get("status") or ""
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
        payment = await db.scalar(select(Payment).where(Payment.id == payment_id).with_for_update())
        if payment is None or payment.status != "completed" or payment.status_check_requested_at is None:
            return payment.status if payment is not None else "not_found"
        payment.last_checked_at = datetime.now(timezone.utc)
        payment.check_count += 1
        return await _apply_settled_status(db, payment, provider_status)
