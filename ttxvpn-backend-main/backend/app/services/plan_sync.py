from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Plan, PlanSyncJob, User
from app.services.user.identity import (
    compute_effective_traffic_limit_bytes,
    compute_remnawave_fields,
)


def remnawave_plan_config_signature(plan: Plan) -> tuple:
    return (
        plan.traffic_limit_bytes,
        plan.device_limit_default,
        plan.device_limit_max,
        plan.traffic_reset_mode,
        tuple(sorted(plan.squad_ids or [])),
        plan.plan_type,
        plan.name_ru,
    )


def plan_config_changed(plan: Plan, before_signature: tuple) -> bool:
    return remnawave_plan_config_signature(plan) != before_signature


async def enqueue_plan_sync(db: AsyncSession, plan: Plan) -> PlanSyncJob:
    result = await db.execute(
        select(PlanSyncJob)
        .where(
            PlanSyncJob.plan_id == plan.id,
            PlanSyncJob.status.in_(("pending", "running")),
        )
        .with_for_update()
    )
    job = result.scalar_one_or_none()
    if job is not None:
        return job

    job = PlanSyncJob(plan_id=plan.id, target_revision=plan.config_revision)
    db.add(job)
    return job


def _migration_override_can_be_cleared(source: str | None) -> bool:
    return source in (None, "migration")


def clear_planless_migration_overrides(user: User) -> None:
    if _migration_override_can_be_cleared(user.traffic_limit_override_source):
        user.traffic_limit_override_bytes = None
        user.traffic_limit_override_permanent = False
        user.traffic_limit_override_source = None
    if _migration_override_can_be_cleared(user.device_limit_override_source):
        user.device_limit_override = None
        user.device_limit_override_permanent = False
        user.device_limit_override_source = None
    user.planless_migration_pending = False


def build_desired_plan_config(plan: Plan, user: User) -> tuple[dict, int | None, bool]:
    cleanup_pending = bool(user.planless_migration_pending and user.current_plan_name)
    ignore_device_override = cleanup_pending and _migration_override_can_be_cleared(
        user.device_limit_override_source
    )
    ignore_traffic_override = cleanup_pending and _migration_override_can_be_cleared(
        user.traffic_limit_override_source
    )
    fields = compute_remnawave_fields(
        plan,
        user,
        ignore_device_limit_override=ignore_device_override,
    )
    traffic_limit_bytes = compute_effective_traffic_limit_bytes(
        plan,
        user,
        ignore_traffic_limit_override=ignore_traffic_override,
    )
    return fields, traffic_limit_bytes, cleanup_pending
