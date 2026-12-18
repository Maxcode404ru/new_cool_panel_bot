import logging
from datetime import datetime, timezone

from sqlalchemy import and_, or_, select

from app.database import AsyncSessionFactory
from app.models import User
from app.services.user import subscription_freeze

logger = logging.getLogger(__name__)

_SWEEP_PAGE_SIZE = 200


async def sweep_balance_holds(now: datetime | None = None) -> dict[str, int]:
    now = now or datetime.now(timezone.utc)
    counts = {subscription_freeze.FROZEN: 0, subscription_freeze.UNFROZEN: 0}
    cursor_id = 0
    while True:
        async with AsyncSessionFactory() as db:
            user_ids = (
                await db.scalars(
                    select(User.id)
                    .where(
                        User.id > cursor_id,
                        or_(
                            and_(
                                User.balance < 0,
                                User.subscription_status == "active",
                                User.subscription_expires_at > now,
                            ),
                            and_(User.subscription_frozen_at.is_not(None), User.balance >= 0),
                        ),
                    )
                    .order_by(User.id)
                    .limit(_SWEEP_PAGE_SIZE)
                )
            ).all()
            await db.commit()
            if not user_ids:
                break
            for user_id in user_ids:
                cursor_id = user_id
                try:
                    outcome = await subscription_freeze.enforce_balance_hold(db, user_id)
                except Exception:
                    await db.rollback()
                    logger.exception("Balance hold enforcement failed for user %s", user_id)
                    continue
                if outcome in counts:
                    counts[outcome] += 1
    return counts


async def run_balance_hold_sweep() -> None:
    counts = await sweep_balance_holds()
    if any(counts.values()):
        logger.info(
            "Balance hold sweep: froze %d and unfroze %d subscription(s)",
            counts[subscription_freeze.FROZEN], counts[subscription_freeze.UNFROZEN],
        )
