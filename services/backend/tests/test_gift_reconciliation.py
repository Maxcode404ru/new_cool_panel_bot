import asyncio
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models import GiftCode, InvoiceCallback, Notification, Payment
from app.services.gift_reconciliation import _refund_orphan


async def test_orphaned_gift_refund_is_atomic_and_once_across_workers(db, make_user):
    buyer = await make_user(balance=Decimal("20"))
    payment = Payment(user_id=buyer.id, amount=Decimal("100"), currency="RUB", provider="balance",
                      payment_type="gift", status="completed")
    db.add(payment)
    await db.flush()
    gift = GiftCode(code="GIFT-ORPHAN-TEST", payment_id=payment.id, purchaser_user_id=buyer.id, status="available")
    db.add(gift)
    await db.commit()
    gift_id = gift.id
    factory = async_sessionmaker(db.bind, expire_on_commit=False)

    async def run():
        async with factory() as session:
            result = await _refund_orphan(session, gift_id)
            if not result:
                await session.rollback()
            return result

    assert sorted(await asyncio.gather(run(), run())) == [False, True]
    await db.refresh(buyer)
    await db.refresh(gift)
    assert buyer.balance == Decimal("120") and gift.status == "revoked"
    assert len((await db.scalars(select(Payment).where(Payment.provider == "gift_refund"))).all()) == 1
    assert len((await db.scalars(select(Notification).where(Notification.type == "gift_refunded"))).all()) == 1


@pytest.mark.parametrize("payment_status,dispute", [("pending", None), ("refunded", None), ("completed", "DISPUTED")])
async def test_orphan_refund_requires_uncontested_completed_purchase(db, make_user, payment_status, dispute):
    buyer = await make_user(balance=Decimal("20"))
    payment = Payment(user_id=buyer.id, amount=Decimal("100"), currency="RUB", provider="platega",
                      payment_type="gift", status=payment_status, provider_dispute_status=dispute)
    db.add(payment)
    await db.flush()
    gift = GiftCode(code="GIFT-ORPHAN-TEST", payment_id=payment.id, purchaser_user_id=buyer.id, status="available")
    db.add(gift)
    await db.commit()
    assert not await _refund_orphan(db, gift.id)
    await db.rollback()
    await db.refresh(buyer)
    await db.refresh(gift)
    assert buyer.balance == Decimal("20") and gift.status == "available"


async def test_orphan_refund_follows_account_merge(db, make_user):
    original = await make_user(balance=Decimal("0"))
    buyer = await make_user(balance=Decimal("20"))
    original.merged_into_user_id = buyer.id
    payment = Payment(user_id=buyer.id, amount=Decimal("100"), currency="RUB", provider="balance",
                      payment_type="gift", status="completed")
    db.add(payment)
    await db.flush()
    gift = GiftCode(code="GIFT-MERGED", payment_id=payment.id, purchaser_user_id=original.id, status="available")
    db.add(gift)
    await db.commit()
    assert await _refund_orphan(db, gift.id)
    await db.refresh(buyer)
    await db.refresh(original)
    assert buyer.balance == Decimal("120") and original.balance == Decimal("0")


@pytest.mark.parametrize("provider,order_id", [("2328pay", "order-1"), ("heleket", "tx-1"), ("heleket", None)])
async def test_orphan_refund_waits_for_recorded_provider_refund_report(db, make_user, provider, order_id):
    buyer = await make_user(balance=Decimal("20"))
    payment = Payment(user_id=buyer.id, amount=Decimal("100"), currency="RUB", provider=provider,
                      payment_type="gift", status="completed", external_id="tx-1", provider_order_id=order_id)
    db.add(payment)
    await db.flush()
    gift = GiftCode(code="GIFT-REFUND-REPORT", payment_id=payment.id, purchaser_user_id=buyer.id, status="available")
    db.add_all([gift, InvoiceCallback(provider=provider, external_id="tx-1", fingerprint="a" * 64,
                                     payload={"event_type": "refund_report", "order_id": "tx-1" if provider == "heleket" else "order-1"})])
    await db.commit()
    assert not await _refund_orphan(db, gift.id)
    await db.rollback()
    await db.refresh(buyer)
    assert buyer.balance == Decimal("20")


@pytest.mark.parametrize("provider,reported_status,blocked", [
    ("2328pay", "cancel", True), ("heleket", "cancel", True),
    ("2328pay", "paid", False), ("heleket", "paid", False),
])
async def test_orphan_refund_respects_recorded_provider_status(db, make_user, provider, reported_status, blocked):
    buyer = await make_user(balance=Decimal("20"))
    order_id = "tx-1" if provider == "heleket" else "order-1"
    payment = Payment(user_id=buyer.id, amount=Decimal("100"), currency="RUB", provider=provider,
                      payment_type="gift", status="completed", external_id="tx-1", provider_order_id=order_id)
    db.add(payment)
    await db.flush()
    gift = GiftCode(code="GIFT-STATUS-REPORT", payment_id=payment.id, purchaser_user_id=buyer.id, status="available")
    db.add_all([gift, InvoiceCallback(provider=provider, external_id="tx-1", fingerprint="e" * 64,
                                     payload={"event_type": "status_report", "order_id": order_id,
                                              "claimed_status": reported_status})])
    await db.commit()
    assert await _refund_orphan(db, gift.id) is not blocked
