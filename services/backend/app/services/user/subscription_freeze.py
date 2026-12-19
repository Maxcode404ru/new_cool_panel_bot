import logging
from datetime import datetime, timedelta, timezone
from math import ceil

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User
from app.services import remnawave, user_notify
from app.services.renewal_period import current_plan
from app.services.user.provisioning import provision_remnawave
from app.services.subscription_segments import (
    TermSegment,
    _load_segment_terms,
    _replace_segment_terms,
    compute_held_gift_ids,
    lock_accounting,
    refresh_user_term_state,
    settle_user_term,
)
from app.services.subscription_state import (
    dispatch_panel_intents,
    finish_buyer_hold_transition,
    stage_panel_update,
)

logger = logging.getLogger(__name__)

FROZEN = "frozen"
UNFROZEN = "unfrozen"
UNCHANGED = "unchanged"


def is_frozen(user: User) -> bool:
    return user.subscription_frozen_at is not None


def _has_running_term(user: User, now: datetime) -> bool:
    return (
        user.subscription_status == "active"
        and user.subscription_expires_at is not None
        and user.subscription_expires_at > now
    )


async def _lock_user(db: AsyncSession, user_id: int) -> User | None:
    return await db.scalar(
        select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True)
    )


async def _disable_panel_profile(
    db: AsyncSession, user_id: int, remnawave_id: int | None, now: datetime,
) -> None:
    if not remnawave_id:
        return
    intent_id = await stage_panel_update(
        db, await db.get(User, user_id),
        {"remnawave_id": remnawave_id, "status": "DISABLED", "expire_at": now},
    )
    # The caller commits before this network operation. This helper is called
    # from _freeze right after committing the local frozen state.
    if intent_id is not None:
        await dispatch_panel_intents(db, [intent_id])


async def _freeze(db: AsyncSession, user: User, now: datetime) -> str:
    user_id = user.id
    # Newly granted days while an earlier freeze already exists belong to the
    # frozen term and must merge into the stored duration.
    extra_seconds = 0
    if user.subscription_frozen_at is not None and _has_running_term(user, now):
        extra_seconds = max(ceil((user.subscription_expires_at - now).total_seconds()), 0)
    if extra_seconds:
        await settle_user_term(db, user_id, now)
        terms = await _load_segment_terms(db, user_id)
        terms = (*terms, TermSegment(extra_seconds))
        await _replace_segment_terms(db, user_id, terms)
        user.subscription_expires_at = None
        user.subscription_status = "inactive"
    else:
        _, terms, _held = await settle_user_term(db, user_id, now)
    total_remaining = sum(segment.seconds for segment in terms)
    if total_remaining <= 0 and user.subscription_expires_at is not None:
        total_remaining = max(ceil((user.subscription_expires_at - now).total_seconds()), 0)
    if not terms and total_remaining > 0:
        await _replace_segment_terms(db, user_id, (TermSegment(total_remaining),))
    user = await db.scalar(select(User).where(User.id == user_id).with_for_update()
                           .execution_options(populate_existing=True))
    user.subscription_frozen_seconds = total_remaining
    user.subscription_frozen_at = user.subscription_frozen_at or now
    user.subscription_status = "inactive"
    user.subscription_expires_at = None
    user.subscription_state_locked = True
    user.subscription_segments_accounted_at = now
    remnawave_id = user.remnawave_numeric_id
    intent_id = None
    if remnawave_id:
        intent_id = await stage_panel_update(
            db, user, {"remnawave_id": remnawave_id, "status": "DISABLED", "expire_at": now},
        )
    await db.commit()
    logger.info(
        "Subscription of user %s frozen: balance=%s frozen_seconds=%s",
        user_id, user.balance, user.subscription_frozen_seconds,
    )
    if intent_id is not None:
        try:
            await dispatch_panel_intents(db, [intent_id])
        except Exception as exc:
            logger.error(
                "Failed to disable the Remnawave profile of user %s while freezing the subscription: %s; "
                "the local freeze stands and the Remnawave sync retries",
                user_id, exc,
            )
    try:
        await user_notify.notify_subscription_frozen(user)
    except Exception as exc:
        logger.warning("Failed to send the subscription-frozen message to user %s: %s", user_id, exc)
    return FROZEN


async def _unfreeze(db: AsyncSession, user: User, now: datetime) -> str:
    from app.services.subscription_state import build_restore_baseline
    plan = await current_plan(db, user)
    restore_baseline = await build_restore_baseline(db, user)
    original = {
        "frozen_at": user.subscription_frozen_at,
        "frozen_seconds": user.subscription_frozen_seconds,
        "state_locked": user.subscription_state_locked,
        "status": user.subscription_status,
        "expires_at": user.subscription_expires_at,
        "accounted_at": user.subscription_segments_accounted_at,
    }
    user.subscription_frozen_at = None
    user.subscription_frozen_seconds = None
    user.subscription_state_locked = False
    user.subscription_segments_accounted_at = now
    terms = await _load_segment_terms(db, user.id)
    if not terms and original["frozen_seconds"]:
        terms = (TermSegment(max(original["frozen_seconds"], 0)),)
        await _replace_segment_terms(db, user.id, terms)
    held = await compute_held_gift_ids(db, {g for s in terms for g in s.gift_ids})
    await refresh_user_term_state(db, user, terms, held, now)
    new_expires = user.subscription_expires_at or now
    if user.device_addon_count and user.device_addon_expires_at is not None:
        user.device_addon_expires_at = new_expires
    user_id = user.id
    await db.commit()
    try:
        user = await provision_remnawave(
            db, user, expire_at=new_expires,
            traffic_limit_bytes=plan.traffic_limit_bytes if plan else None, plan=plan,
            baseline=restore_baseline, require_panel_success=True, ambiguous_is_error=True,
        )
    except remnawave.RemnawaveUnavailable as exc:
        # The panel write is ambiguous. Keep the locally unfrozen state and
        # the fenced delivery intent; the sweep must not resend it blindly.
        logger.error(
            "Unfreeze of subscription user %s has an ambiguous panel outcome and requires reconciliation: %s",
            user_id, exc,
        )
        return UNFROZEN
    except remnawave.RemnawaveError as exc:
        # Restore the frozen local state if the delivery transaction already
        # committed the cleared freeze; the next sweep safely retries a
        # confirmed rejection.
        await db.rollback()
        locked = await _lock_user(db, user_id)
        if locked is not None and locked.subscription_frozen_at is None:
            locked.subscription_frozen_at = original["frozen_at"] or now
            locked.subscription_frozen_seconds = original["frozen_seconds"]
            locked.subscription_state_locked = True
            locked.subscription_status = original["status"] or "inactive"
            locked.subscription_expires_at = None
            locked.subscription_segments_accounted_at = now
            await db.commit()
        logger.error(
            "Failed to unfreeze the subscription of user %s: %s; the balance hold sweep retries", user_id, exc,
        )
        return UNCHANGED
    logger.info("Subscription of user %s unfrozen: expires_at=%s", user_id, user.subscription_expires_at)
    try:
        await user_notify.notify_subscription_unfrozen(user)
    except Exception as exc:
        logger.warning("Failed to send the subscription-unfrozen message to user %s: %s", user_id, exc)
    return UNFROZEN


async def enforce_balance_hold(db: AsyncSession, user_id: int) -> str:
    await lock_accounting(db)
    now = datetime.now(timezone.utc)
    user = await _lock_user(db, user_id)
    if user is None:
        await db.commit()
        return UNCHANGED
    if user.balance < 0:
        if _has_running_term(user, now) or (
            user.subscription_frozen_at is not None and user.subscription_expires_at is not None
            and user.subscription_expires_at > now
        ):
            return await _freeze(db, user, now)
    elif is_frozen(user):
        # The payer's own debt is cleared; resume their recipient holds too
        # before deciding whether this user's subscription can unfreeze.
        await finish_buyer_hold_transition(db, user_id, None, now=now)
        return await _unfreeze(db, user, now)
    await db.commit()
    return UNCHANGED


def clear_freeze(user: User) -> None:
    user.subscription_frozen_at = None
    user.subscription_frozen_seconds = None
