import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionFactory
from app.models import User
from app.services import remnawave, traffic_reset
from app.services.renewal_period import current_plan
from app.services.user.identity import compute_remnawave_fields

logger = logging.getLogger(__name__)

EXPIRED_PLAN_RETENTION = timedelta(days=30)


def _plan_long_expired(user: User, now: datetime) -> bool:
    return (
        user.current_plan_name is not None
        and user.subscription_status != "active"
        and user.subscription_expires_at is not None
        and user.subscription_expires_at <= now - EXPIRED_PLAN_RETENTION
    )


async def _lock_if_still_expired(db: AsyncSession, user_id: int, now: datetime) -> User | None:
    user = await db.scalar(
        select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True)
    )
    if user is None or not _plan_long_expired(user, now):
        await db.commit()
        return None
    return user


async def _restore_plan_squads(db: AsyncSession, user_id: int, remnawave_id: int) -> None:
    user = await db.get(User, user_id, populate_existing=True)
    plan = await current_plan(db, user) if user is not None else None
    await db.commit()
    if plan is None:
        return
    squads = compute_remnawave_fields(plan, user)["active_internal_squads"]
    panel_status = "DISABLED" if user.is_banned or user.subscription_frozen_at is not None else "ACTIVE"
    try:
        await remnawave.update_user(
            remnawave_id=remnawave_id,
            status=panel_status,
            active_internal_squads=squads,
        )
    except remnawave.RemnawaveError as exc:
        logger.error(
            "Failed to restore plan squads for user %s after a concurrent renewal; "
            "the next Remnawave sync restores them: %s",
            user_id, exc,
        )


async def remove_long_expired_plans(db: AsyncSession, now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    candidate_ids = (await db.scalars(
        select(User.id).where(
            User.current_plan_name.isnot(None),
            User.subscription_status != "active",
            User.subscription_expires_at.isnot(None),
            User.subscription_expires_at <= now - EXPIRED_PLAN_RETENTION,
        )
    )).all()
    await db.commit()

    removed = 0
    for user_id in candidate_ids:
        user = await _lock_if_still_expired(db, user_id, now)
        if user is None:
            continue
        remnawave_id = user.remnawave_numeric_id
        await db.commit()

        if remnawave_id:
            try:
                await remnawave.update_user(
                    remnawave_id=remnawave_id,
                    status="DISABLED",
                    active_internal_squads=[],
                )
            except remnawave.RemnawaveNotFound:
                logger.warning(
                    "Remnawave profile for user %s (id=%s) not found while removing an expired plan; "
                    "clearing local plan state only",
                    user_id, remnawave_id,
                )
            except remnawave.RemnawaveError as exc:
                logger.error("Expired plan removal failed for user %s, will retry: %s", user_id, exc)
                continue

        user = await _lock_if_still_expired(db, user_id, now)
        if user is None:
            logger.warning("User %s renewed while the expired plan was being removed", user_id)
            if remnawave_id:
                await _restore_plan_squads(db, user_id, remnawave_id)
            continue
        user.current_plan_name = None
        user.current_plan_period_id = None
        user.device_addon_count = 0
        user.device_addon_expires_at = None
        user.device_addon_pending_count = None
        traffic_reset.clear_traffic_reset_anchor(user)
        await db.commit()
        removed += 1
    return removed


async def run_expired_plan_removal() -> None:
    async with AsyncSessionFactory() as db:
        removed = await remove_long_expired_plans(db)
    if removed:
        logger.info("Expired plan removal: cleared the plan of %d user(s) expired for 30+ days", removed)
