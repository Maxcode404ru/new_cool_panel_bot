import logging
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionFactory
from app.models import BulkActionJob, Plan, Privilege, User
from app.services import remnawave, telegram_auth, user_service
from app.services.user_filter import build_user_filter

logger = logging.getLogger(__name__)

_MAX_ERRORS = 100
ACTION_TYPES = (
    "add_days", "remove_days", "change_plan", "remove_plan",
    "grant_discount", "set_privilege", "ban",
)


async def count_matched_users(db: AsyncSession, filter_params: dict) -> int:
    from sqlalchemy import func

    query = build_user_filter(
        plan_ids=filter_params.get("plan_ids"),
        privilege_ids=filter_params.get("privilege_ids"),
        campaign_ids=filter_params.get("campaign_ids"),
        statuses=filter_params.get("statuses"),
    )
    result = await db.execute(select(func.count()).select_from(query.subquery()))
    return result.scalar_one()


async def _apply_one(
    db: AsyncSession, user: User, action: dict, *, actor_is_owner: bool = False,
) -> None:
    action_type = action["type"]
    params = action.get("params", {})

    if action_type == "add_days":
        await user_service.add_subscription_days(db, user, int(params["days"]))
    elif action_type == "remove_days":
        await user_service.deduct_subscription_days(db, user, int(params["days"]))
    elif action_type == "change_plan":
        plan = await db.get(Plan, int(params["plan_id"]))
        if plan is None:
            raise ValueError(f"Plan {params['plan_id']} not found")
        await user_service.change_user_plan(db, user, plan)
    elif action_type == "remove_plan":
        await user_service.remove_user_plan(db, user)
    elif action_type == "grant_discount":
        expires_at = params.get("expires_at")
        user_service.grant_personal_discount(
            user,
            percent=int(params["percent"]),
            plan_id=params.get("plan_id"),
            expires_at=datetime.fromisoformat(expires_at) if expires_at else None,
        )
        await db.commit()
    elif action_type == "set_privilege":
        privilege = await db.get(Privilege, int(params["privilege_id"]))
        if privilege is None:
            raise ValueError(f"Privilege {params['privilege_id']} not found")
        await user_service.set_user_privilege(db, user, privilege)
    elif action_type == "ban":
        await user_service.ban_user(
            db, user, reason=params.get("reason"), until=None,
            banned_by_user_id=None, actor_is_owner=actor_is_owner,
        )
    else:
        raise ValueError(f"Unknown bulk action type: {action_type}")


async def run_bulk_action(job_id: int) -> None:
    async with AsyncSessionFactory() as db:
        job = await db.get(BulkActionJob, job_id)
        if job is None:
            logger.error("Bulk action job %s not found", job_id)
            return
        job.status = "running"
        await db.commit()

        query = build_user_filter(
            plan_ids=job.filter.get("plan_ids"),
            privilege_ids=job.filter.get("privilege_ids"),
            campaign_ids=job.filter.get("campaign_ids"),
            statuses=job.filter.get("statuses"),
        ).with_only_columns(User.id)
        result = await db.execute(query)
        user_ids = list(result.scalars().all())
        action = job.action
        actor_is_owner = False
        if job.actor_user_id is not None:
            actor = await db.get(User, job.actor_user_id)
            actor_is_owner = bool(
                actor is not None and actor.telegram_id is not None
                and telegram_auth.is_admin_telegram_id(actor.telegram_id)
            )
        job.matched_count = len(user_ids)
        await db.commit()

        succeeded = 0
        errors: list[dict] = []
        for user_id in user_ids:
            try:
                locked = (
                    await db.execute(
                        select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True)
                    )
                ).scalar_one_or_none()
                if locked is None:
                    continue
                await _apply_one(db, locked, action, actor_is_owner=actor_is_owner)
                succeeded += 1
            except (
                remnawave.RemnawaveError, ValueError, user_service.CannotBanOwner,
                user_service.CannotModifyEmployee,
            ) as exc:
                await db.rollback()
                if len(errors) < _MAX_ERRORS:
                    errors.append({"user_id": user_id, "error": str(exc)})
            except Exception as exc:  # noqa: BLE001 — a bulk job must never abort mid-batch
                await db.rollback()
                logger.exception("Unexpected error applying bulk action to user %s", user_id)
                if len(errors) < _MAX_ERRORS:
                    errors.append({"user_id": user_id, "error": str(exc)})

        job.succeeded_count = succeeded
        job.failed_count = len(user_ids) - succeeded
        job.errors = errors
        job.status = "completed" if job.failed_count == 0 else "completed_with_errors"
        job.completed_at = datetime.now(timezone.utc)
        await db.commit()

    logger.info(
        "Bulk action job %s complete: matched=%d succeeded=%d failed=%d",
        job_id, len(user_ids), succeeded, job.failed_count,
    )
