import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.database import AsyncSessionFactory
from app.models import Plan, User
from app.services import user_service
from app.services.plan_retention import PLAN_RETENTION

logger = logging.getLogger(__name__)

_GRACE = PLAN_RETENTION


def _cheapest_period_id(plan: Plan) -> int | None:
    if not plan.periods:
        return None
    return min(plan.periods, key=lambda p: p.price).id


async def run_archived_plan_downgrade_check() -> None:
    now = datetime.now(timezone.utc)

    async with AsyncSessionFactory() as db:
        archived_result = await db.execute(select(Plan).where(Plan.is_archived.is_(True)))
        archived_plans = {p.name: p for p in archived_result.scalars().all()}
        if not archived_plans:
            return

        candidates_result = await db.execute(
            select(User).where(
                User.current_plan_name.in_(archived_plans.keys()),
                User.subscription_expires_at.isnot(None),
                User.subscription_expires_at < now - _GRACE,
            )
        )
        candidates = candidates_result.scalars().all()
        if not candidates:
            return

        available_result = await db.execute(
            select(Plan)
            .options(selectinload(Plan.periods))
            .where(Plan.is_active.is_(True), Plan.is_archived.is_(False))
            .order_by(Plan.price)
        )
        available_plans = available_result.scalars().unique().all()

        moved = 0
        for user in candidates:
            target = next(
                (p for p in available_plans if user_service.plan_visible_to_user(p, user)), None
            )
            if target is None:
                continue
            user.current_plan_name = target.name
            user.current_plan_period_id = _cheapest_period_id(target)
            user.remnawave_description_synced = False
            moved += 1

        await db.commit()

    logger.info(
        "Archived-plan downgrade check: %d user(s) moved off an archived plan past grace", moved
    )
