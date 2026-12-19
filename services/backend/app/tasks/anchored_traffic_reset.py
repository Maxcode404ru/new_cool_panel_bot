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
    plan_cache: dict[str, str | None] = {}
    last_id = 0
    reset = 0
    while True:
        users = (await db.execute(
            select(
                User.id,
                User.current_plan_name,
                User.traffic_reset_anchor_at,
                User.traffic_reset_last_at,
                User.remnawave_numeric_id,
            )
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
                    select(Plan.traffic_reset_mode).where(Plan.name == plan_name)
                    .order_by(Plan.id).limit(1)
                )
                await db.commit()
            plan_mode = plan_cache[plan_name]
            if plan_mode != traffic_reset.BILLING_CYCLE_MONTHLY:
                continue
            user_id = user.id
            remnawave_id = user.remnawave_numeric_id
            anchor = user.traffic_reset_anchor_at
            due = traffic_reset.scheduled_reset_at_or_before(anchor, now)
            if due is None:
                continue
            if user.traffic_reset_last_at is not None and user.traffic_reset_last_at >= due:
                continue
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

            from app.services import remnawave_profile_cleanup
            from app.services.subscription_segments import lock_accounting

            await lock_accounting(db)
            current = await db.scalar(
                select(User).where(User.id == user_id).with_for_update()
                .execution_options(populate_existing=True)
            )
            applied = False
            if (
                current is not None
                and current.merged_into_user_id is None
                and current.traffic_reset_anchor_at == anchor
                and current.current_plan_name == plan_name
                and current.remnawave_numeric_id == remnawave_id
            ):
                if panel_user is not None:
                    if (
                        not isinstance(panel_user, dict)
                        or remnawave_profile_cleanup.valid_profile_id(panel_user.get("id")) != remnawave_id
                        or not await remnawave_profile_cleanup.profile_identity_application_allowed(
                            db, user=current, raw=panel_user,
                        )
                    ):
                        await db.commit()
                        continue
                    _apply_remnawave_data(current, panel_user)
                current.traffic_reset_last_at = due
                applied = True
            await db.commit()
            if applied:
                reset += 1
    return reset


async def run_anchored_traffic_reset() -> None:
    async with AsyncSessionFactory() as db:
        reset = await reset_due_traffic(db)
    if reset:
        logger.info("Anchored traffic reset: cleared traffic for %d subscription(s)", reset)
