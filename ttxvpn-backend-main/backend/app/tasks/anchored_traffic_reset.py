import logging
from datetime import datetime, timezone

from sqlalchemy import select

from app.database import AsyncSessionFactory
from app.models import Plan, User
from app.services import remnawave, traffic_reset
from app.services.user.provisioning import _apply_remnawave_data

logger = logging.getLogger(__name__)

PAGE_SIZE = 500


async def reset_due_traffic(db, now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    plan_cache: dict[str, Plan | None] = {}
    last_id = 0
    reset = 0
    while True:
        users = (await db.scalars(
            select(User)
            .where(
                User.id > last_id,
                User.subscription_status.in_(("active", "limited")),
                User.current_plan_name.isnot(None),
                User.traffic_reset_anchor_at.isnot(None),
                User.remnawave_numeric_id.isnot(None),
            )
            .order_by(User.id)
            .limit(PAGE_SIZE)
        )).all()
        if not users:
            break
        last_id = users[-1].id
        await db.commit()

        for user in users:
            plan_name = user.current_plan_name
            if plan_name not in plan_cache:
                plan_cache[plan_name] = await db.scalar(
                    select(Plan).where(Plan.name == plan_name).order_by(Plan.id).limit(1)
                )
                await db.commit()
            plan = plan_cache[plan_name]
            if plan is None or plan.traffic_reset_mode != traffic_reset.BILLING_CYCLE_MONTHLY:
                continue
            due = traffic_reset.due_billing_reset_at(user, now)
            if due is None:
                continue
            user_id = user.id
            remnawave_id = user.remnawave_numeric_id
            anchor = user.traffic_reset_anchor_at
            panel_user = None
            try:
                panel_user = await remnawave.reset_user_traffic(remnawave_id)
            except remnawave.RemnawaveNotFound:
                logger.warning(
                    "Traffic reset for user %s skipped: Remnawave profile %s is missing; "
                    "gap-fill will recreate it",
                    user_id, remnawave_id,
                )
            except remnawave.RemnawaveError as exc:
                logger.error(
                    "Traffic reset failed for user %s (due %s), will retry: %s",
                    user_id, due.isoformat(), exc,
                )
                continue

            current = await db.get(User, user_id, populate_existing=True)
            if (
                current is not None
                and current.traffic_reset_anchor_at == anchor
                and current.current_plan_name == plan_name
            ):
                if panel_user is not None:
                    _apply_remnawave_data(current, panel_user)
                current.traffic_reset_last_at = due
            await db.commit()
            reset += 1
    return reset


async def run_anchored_traffic_reset() -> None:
    async with AsyncSessionFactory() as db:
        reset = await reset_due_traffic(db)
    if reset:
        logger.info("Anchored traffic reset: cleared traffic for %d subscription(s)", reset)
