import pytest
from datetime import datetime, timedelta, timezone
import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models import GiftCode, GiftRefundHold, Payment, SubscriptionSegment, SubscriptionSegmentGift

from app.services.subscription_segments import (
    TermSegment, bootstrap_legacy_term, lock_balance_gift_holds, lock_refunded_gift_holds, settle_term, settle_tracked_term,
)


def test_personal_time_runs_before_a_held_gift_and_gift_time_is_preserved():
    personal = TermSegment(10)
    gift = TermSegment(20, frozenset({7}))
    initial = (personal, gift)
    assert settle_term(initial, 6, frozenset({7})).remaining == (TermSegment(4), gift)
    paused = settle_term(initial, 25, frozenset({7}))
    assert paused.gift_paused and paused.remaining == (gift,)
    resumed = settle_term(paused.remaining, 5, frozenset())
    assert not resumed.gift_paused and resumed.remaining == (TermSegment(15, frozenset({7})),)


def test_only_the_affected_gift_is_paused_after_prior_gift_finishes():
    segments = (TermSegment(5, frozenset({1})), TermSegment(8, frozenset({2})), TermSegment(4))
    result = settle_term(segments, 20, frozenset({2}))
    assert result.gift_paused and result.remaining == segments[1:]
    assert result.unused_elapsed == 0


def test_elapsed_after_all_terms_is_not_counted_as_a_future_grant():
    result = settle_term((TermSegment(3), TermSegment(5, frozenset({4}))), 12, frozenset())
    assert result.remaining == () and not result.gift_paused and result.unused_elapsed == 4


def test_indeterminate_legacy_segment_remains_held_while_any_related_gift_is_held():
    legacy = TermSegment(60, frozenset({1, 2}))
    assert settle_term((legacy,), 20, frozenset({2})).remaining == (legacy,)
    assert settle_term((legacy,), 20, frozenset({2})).gift_paused
    assert settle_term((legacy,), 20, frozenset()).remaining == (TermSegment(40, legacy.gift_ids),)


def test_segment_validation_rejects_negative_time():
    with pytest.raises(ValueError):
        TermSegment(0)
    with pytest.raises(ValueError):
        settle_term((TermSegment(1),), -1, frozenset())


async def test_bootstrap_legacy_term_is_idempotent_with_concurrent_workers(db, make_user):
    now = datetime.now(timezone.utc)
    user = await make_user(subscription_status="active", subscription_expires_at=now + timedelta(seconds=120))
    db.add_all([
        GiftCode(code="GIFT-LEGACYONE", status="activated", activated_by_user_id=user.id, activated_at=now),
        GiftCode(code="GIFT-LEGACYTWO", status="revoked", activated_by_user_id=user.id, activated_at=None),
    ])
    await db.commit()
    factory = async_sessionmaker(db.bind, expire_on_commit=False)

    async def bootstrap():
        async with factory() as session:
            created = await bootstrap_legacy_term(session, user.id, now)
            await session.commit()
            return created

    assert sorted(await asyncio.gather(bootstrap(), bootstrap())) == [False, True]
    segment = (await db.scalars(select(SubscriptionSegment).where(SubscriptionSegment.user_id == user.id))).one()
    assert segment.remaining_seconds == 120
    origins = (await db.scalars(select(SubscriptionSegmentGift.gift_id).where(
        SubscriptionSegmentGift.segment_id == segment.id
    ))).all()
    assert len(origins) == 2


async def test_bootstrap_preserves_frozen_seconds_without_advancing_them(db, make_user):
    now = datetime.now(timezone.utc)
    user = await make_user(subscription_frozen_at=now - timedelta(days=2), subscription_frozen_seconds=95)
    assert await bootstrap_legacy_term(db, user.id, now)
    segment = (await db.scalars(select(SubscriptionSegment).where(SubscriptionSegment.user_id == user.id))).one()
    assert segment.remaining_seconds == 95
    assert (await db.scalars(select(SubscriptionSegmentGift.gift_id).where(
        SubscriptionSegmentGift.segment_id == segment.id
    ))).all() == []


async def test_bootstrap_refuses_gift_activation_with_unknown_outcome(db, make_user):
    now = datetime.now(timezone.utc)
    user = await make_user(subscription_expires_at=now + timedelta(seconds=50))
    db.add(GiftCode(code="GIFT-UNCERTAIN", status="activating", activated_by_user_id=user.id))
    await db.commit()
    with pytest.raises(ValueError, match="legacy_gift_activation_in_progress"):
        await bootstrap_legacy_term(db, user.id, now)
    await db.refresh(user)
    assert user.subscription_segments_accounted_at is None
    assert (await db.scalars(select(SubscriptionSegment.id).where(SubscriptionSegment.user_id == user.id))).all() == []


async def test_bootstrap_refuses_orphaned_legacy_gift_activation(db, make_user):
    now = datetime.now(timezone.utc)
    user = await make_user(subscription_expires_at=now + timedelta(seconds=50))
    db.add(Payment(user_id=user.id, amount=0, currency="RUB", provider="gift",
                   payment_type="subscription", status="completed"))
    await db.commit()
    with pytest.raises(ValueError, match="legacy_gift_source_missing"):
        await bootstrap_legacy_term(db, user.id, now)


async def test_tracked_gift_pause_preserves_remaining_time_across_restart(db, make_user):
    now = datetime.now(timezone.utc)
    user = await make_user(subscription_expires_at=now + timedelta(seconds=20), subscription_status="active")
    gift = GiftCode(code="GIFT-PAUSETEST", status="activated", activated_by_user_id=user.id, activated_at=now)
    db.add(gift)
    await db.flush()
    assert await bootstrap_legacy_term(db, user.id, now)
    await db.commit()
    first = await settle_tracked_term(db, user.id, now + timedelta(seconds=5), frozenset())
    assert first.remaining == (TermSegment(15, frozenset({gift.id})),)
    await db.commit()
    paused = await settle_tracked_term(db, user.id, now + timedelta(seconds=30), frozenset({gift.id}))
    assert paused.gift_paused and paused.remaining[0].seconds == 15
    await db.commit()
    resumed = await settle_tracked_term(db, user.id, now + timedelta(seconds=32), frozenset())
    assert not resumed.gift_paused and resumed.remaining[0].seconds == 13


async def test_tracking_preserves_subsecond_time_across_frequent_settlements(db, make_user):
    now = datetime.now(timezone.utc)
    user = await make_user(subscription_expires_at=now + timedelta(seconds=10), subscription_status="active")
    await bootstrap_legacy_term(db, user.id, now)
    await db.commit()
    first = await settle_tracked_term(db, user.id, now + timedelta(milliseconds=500), frozenset())
    assert first.remaining[0].seconds == 10
    await db.commit()
    second = await settle_tracked_term(db, user.id, now + timedelta(milliseconds=1100), frozenset())
    assert second.remaining[0].seconds == 9


async def test_tracking_consumes_only_active_time_before_freeze(db, make_user):
    now = datetime.now(timezone.utc)
    user = await make_user(subscription_expires_at=now + timedelta(seconds=30), subscription_status="active")
    await bootstrap_legacy_term(db, user.id, now)
    await db.commit()
    user.subscription_frozen_at = now + timedelta(seconds=5)
    user.subscription_frozen_seconds = 25
    await db.commit()
    result = await settle_tracked_term(db, user.id, now + timedelta(seconds=20), frozenset())
    assert result.remaining == (TermSegment(25),)


async def test_tracking_refuses_gift_with_missing_source(db, make_user):
    now = datetime.now(timezone.utc)
    user = await make_user(subscription_segments_accounted_at=now)
    db.add(SubscriptionSegment(user_id=user.id, position=0, remaining_seconds=30, origin="gift"))
    await db.commit()
    with pytest.raises(ValueError, match="subscription_segment_source_mismatch"):
        await settle_tracked_term(db, user.id, now, frozenset())


async def test_tracking_refuses_active_term_with_no_segments(db, make_user):
    now = datetime.now(timezone.utc)
    user = await make_user(subscription_segments_accounted_at=now,
                           subscription_expires_at=now + timedelta(seconds=30))
    with pytest.raises(ValueError, match="subscription_segment_state_mismatch"):
        await settle_tracked_term(db, user.id, now, frozenset())


async def test_tracking_refuses_gift_belonging_to_another_recipient(db, make_user):
    now = datetime.now(timezone.utc)
    user = await make_user(subscription_segments_accounted_at=now)
    other = await make_user()
    gift = GiftCode(code="GIFT-OTHERUSER", status="activated", activated_by_user_id=other.id, activated_at=now)
    segment = SubscriptionSegment(user_id=user.id, position=0, remaining_seconds=30, origin="gift")
    db.add_all([gift, segment])
    await db.flush()
    db.add(SubscriptionSegmentGift(segment_id=segment.id, gift_id=gift.id))
    await db.commit()
    with pytest.raises(ValueError, match="subscription_segment_recipient_mismatch"):
        await settle_tracked_term(db, user.id, now, frozenset())


@pytest.mark.parametrize("shortfall", [False, True])
async def test_refund_hold_checks_payer_debt_and_provider_evidence(db, make_user, shortfall):
    buyer = await make_user(balance=-1)
    payment = Payment(user_id=buyer.id, amount=100, currency="RUB", provider="cispay",
                      payment_type="balance" if shortfall else "gift", status="refunded",
                      provider_dispute_status="REFUNDED")
    db.add(payment)
    await db.flush()
    gift_payment = payment
    if shortfall:
        gift_payment = Payment(user_id=buyer.id, amount=100, currency="RUB", provider="balance",
                               payment_type="gift", status="completed")
        db.add(gift_payment)
        await db.flush()
        payment.pending_purchase_result_payment_id = gift_payment.id
        payment.pending_purchase_is_gift = True
    gift = GiftCode(code="GIFT-VALIDHOLD", payment_id=gift_payment.id, purchaser_user_id=buyer.id)
    db.add(gift)
    await db.flush()
    db.add(GiftRefundHold(gift_id=gift.id, payment_id=payment.id))
    await db.commit()
    assert await lock_refunded_gift_holds(db, frozenset({gift.id})) == frozenset({gift.id})
    buyer.balance = 0
    await db.commit()
    assert await lock_refunded_gift_holds(db, frozenset({gift.id})) == frozenset()


async def test_refund_hold_rejects_unrelated_payment(db, make_user):
    buyer = await make_user(balance=-1)
    payment = Payment(user_id=buyer.id, amount=100, currency="RUB", provider="platega",
                      payment_type="balance", status="refunded", provider_dispute_status="CHARGEBACKED")
    unrelated = Payment(user_id=buyer.id, amount=100, currency="RUB", provider="balance",
                        payment_type="gift", status="completed")
    db.add_all([payment, unrelated])
    await db.flush()
    gift = GiftCode(code="GIFT-BADHOLD", payment_id=unrelated.id, purchaser_user_id=buyer.id)
    db.add(gift)
    await db.flush()
    db.add(GiftRefundHold(gift_id=gift.id, payment_id=payment.id))
    await db.commit()
    with pytest.raises(ValueError, match="gift_refund_evidence_mismatch"):
        await lock_refunded_gift_holds(db, frozenset({gift.id}))


async def test_refund_hold_refuses_missing_provider_evidence_record(db, make_user):
    buyer = await make_user(balance=-1)
    payment = Payment(user_id=buyer.id, amount=100, currency="RUB", provider="platega",
                      payment_type="gift", status="refunded", provider_dispute_status="CHARGEBACKED")
    db.add(payment)
    await db.flush()
    gift = GiftCode(code="GIFT-MISSHOLD", payment_id=payment.id, purchaser_user_id=buyer.id)
    db.add(gift)
    await db.commit()
    with pytest.raises(ValueError, match="gift_refund_evidence_missing"):
        await lock_refunded_gift_holds(db, frozenset({gift.id}))


async def test_refund_hold_resolves_merged_purchaser(db, make_user):
    buyer = await make_user(balance=-1)
    old_buyer = await make_user(merged_into_user_id=buyer.id)
    payment = Payment(user_id=buyer.id, amount=100, currency="RUB", provider="platega",
                      payment_type="gift", status="refunded", provider_dispute_status="CHARGEBACKED")
    db.add(payment)
    await db.flush()
    gift = GiftCode(code="GIFT-MERGED", payment_id=payment.id, purchaser_user_id=old_buyer.id)
    db.add(gift)
    await db.flush()
    db.add(GiftRefundHold(gift_id=gift.id, payment_id=payment.id))
    await db.commit()
    assert await lock_refunded_gift_holds(db, frozenset({gift.id})) == frozenset({gift.id})


async def test_refund_hold_rejects_another_purchaser(db, make_user):
    buyer = await make_user(balance=-1)
    other = await make_user()
    payment = Payment(user_id=buyer.id, amount=100, currency="RUB", provider="platega",
                      payment_type="gift", status="refunded", provider_dispute_status="CHARGEBACKED")
    db.add(payment)
    await db.flush()
    gift = GiftCode(code="GIFT-WRONGPAYER", payment_id=payment.id, purchaser_user_id=other.id)
    db.add(gift)
    await db.flush()
    db.add(GiftRefundHold(gift_id=gift.id, payment_id=payment.id))
    await db.commit()
    with pytest.raises(ValueError, match="gift_refund_purchaser_mismatch"):
        await lock_refunded_gift_holds(db, frozenset({gift.id}))


async def test_balance_gift_is_held_even_if_returned_topup_is_unlinked(db, make_user):
    buyer = await make_user(balance=-1)
    old_buyer = await make_user(merged_into_user_id=buyer.id)
    topup = Payment(user_id=buyer.id, amount=300, currency="RUB", provider="platega",
                    payment_type="balance", status="refunded", provider_dispute_status="CHARGEBACKED")
    purchase = Payment(user_id=buyer.id, amount=300, currency="RUB", provider="balance",
                       payment_type="gift", status="completed")
    db.add_all([topup, purchase])
    await db.flush()
    gift = GiftCode(code="GIFT-UNLINKED", payment_id=purchase.id, purchaser_user_id=old_buyer.id)
    db.add(gift)
    await db.commit()
    assert await lock_balance_gift_holds(db, frozenset({gift.id})) == frozenset({gift.id})
    buyer.balance = 0
    await db.commit()
    assert await lock_balance_gift_holds(db, frozenset({gift.id})) == frozenset()


async def test_balance_gift_refuses_to_guess_when_purchase_is_missing(db, make_user):
    buyer = await make_user(balance=-1)
    gift = GiftCode(code="GIFT-MISSPURCHASE", purchaser_user_id=buyer.id)
    db.add(gift)
    await db.commit()
    with pytest.raises(ValueError, match="balance_gift_purchase_missing"):
        await lock_balance_gift_holds(db, frozenset({gift.id}))
