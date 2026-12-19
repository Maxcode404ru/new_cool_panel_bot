"""Refund legacy unactivated gifts whose paid terms no longer exist."""

import logging
from datetime import datetime, timezone

from sqlalchemy import and_, or_, select

from app.models import GiftCode, Payment, User
from app.services import user_notify
from app.services.refund_observation_lock import has_refund_observation, lock_refund_observation
from app.services.status_observations import has_conflicting_status_observation

logger = logging.getLogger(__name__)


async def _refund_orphan(db, gift_id: int) -> bool:
    from app.services.subscription_segments import lock_accounting
    from app.services.subscription_state import dispatch_panel_intents, mutate_user_balance
    await lock_accounting(db)
    # Account merge and chargeback lock the canonical buyer before payments.
    # Discover the owner without locks, then validate it after acquiring them.
    identity = (await db.execute(select(GiftCode.payment_id, Payment.user_id, Payment.provider,
                                        Payment.external_id, Payment.provider_order_id).join(
        Payment, Payment.id == GiftCode.payment_id,
    ).where(GiftCode.id == gift_id))).one_or_none()
    if identity is None or identity.user_id is None:
        return False
    await lock_refund_observation(db, identity.provider, identity.external_id)
    buyer = await db.scalar(select(User).where(User.id == identity.user_id).with_for_update()
                            .execution_options(populate_existing=True))
    payment = await db.scalar(select(Payment).where(Payment.id == identity.payment_id).with_for_update()
                              .execution_options(populate_existing=True))
    gift = await db.scalar(select(GiftCode).where(GiftCode.id == gift_id).with_for_update()
                           .execution_options(populate_existing=True))
    if (buyer is None or buyer.merged_into_user_id is not None or payment is None
            or payment.user_id != buyer.id or gift is None or gift.payment_id != payment.id or gift.status != "available"
            or (payment.provider, payment.external_id, payment.provider_order_id)
               != (identity.provider, identity.external_id, identity.provider_order_id)
            or not (gift.plan_id is None or (gift.plan_period_id is None and gift.purchased_duration_days is None))
            or payment.payment_type != "gift" or payment.status != "completed"
            or payment.provider_dispute_status is not None or payment.status_check_requested_at is not None
            or payment.amount is None or not payment.amount.is_finite() or payment.amount < 0):
        return False
    if await has_refund_observation(db, payment) or await has_conflicting_status_observation(db, payment):
        return False
    buyer_id = gift.purchaser_user_id
    seen = set()
    purchaser = None
    while buyer_id is not None and buyer_id not in seen and len(seen) < 20:
        seen.add(buyer_id)
        purchaser = await db.scalar(select(User).where(User.id == buyer_id).execution_options(populate_existing=True))
        if purchaser is None or purchaser.merged_into_user_id is None:
            break
        buyer_id = purchaser.merged_into_user_id
    if purchaser is None or purchaser.merged_into_user_id is not None or purchaser.id != buyer.id:
        return False
    balance_intents = await mutate_user_balance(db, buyer, delta=payment.amount)
    gift.status = "revoked"
    db.add(Payment(user_id=buyer.id, amount=payment.amount, currency="RUB", provider="gift_refund",
                   payment_type="balance", status="completed", confirmation_method="gift_refund",
                   external_id=f"gift:{gift.id}", completed_at=datetime.now(timezone.utc)))
    await user_notify.add_notification(db, buyer, "gift_refunded",
                                       message=f"Неактивированный подарок отменён. На баланс возвращено {payment.amount} ₽.")
    await db.commit()
    await dispatch_panel_intents(db, balance_intents)
    return True


async def refund_legacy_orphan_gifts(session_factory) -> None:
    cursor = 0
    while True:
        async with session_factory() as db:
            ids = (await db.scalars(select(GiftCode.id).where(
                GiftCode.id > cursor, GiftCode.status == "available",
                or_(GiftCode.plan_id.is_(None), and_(GiftCode.plan_period_id.is_(None),
                                                      GiftCode.purchased_duration_days.is_(None))),
            ).order_by(GiftCode.id).limit(100))).all()
        if not ids:
            return
        for gift_id in ids:
            cursor = gift_id
            async with session_factory() as db:
                try:
                    if not await _refund_orphan(db, gift_id):
                        await db.rollback()
                        logger.warning("Legacy gift %s requires manual reconciliation", gift_id)
                except Exception:
                    await db.rollback()
                    logger.exception("Legacy gift %s refund reconciliation failed", gift_id)
