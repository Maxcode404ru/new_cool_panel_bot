"""Pure accounting for ordered personal and gift subscription time.

Callers must settle elapsed time at every change of a hold before changing the
set of held gifts. These helpers do not persist data or dispatch panel updates.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from math import ceil

from sqlalchemy import and_, delete, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import GiftCode, GiftRefundHold, Payment, SubscriptionSegment, SubscriptionSegmentGift, User


@dataclass(frozen=True)
class TermSegment:
    seconds: int
    # More than one source can be necessary for a legacy remainder whose
    # association with several past gifts cannot be reconstructed.
    gift_ids: frozenset[int] = frozenset()

    def __post_init__(self) -> None:
        if self.seconds <= 0:
            raise ValueError("a term segment must have positive duration")


@dataclass(frozen=True)
class SettledTerm:
    remaining: tuple[TermSegment, ...]
    gift_paused: bool
    unused_elapsed: int


async def _purchaser_matches(db: AsyncSession, purchaser_id: int | None, payer_id: int) -> bool:
    seen: set[int] = set()
    while purchaser_id is not None and purchaser_id not in seen and len(seen) < 20:
        if purchaser_id == payer_id:
            return True
        seen.add(purchaser_id)
        purchaser = await db.scalar(select(User).where(User.id == purchaser_id)
                                    .execution_options(populate_existing=True))
        purchaser_id = purchaser.merged_into_user_id if purchaser is not None else None
    return False


async def lock_refunded_gift_holds(db: AsyncSession, gift_ids: frozenset[int]) -> frozenset[int]:
    """Lock and validate refund evidence and return gifts whose payer is in debt.

    Lock payment rows before payer and gift rows. This conflicts with the
    current User-before-Payment merge order; do not connect this helper to a
    live path until there is a shared ordering/retry protocol. The caller must
    coordinate recipient locks and re-settle at every transition as well.
    """
    if not gift_ids:
        return frozenset()
    evidence = (await db.execute(select(GiftRefundHold.gift_id, GiftRefundHold.payment_id)
                                 .where(GiftRefundHold.gift_id.in_(gift_ids)))).all()
    expected = (await db.execute(select(GiftCode.id, Payment.id).join(
        Payment, or_(Payment.id == GiftCode.payment_id, Payment.pending_purchase_result_payment_id == GiftCode.payment_id)
    ).where(GiftCode.id.in_(gift_ids), Payment.status == "refunded", or_(
        and_(Payment.provider == "cispay", Payment.provider_dispute_status == "REFUNDED"),
        and_(Payment.provider == "platega", Payment.provider_dispute_status == "CHARGEBACKED"),
        and_(Payment.provider == "rollypay",
             Payment.provider_dispute_status.in_(("refunded", "chargeback"))),
    )))).all()
    if not set(expected).issubset(set(evidence)):
        raise ValueError("gift_refund_evidence_missing")
    if not evidence:
        return frozenset()
    payment_ids = {row.payment_id for row in evidence}
    payments = (await db.scalars(select(Payment).where(Payment.id.in_(payment_ids))
                                 .order_by(Payment.id).with_for_update()
                                 .execution_options(populate_existing=True))).all()
    by_payment = {payment.id: payment for payment in payments}
    if len(by_payment) != len(payment_ids) or any(p.user_id is None for p in payments):
        raise ValueError("gift_refund_payer_missing")
    payer_ids = {payment.user_id for payment in payments}
    payers = (await db.scalars(select(User).where(User.id.in_(payer_ids)).order_by(User.id)
                               .with_for_update().execution_options(populate_existing=True))).all()
    by_payer = {payer.id: payer for payer in payers}
    if len(by_payer) != len(payer_ids) or any(p.merged_into_user_id is not None for p in payers):
        raise ValueError("gift_refund_payer_unresolved")
    gifts = (await db.scalars(select(GiftCode).where(GiftCode.id.in_(gift_ids)).order_by(GiftCode.id)
                              .with_for_update().execution_options(populate_existing=True))).all()
    by_gift = {gift.id: gift for gift in gifts}
    held: set[int] = set()
    for row in evidence:
        payment, gift = by_payment[row.payment_id], by_gift.get(row.gift_id)
        confirmed = (
            (payment.provider == "cispay" and payment.provider_dispute_status == "REFUNDED")
            or (payment.provider == "platega" and payment.provider_dispute_status == "CHARGEBACKED")
            or (payment.provider == "rollypay"
                and payment.provider_dispute_status in ("refunded", "chargeback"))
        )
        if (gift is None or gift.payment_id is None or payment.status != "refunded" or not confirmed
                or gift.payment_id not in (payment.id, payment.pending_purchase_result_payment_id)):
            raise ValueError("gift_refund_evidence_mismatch")
        if payment.id == gift.payment_id:
            if payment.payment_type != "gift":
                raise ValueError("gift_refund_evidence_mismatch")
        else:
            child = await db.get(Payment, gift.payment_id)
            if (not payment.pending_purchase_is_gift or child is None or child.provider != "balance"
                    or child.payment_type != "gift" or child.status != "completed" or child.user_id != payment.user_id):
                raise ValueError("gift_refund_evidence_mismatch")
        if not await _purchaser_matches(db, gift.purchaser_user_id, payment.user_id):
            raise ValueError("gift_refund_purchaser_mismatch")
        if by_payer[payment.user_id].balance < 0:
            held.add(gift.id)
    return frozenset(held)


async def lock_balance_gift_holds(db: AsyncSession, gift_ids: frozenset[int]) -> frozenset[int]:
    """Find balance-funded gifts whose canonical purchaser has negative balance.

    As with refund holds, this is only a locked snapshot, not an event-ordering
    protocol. Its lock order conflicts with the current account merge path.
    """
    if not gift_ids:
        return frozenset()
    origins = (await db.execute(select(GiftCode.id, GiftCode.payment_id, Payment.provider).outerjoin(
        Payment, Payment.id == GiftCode.payment_id
    ).where(GiftCode.id.in_(gift_ids)))).all()
    if len(origins) != len(gift_ids) or any(row.payment_id is None or row.provider is None for row in origins):
        raise ValueError("balance_gift_purchase_missing")
    candidates = [row for row in origins if row.provider == "balance"]
    if not candidates:
        return frozenset()
    payments = (await db.scalars(select(Payment).where(Payment.id.in_({row.payment_id for row in candidates}))
                                 .order_by(Payment.id).with_for_update().execution_options(populate_existing=True))).all()
    by_payment = {payment.id: payment for payment in payments}
    if (len(by_payment) != len({row.payment_id for row in candidates})
            or any(payment.user_id is None for payment in payments)):
        raise ValueError("balance_gift_payer_missing")
    payer_ids = {payment.user_id for payment in payments}
    payers = (await db.scalars(select(User).where(User.id.in_(payer_ids)).order_by(User.id)
                               .with_for_update().execution_options(populate_existing=True))).all()
    by_payer = {payer.id: payer for payer in payers}
    if len(by_payer) != len(payer_ids) or any(payer.merged_into_user_id is not None for payer in payers):
        raise ValueError("balance_gift_payer_unresolved")
    gifts = (await db.scalars(select(GiftCode).where(GiftCode.id.in_({row.id for row in candidates}))
                              .order_by(GiftCode.id).with_for_update().execution_options(populate_existing=True))).all()
    by_gift = {gift.id: gift for gift in gifts}
    held: set[int] = set()
    for row in candidates:
        gift, payment = by_gift.get(row.id), by_payment[row.payment_id]
        if (gift is None or gift.payment_id != payment.id or payment.provider != "balance"
                or payment.payment_type != "gift" or payment.status != "completed"):
            raise ValueError("balance_gift_evidence_mismatch")
        if not await _purchaser_matches(db, gift.purchaser_user_id, payment.user_id):
            raise ValueError("balance_gift_purchaser_mismatch")
        if by_payer[payment.user_id].balance < 0:
            held.add(gift.id)
    return frozenset(held)


async def bootstrap_legacy_term(db: AsyncSession, user_id: int, now: datetime) -> bool:
    """Initialize an untracked legacy term under the user lock, without committing.

    Gift origins of an existing aggregate term cannot generally be recovered.
    If there are previously activated gifts, the whole remaining term is tied
    conservatively to all of them. Call before any mutation of a legacy term.
    """
    if now.tzinfo is None:
        raise ValueError("accounting time must be timezone aware")
    user = await db.scalar(select(User).where(User.id == user_id).with_for_update()
                           .execution_options(populate_existing=True))
    if user is None:
        raise ValueError("user not found")
    if user.subscription_segments_accounted_at is not None:
        return False
    if user.subscription_frozen_at is not None:
        seconds = max(user.subscription_frozen_seconds or 0, 0)
    elif user.subscription_expires_at is not None:
        seconds = max(ceil((user.subscription_expires_at - now).total_seconds()), 0)
    else:
        seconds = 0
    # A concurrent or interrupted activation may not yet be part of the
    # existing term. Never classify it or create the new segment twice.
    ambiguous_gift = await db.scalar(select(GiftCode.id).where(
        GiftCode.activated_by_user_id == user_id,
        GiftCode.status.not_in(("activated", "revoked")),
    ).limit(1))
    if ambiguous_gift is not None:
        raise ValueError("legacy_gift_activation_in_progress")
    if seconds:
        missing_source = await db.scalar(select(Payment.id).where(
            Payment.user_id == user_id, Payment.provider == "gift", Payment.status == "completed",
            ~exists(select(GiftCode.id).where(
                GiftCode.activation_payment_id == Payment.id, GiftCode.activated_by_user_id == user_id,
            )),
        ).limit(1))
        if missing_source is not None:
            raise ValueError("legacy_gift_source_missing")
        gift_ids = (await db.scalars(select(GiftCode.id).where(
            GiftCode.activated_by_user_id == user_id,
            GiftCode.status.in_(("activated", "revoked")),
        ).order_by(GiftCode.id))).all()
        segment = SubscriptionSegment(user_id=user_id, position=0, remaining_seconds=seconds,
                                      origin="gift" if gift_ids else "personal")
        db.add(segment)
        await db.flush()
        db.add_all(SubscriptionSegmentGift(segment_id=segment.id, gift_id=gift_id) for gift_id in gift_ids)
    user.subscription_segments_accounted_at = now
    await db.flush()
    return True


async def settle_tracked_term(
    db: AsyncSession, user_id: int, now: datetime, held_gifts: frozenset[int],
) -> SettledTerm:
    """Settle a tracked term atomically; caller supplies holds for the entire interval.

    Settle before changing any hold, and serialize term and debt transitions.
    This function does not perform panel I/O or commit the caller's transaction.
    """
    await bootstrap_legacy_term(db, user_id, now)
    user = await db.scalar(select(User).where(User.id == user_id).with_for_update()
                           .execution_options(populate_existing=True))
    if user is None or user.subscription_segments_accounted_at is None:
        raise ValueError("term is not initialized")
    checkpoint = user.subscription_segments_accounted_at
    if now < checkpoint:
        raise ValueError("accounting time cannot move backwards")
    rows = (await db.scalars(select(SubscriptionSegment).where(
        SubscriptionSegment.user_id == user_id
    ).order_by(SubscriptionSegment.position).with_for_update())).all()
    if not rows and ((user.subscription_frozen_seconds or 0) > 0 or (
            user.subscription_expires_at is not None and user.subscription_expires_at > checkpoint)):
        raise ValueError("subscription_segment_state_mismatch")
    sources: dict[int, set[int]] = {row.id: set() for row in rows}
    if rows:
        links = (await db.execute(select(SubscriptionSegmentGift.segment_id, SubscriptionSegmentGift.gift_id)
                                  .where(SubscriptionSegmentGift.segment_id.in_(sources)))).all()
        for segment_id, gift_id in links:
            sources[segment_id].add(gift_id)
    if any((row.origin == "gift") != bool(sources[row.id]) for row in rows):
        raise ValueError("subscription_segment_source_mismatch")
    all_gift_ids = {gift_id for row_sources in sources.values() for gift_id in row_sources}
    if all_gift_ids:
        owned = set((await db.scalars(select(GiftCode.id).where(
            GiftCode.id.in_(all_gift_ids), GiftCode.activated_by_user_id == user_id,
        ))).all())
        if owned != all_gift_ids:
            raise ValueError("subscription_segment_recipient_mismatch")
    segments = tuple(TermSegment(row.remaining_seconds, frozenset(sources[row.id])) for row in rows)
    # If a personal-balance freeze started since the checkpoint, consume only
    # the active portion preceding the freeze. A bootstrap of an already
    # frozen user starts at `now`, so it never consumes the frozen duration.
    active_until = min(now, user.subscription_frozen_at) if user.subscription_frozen_at is not None else now
    elapsed = max(int((active_until - checkpoint).total_seconds()), 0)
    result = settle_term(segments, elapsed, held_gifts)
    if result.remaining != segments:
        await db.execute(delete(SubscriptionSegment).where(SubscriptionSegment.user_id == user_id))
        for position, term in enumerate(result.remaining):
            row = SubscriptionSegment(user_id=user_id, position=position, remaining_seconds=term.seconds,
                                      origin="gift" if term.gift_ids else "personal")
            db.add(row)
            await db.flush()
            db.add_all(SubscriptionSegmentGift(segment_id=row.id, gift_id=gift_id) for gift_id in term.gift_ids)
    # Preserve subsecond remainder during active consumption. Paused and
    # exhausted periods discard elapsed wall time and restart their anchor.
    user.subscription_segments_accounted_at = (
        now if user.subscription_frozen_at is not None or result.gift_paused or not result.remaining
        else checkpoint + timedelta(seconds=elapsed)
    )
    await db.flush()
    return result


def settle_term(
    segments: tuple[TermSegment, ...], elapsed_seconds: int, held_gifts: frozenset[int],
) -> SettledTerm:
    """Consume time in order, stopping at a gift whose purchaser is in debt.

    Elapsed time after a pause is not applied later: the affected gift's time
    remains available when the hold is lifted. Elapsed time after the term has
    ended is returned so a caller can anchor any subsequent grant correctly.
    """
    if elapsed_seconds < 0:
        raise ValueError("elapsed time cannot be negative")
    remaining_elapsed = elapsed_seconds
    for index, segment in enumerate(segments):
        if segment.gift_ids & held_gifts:
            return SettledTerm(segments[index:], True, 0)
        if remaining_elapsed < segment.seconds:
            current = TermSegment(segment.seconds - remaining_elapsed, segment.gift_ids)
            return SettledTerm((current, *segments[index + 1:]), False, 0)
        remaining_elapsed -= segment.seconds
    return SettledTerm((), False, remaining_elapsed)


# ─── Transactional integration helpers ──────────────────────────────────────

_ACCOUNTING_LOCK_ID = 1414412289
GIFT_HOLD_PERSONAL = "personal_period"
GIFT_HOLD_PAUSED = "gift_paused"
_FULL_REFUND_DISPUTE_STATUSES = frozenset(
    {"REFUNDED", "CHARGEBACKED", "refund_paid", "refunded", "chargeback"}
)


async def lock_accounting(db: AsyncSession) -> None:
    """Serialize every balance/term/hold transition in one transaction.

    Callers must take this before locking user rows. The lock is transaction
    scoped, so commits release it and no network I/O may happen while held.
    """
    from sqlalchemy import func

    await db.execute(select(func.pg_advisory_xact_lock(_ACCOUNTING_LOCK_ID)))


async def _canonical_user_id(db: AsyncSession, user_id: int | None) -> int | None:
    seen: set[int] = set()
    while user_id is not None and user_id not in seen and len(seen) < 20:
        seen.add(user_id)
        row = (await db.execute(select(User.merged_into_user_id).where(User.id == user_id))).one_or_none()
        if row is None:
            return None
        if row.merged_into_user_id is None:
            return user_id
        user_id = row.merged_into_user_id
    return None


async def compute_held_gift_ids(db: AsyncSession, gift_ids: set[int] | frozenset[int]) -> frozenset[int]:
    """Return activated gifts that must pause because their payer is in debt.

    A gift is held when:
    - it was bought from the payer's internal balance and the canonical payer
      now has a negative balance (regardless of which top-up was refunded), or
    - its provider/shortfall purchase payment has confirmed refund evidence and
      the canonical payer is negative.
    Unresolvable purchase provenance fails closed for already activated gifts.
    """
    if not gift_ids:
        return frozenset()
    await db.flush()
    gifts = (await db.execute(select(
        GiftCode.id, GiftCode.payment_id, GiftCode.purchaser_user_id,
    ).where(GiftCode.id.in_(gift_ids)))).all()
    by_gift = {row.id: row for row in gifts}
    purchase_ids = {row.payment_id for row in gifts if row.payment_id is not None}
    holds = (await db.execute(select(GiftRefundHold.gift_id, GiftRefundHold.payment_id)
                              .where(GiftRefundHold.gift_id.in_(gift_ids)))).all()
    hold_payment_ids = {row.payment_id for row in holds}
    payment_ids = purchase_ids | hold_payment_ids
    payment_rows = (await db.execute(select(
        Payment.id, Payment.user_id, Payment.provider, Payment.payment_type, Payment.status,
        Payment.provider_dispute_status,
    ).where(Payment.id.in_(payment_ids)))).all() if payment_ids else []
    payments = {row.id: row for row in payment_rows}
    holds_by_gift: dict[int, set[int]] = {}
    for row in holds:
        holds_by_gift.setdefault(row.gift_id, set()).add(row.payment_id)

    # Resolve canonical payers and fetch balances without a stale identity map.
    payer_ids: set[int] = set()
    payer_for_gift: dict[int, int | None] = {}
    for gift_id in gift_ids:
        row = by_gift.get(gift_id)
        if row is None:
            payer_for_gift[gift_id] = None
            continue
        purchase = payments.get(row.payment_id)
        candidate = purchase.user_id if purchase is not None else row.purchaser_user_id
        canonical = await _canonical_user_id(db, candidate)
        payer_for_gift[gift_id] = canonical
        if canonical is not None:
            payer_ids.add(canonical)
    balances: dict[int, object] = {}
    if payer_ids:
        rows = (await db.execute(select(User.id, User.balance, User.merged_into_user_id)
                                 .where(User.id.in_(payer_ids)))).all()
        for row in rows:
            if row.merged_into_user_id is None:
                balances[row.id] = row.balance

    held: set[int] = set()
    for gift_id in gift_ids:
        row = by_gift.get(gift_id)
        payer_id = payer_for_gift.get(gift_id)
        if row is None or payer_id is None or payer_id not in balances:
            held.add(gift_id)
            continue
        negative = balances[payer_id] < 0
        if not negative:
            continue
        purchase = payments.get(row.payment_id)
        balance_funded = bool(
            purchase is not None and purchase.provider == "balance"
            and purchase.payment_type == "gift" and purchase.status == "completed"
        )
        refund_evidence = False
        # A direct refunded gift purchase is itself evidence even if the hold
        # row was not written by an older code path.
        if (purchase is not None and purchase.payment_type == "gift"
                and purchase.status == "refunded"
                and purchase.provider_dispute_status in _FULL_REFUND_DISPUTE_STATUSES):
            refund_evidence = True
        for payment_id in holds_by_gift.get(gift_id, ()):
            payment = payments.get(payment_id)
            if (payment is not None and payment.status == "refunded"
                    and payment.provider_dispute_status in _FULL_REFUND_DISPUTE_STATUSES
                    and await _canonical_user_id(db, payment.user_id) == payer_id):
                refund_evidence = True
                break
        if balance_funded or refund_evidence:
            held.add(gift_id)
    return frozenset(held)


async def _load_segment_terms(
    db: AsyncSession, user_id: int, *, for_update: bool = True,
) -> tuple[TermSegment, ...]:
    statement = select(SubscriptionSegment).where(
        SubscriptionSegment.user_id == user_id
    ).order_by(SubscriptionSegment.position)
    if for_update:
        statement = statement.with_for_update()
    rows = (await db.scalars(statement)).all()
    if not rows:
        return ()
    sources: dict[int, set[int]] = {row.id: set() for row in rows}
    links = (await db.execute(select(SubscriptionSegmentGift.segment_id, SubscriptionSegmentGift.gift_id)
                              .where(SubscriptionSegmentGift.segment_id.in_(sources)))).all()
    for segment_id, gift_id in links:
        sources[segment_id].add(gift_id)
    if any((row.origin == "gift") != bool(sources[row.id]) for row in rows):
        raise ValueError("subscription_segment_source_mismatch")
    all_gift_ids = {gift_id for values in sources.values() for gift_id in values}
    if all_gift_ids:
        owned = set((await db.scalars(select(GiftCode.id).where(
            GiftCode.id.in_(all_gift_ids), GiftCode.activated_by_user_id == user_id,
        ))).all())
        if owned != all_gift_ids:
            raise ValueError("subscription_segment_recipient_mismatch")
    return tuple(TermSegment(row.remaining_seconds, frozenset(sources[row.id])) for row in rows)


async def _replace_segment_terms(db: AsyncSession, user_id: int, terms: tuple[TermSegment, ...]) -> None:
    # Personal paid time always runs before any gifted segment, regardless of
    # the order in which a gift and a personal purchase were activated.
    ordered = tuple(term for term in terms if not term.gift_ids) + tuple(
        term for term in terms if term.gift_ids
    )
    merged: list[TermSegment] = []
    for term in ordered:
        if term.seconds <= 0:
            continue
        if merged and merged[-1].gift_ids == term.gift_ids:
            merged[-1] = TermSegment(merged[-1].seconds + term.seconds, term.gift_ids)
        else:
            merged.append(term)
    await db.execute(delete(SubscriptionSegment).where(SubscriptionSegment.user_id == user_id))
    for position, term in enumerate(merged):
        row = SubscriptionSegment(user_id=user_id, position=position, remaining_seconds=term.seconds,
                                  origin="gift" if term.gift_ids else "personal")
        db.add(row)
        await db.flush()
        db.add_all(SubscriptionSegmentGift(segment_id=row.id, gift_id=gift_id) for gift_id in term.gift_ids)
    await db.flush()


def accessible_remaining_seconds(segments: tuple[TermSegment, ...], held_gifts: frozenset[int]) -> int:
    total = 0
    for segment in segments:
        if segment.gift_ids & held_gifts:
            break
        total += segment.seconds
    return total


def hold_status_from_segments(segments: tuple[TermSegment, ...], held_gifts: frozenset[int]) -> str | None:
    has_held = any(segment.gift_ids & held_gifts for segment in segments)
    if not has_held:
        return None
    accessible = accessible_remaining_seconds(segments, held_gifts)
    return GIFT_HOLD_PERSONAL if accessible > 0 else GIFT_HOLD_PAUSED


async def refresh_user_term_state(
    db: AsyncSession, user: User, terms: tuple[TermSegment, ...], held_gifts: frozenset[int], now: datetime,
) -> tuple[int, str | None]:
    """Align the scalar subscription view with tracked segments.

    Returns (accessible_seconds, gift_hold_status) for panel decisions.
    """
    total_remaining = sum(segment.seconds for segment in terms)
    accessible = accessible_remaining_seconds(terms, held_gifts)
    hold_status = hold_status_from_segments(terms, held_gifts)
    if user.subscription_frozen_at is not None:
        user.subscription_frozen_seconds = total_remaining
        user.subscription_expires_at = None
        user.subscription_status = "inactive"
        return accessible, hold_status
    if accessible > 0:
        user.subscription_expires_at = now + timedelta(seconds=accessible)
        user.subscription_status = "active"
    elif hold_status == GIFT_HOLD_PAUSED:
        # Gifted time exists but its turn has arrived; keep the plan frozen in
        # place rather than deleting it, and resume when the payer clears debt.
        user.subscription_expires_at = now
        user.subscription_status = "inactive"
    else:
        had_plan = user.current_plan_name is not None
        user.subscription_expires_at = now if had_plan else None
        user.subscription_status = "expired" if had_plan else "inactive"
    return accessible, hold_status


async def settle_user_term(
    db: AsyncSession, user_id: int, now: datetime, *, held_gifts: frozenset[int] | None = None,
) -> tuple[SettledTerm, tuple[TermSegment, ...], frozenset[int]]:
    """Bootstrap, settle elapsed time and update the user's scalar term view."""
    await db.flush()
    await bootstrap_legacy_term(db, user_id, now)
    user = await db.scalar(select(User).where(User.id == user_id).with_for_update()
                           .execution_options(populate_existing=True))
    if user is None:
        raise ValueError("user not found")
    terms = await _load_segment_terms(db, user_id)
    gift_ids = {gift_id for segment in terms for gift_id in segment.gift_ids}
    effective_held = held_gifts if held_gifts is not None else await compute_held_gift_ids(db, gift_ids)
    # Include holds for gifts supplied by callers that are not yet in segments.
    result = await settle_tracked_term(db, user_id, now, effective_held)
    user = await db.scalar(select(User).where(User.id == user_id).with_for_update()
                           .execution_options(populate_existing=True))
    await refresh_user_term_state(db, user, result.remaining, effective_held, now)
    await db.flush()
    return result, result.remaining, effective_held


async def grant_personal_time(
    db: AsyncSession, user: User, seconds: int, now: datetime,
) -> tuple[int, str | None]:
    if seconds < 0:
        raise ValueError("duration cannot be negative")
    _, terms, held = await settle_user_term(db, user.id, now)
    if seconds > 0:
        await _replace_segment_terms(db, user.id, (*terms, TermSegment(seconds)))
    user = await db.scalar(select(User).where(User.id == user.id).with_for_update()
                           .execution_options(populate_existing=True))
    terms = await _load_segment_terms(db, user.id)
    held = await compute_held_gift_ids(db, {g for s in terms for g in s.gift_ids})
    user.subscription_segments_accounted_at = now
    accessible, status = await refresh_user_term_state(db, user, terms, held, now)
    await db.flush()
    return accessible, status


async def grant_gift_time(
    db: AsyncSession, user: User, seconds: int, gift_id: int, now: datetime,
) -> tuple[int, str | None]:
    if seconds <= 0:
        raise ValueError("gift duration must be positive")
    _, terms, _ = await settle_user_term(db, user.id, now)
    await _replace_segment_terms(db, user.id, (*terms, TermSegment(seconds, frozenset({gift_id}))))
    user = await db.scalar(select(User).where(User.id == user.id).with_for_update()
                           .execution_options(populate_existing=True))
    terms = await _load_segment_terms(db, user.id)
    held = await compute_held_gift_ids(db, {g for s in terms for g in s.gift_ids})
    user.subscription_segments_accounted_at = now
    accessible, status = await refresh_user_term_state(db, user, terms, held, now)
    await db.flush()
    return accessible, status


def _scale_segments(terms: tuple[TermSegment, ...], target_seconds: int) -> tuple[TermSegment, ...]:
    total = sum(segment.seconds for segment in terms)
    if target_seconds <= 0 or total <= 0:
        return ()
    if target_seconds == total:
        return terms
    scaled: list[TermSegment] = []
    allocated = 0
    last_index = len(terms) - 1
    for index, segment in enumerate(terms):
        if index == last_index:
            seconds = target_seconds - allocated
        else:
            seconds = max(1, int(segment.seconds * target_seconds / total)) if target_seconds >= len(terms) else 0
            seconds = min(seconds, target_seconds - allocated)
        if seconds > 0:
            scaled.append(TermSegment(seconds, segment.gift_ids))
            allocated += seconds
    return tuple(scaled)


async def switch_or_grant_term(
    db: AsyncSession, user: User, now: datetime, *,
    old_remaining_seconds: int | None,
    new_seconds: int,
    gift_id: int | None = None,
) -> tuple[int, str | None]:
    """Apply a plan switch (scaled accessible remainder) plus a new grant.

    Paused gift segments are preserved with their exact remaining duration and
    are never scaled by the conversion of the active paid term.
    """
    _, terms, held = await settle_user_term(db, user.id, now)
    split = next(
        (index for index, segment in enumerate(terms) if segment.gift_ids & held),
        len(terms),
    )
    accessible = terms[:split]
    preserved = terms[split:]
    if old_remaining_seconds is not None:
        accessible = _scale_segments(accessible, old_remaining_seconds)
    added = TermSegment(new_seconds, frozenset({gift_id}) if gift_id is not None else frozenset())
    if new_seconds <= 0:
        combined = (*accessible, *preserved)
    elif gift_id is not None:
        combined = (*accessible, *preserved, added)
    else:
        combined = (*accessible, added, *preserved)
    await _replace_segment_terms(db, user.id, combined)
    user = await db.scalar(select(User).where(User.id == user.id).with_for_update()
                           .execution_options(populate_existing=True))
    terms = await _load_segment_terms(db, user.id)
    held = await compute_held_gift_ids(db, {g for s in terms for g in s.gift_ids})
    user.subscription_segments_accounted_at = now
    accessible, status = await refresh_user_term_state(db, user, terms, held, now)
    await db.flush()
    return accessible, status


async def set_total_remaining_seconds(
    db: AsyncSession, user: User, seconds: int, now: datetime,
) -> None:
    """Scale the tracked remainder to an externally changed total (admin/panel)."""
    _, terms, _ = await settle_user_term(db, user.id, now)
    scaled = _scale_segments(terms, max(seconds, 0))
    await _replace_segment_terms(db, user.id, scaled)
    user = await db.scalar(select(User).where(User.id == user.id).with_for_update()
                           .execution_options(populate_existing=True))
    held = await compute_held_gift_ids(db, {g for s in scaled for g in s.gift_ids})
    user.subscription_segments_accounted_at = now
    await refresh_user_term_state(db, user, scaled, held, now)
    await db.flush()


async def consume_from_end_seconds(
    db: AsyncSession, user: User, seconds: int, now: datetime,
) -> tuple[int, str | None]:
    _, terms, _ = await settle_user_term(db, user.id, now)
    to_remove = max(seconds, 0)
    kept = list(terms)
    while to_remove > 0 and kept:
        last = kept[-1]
        if last.seconds <= to_remove:
            to_remove -= last.seconds
            kept.pop()
        else:
            kept[-1] = TermSegment(last.seconds - to_remove, last.gift_ids)
            to_remove = 0
    scaled = tuple(kept)
    await _replace_segment_terms(db, user.id, scaled)
    user = await db.scalar(select(User).where(User.id == user.id).with_for_update()
                           .execution_options(populate_existing=True))
    held = await compute_held_gift_ids(db, {g for s in scaled for g in s.gift_ids})
    user.subscription_segments_accounted_at = now
    accessible, status = await refresh_user_term_state(db, user, scaled, held, now)
    await db.flush()
    return accessible, status


async def clear_user_segments(db: AsyncSession, user: User, now: datetime) -> None:
    await db.execute(delete(SubscriptionSegment).where(SubscriptionSegment.user_id == user.id))
    user.subscription_segments_accounted_at = now
    user.subscription_frozen_at = None
    user.subscription_frozen_seconds = None
    await db.flush()


async def buyer_gift_recipients(db: AsyncSession, buyer_id: int) -> tuple[set[int], set[int]]:
    """Return (recipient_user_ids, gift_ids) for gifts funded by this buyer."""
    canonical = await _canonical_user_id(db, buyer_id)
    if canonical is None:
        return set(), set()
    rows = (await db.execute(select(
        GiftCode.id, GiftCode.payment_id, GiftCode.purchaser_user_id, GiftCode.activated_by_user_id,
        Payment.id, Payment.user_id, Payment.provider, Payment.payment_type,
        Payment.pending_purchase_result_payment_id, Payment.pending_purchase_is_gift,
    ).outerjoin(Payment, Payment.id == GiftCode.payment_id)
      .where(GiftCode.activated_by_user_id.is_not(None)))).all()
    recipient_ids: set[int] = set()
    gift_ids: set[int] = set()
    for row in rows:
        payer_candidates = set()
        if row[5] is not None:
            payer_candidates.add(await _canonical_user_id(db, row[5]))
        if row[2] is not None:
            payer_candidates.add(await _canonical_user_id(db, row[2]))
        direct_balance = (row[6] == "balance" and row[7] == "gift")
        # Include gifts whose shortfall top-up was paid by this buyer.
        shortfall_match = False
        if row[8] is not None:
            topup = (await db.execute(select(Payment.user_id).where(Payment.id == row[8]))).one_or_none()
            if topup is not None and await _canonical_user_id(db, topup.user_id) == canonical:
                shortfall_match = True
        holds = (await db.execute(select(Payment.user_id).join(
            GiftRefundHold, GiftRefundHold.payment_id == Payment.id
        ).where(GiftRefundHold.gift_id == row[0]))).all()
        hold_match = False
        for (value,) in holds:
            if await _canonical_user_id(db, value) == canonical:
                hold_match = True
                break
        if canonical in payer_candidates and (direct_balance or True):
            # Provider-funded unrefunded gifts still belong to the buyer for
            # future refund attribution; a later refund event will settle them.
            gift_ids.add(row[0])
            recipient_ids.add(row[3])
        elif shortfall_match or hold_match:
            gift_ids.add(row[0])
            recipient_ids.add(row[3])
    return recipient_ids, gift_ids


async def settle_recipients_for_buyer(
    db: AsyncSession, buyer_id: int, now: datetime, *,
    only_gift_ids: set[int] | None = None,
    settle_elapsed: bool = True,
) -> dict[int, tuple[int, str | None, frozenset[int]]]:
    """Settle all recipients whose holds can depend on this buyer.

    With settle_elapsed=False the caller already settled elapsed time for the
    same timestamp before changing the buyer's balance/hold evidence.
    """
    recipient_ids, gift_ids = await buyer_gift_recipients(db, buyer_id)
    if only_gift_ids is not None:
        selected = {gid for gid in gift_ids if gid in only_gift_ids}
        if not selected:
            return {}
        # Narrow recipients to those owning selected gifts in their segments.
        linked = (await db.execute(select(SubscriptionSegment.user_id).join(
            SubscriptionSegmentGift, SubscriptionSegmentGift.segment_id == SubscriptionSegment.id
        ).where(SubscriptionSegmentGift.gift_id.in_(selected)))).all()
        recipient_ids = {row[0] for row in linked}
    users = (await db.scalars(select(User).where(User.id.in_(recipient_ids)).order_by(User.id)
                              .with_for_update().execution_options(populate_existing=True))).all() if recipient_ids else []
    outcomes: dict[int, tuple[int, str | None, frozenset[int]]] = {}
    for user in users:
        if settle_elapsed:
            _, terms, held = await settle_user_term(db, user.id, now)
        else:
            # Consume zero elapsed at `now` after the hold change, but account
            # for time that elapsed since the previous checkpoint under old holds
            # only if caller requested it.
            terms = await _load_segment_terms(db, user.id)
            held = await compute_held_gift_ids(db, {g for s in terms for g in s.gift_ids})
            user = await db.scalar(select(User).where(User.id == user.id).with_for_update()
                                   .execution_options(populate_existing=True))
            user.subscription_segments_accounted_at = now
            accessible, status = await refresh_user_term_state(db, user, terms, held, now)
            await db.flush()
        accessible = accessible_remaining_seconds(terms, held)
        status = hold_status_from_segments(terms, held)
        outcomes[user.id] = (accessible, status, held)
    return outcomes


async def gift_hold_status_for_user(db: AsyncSession, user: User, now: datetime | None = None) -> str | None:
    """Read-only status for profile responses; also handles legacy terms."""
    now = now or datetime.now(timezone.utc)
    if user.subscription_segments_accounted_at is not None:
        terms = await _load_segment_terms(db, user.id, for_update=False)
        held = await compute_held_gift_ids(db, {g for s in terms for g in s.gift_ids})
        # Project elapsed time without persisting anything.
        checkpoint = user.subscription_segments_accounted_at
        active_until = min(now, user.subscription_frozen_at) if user.subscription_frozen_at is not None else now
        elapsed = max(int((active_until - checkpoint).total_seconds()), 0)
        projected = settle_term(terms, elapsed, held).remaining
        return hold_status_from_segments(projected, held)
    # Legacy unaccounted term: classify the whole remaining term as gifted if
    # any activated gift is held.
    has_remaining = (
        (user.subscription_frozen_at is not None and (user.subscription_frozen_seconds or 0) > 0)
        or (user.subscription_status == "active" and user.subscription_expires_at is not None
            and user.subscription_expires_at > now)
    )
    if not has_remaining:
        return None
    gift_ids = set((await db.scalars(select(GiftCode.id).where(
        GiftCode.activated_by_user_id == user.id,
        GiftCode.status.in_(("activated", "revoked")),
    ))).all())
    if not gift_ids:
        return None
    held = await compute_held_gift_ids(db, gift_ids)
    return GIFT_HOLD_PAUSED if held else None


async def snapshot_segments_raw(db: AsyncSession, user_id: int) -> list[dict]:
    rows = (await db.scalars(select(SubscriptionSegment).where(
        SubscriptionSegment.user_id == user_id
    ).order_by(SubscriptionSegment.position))).all()
    if not rows:
        return []
    links = (await db.execute(select(SubscriptionSegmentGift.segment_id, SubscriptionSegmentGift.gift_id)
                              .where(SubscriptionSegmentGift.segment_id.in_([row.id for row in rows])))).all()
    by_segment: dict[int, list[int]] = {}
    for segment_id, gift_id in links:
        by_segment.setdefault(segment_id, []).append(gift_id)
    return [
        {"seconds": row.remaining_seconds, "gift_ids": sorted(by_segment.get(row.id, []))}
        for row in rows
    ]
