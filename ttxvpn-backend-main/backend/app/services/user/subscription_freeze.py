import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User
from app.services import remnawave, user_notify
from app.services.renewal_period import current_plan
from app.services.user.provisioning import provision_remnawave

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


async def _disable_panel_profile(user_id: int, remnawave_id: int | None, now: datetime) -> None:
    if not remnawave_id:
        return
    try:
        await remnawave.update_user(remnawave_id=remnawave_id, status="DISABLED", expire_at=now)
    except remnawave.RemnawaveNotFound:
        logger.warning(
            "Remnawave profile for user %s (id=%s) not found while freezing the subscription", user_id, remnawave_id,
        )
    except remnawave.RemnawaveError as exc:
        logger.error(
            "Failed to disable the Remnawave profile of user %s while freezing the subscription: %s; "
            "the local freeze stands and the Remnawave sync retries",
            user_id, exc,
        )


async def _freeze(db: AsyncSession, user: User, now: datetime) -> str:
    remaining_seconds = max(int((user.subscription_expires_at - now).total_seconds()), 0)
    user.subscription_frozen_seconds = (user.subscription_frozen_seconds or 0) + remaining_seconds
    user.subscription_frozen_at = user.subscription_frozen_at or now
    user.subscription_status = "inactive"
    user.subscription_expires_at = None
    user.subscription_state_locked = True
    user_id, remnawave_id = user.id, user.remnawave_numeric_id
    await db.commit()
    await db.refresh(user)
    logger.info(
        "Subscription of user %s frozen: balance=%s frozen_seconds=%s",
        user_id, user.balance, user.subscription_frozen_seconds,
    )
    await _disable_panel_profile(user_id, remnawave_id, now)
    try:
        await user_notify.notify_subscription_frozen(user)
    except Exception as exc:
        logger.warning("Failed to send the subscription-frozen message to user %s: %s", user_id, exc)
    return FROZEN


async def _unfreeze(db: AsyncSession, user: User, now: datetime) -> str:
    plan = await current_plan(db, user)
    new_expires = now + timedelta(seconds=user.subscription_frozen_seconds or 0)
    user.subscription_frozen_at = None
    user.subscription_frozen_seconds = None
    user.subscription_state_locked = False
    if user.device_addon_count and user.device_addon_expires_at is not None:
        user.device_addon_expires_at = new_expires
    user_id = user.id
    try:
        await provision_remnawave(
            db, user, expire_at=new_expires,
            traffic_limit_bytes=plan.traffic_limit_bytes if plan else None, plan=plan,
        )
    except remnawave.RemnawaveError as exc:
        await db.rollback()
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
    now = datetime.now(timezone.utc)
    user = await _lock_user(db, user_id)
    if user is None:
        await db.commit()
        return UNCHANGED
    if user.balance < 0:
        if _has_running_term(user, now):
            return await _freeze(db, user, now)
    elif is_frozen(user):
        return await _unfreeze(db, user, now)
    await db.commit()
    return UNCHANGED


def clear_freeze(user: User) -> None:
    user.subscription_frozen_at = None
    user.subscription_frozen_seconds = None
