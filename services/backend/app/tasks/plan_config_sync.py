from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import logging

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import AsyncSessionFactory
from app.models import Plan, PlanSyncJob, User
from app.services import remnawave
from app.services.plan_sync import build_desired_plan_config, clear_planless_migration_overrides
from app.services.renewal_period import current_plan
from app.services.user.identity import compute_effective_traffic_limit_bytes, compute_remnawave_fields

logger = logging.getLogger(__name__)

_MAX_ERRORS = 100
_REPUSH_ATTEMPTS = 3


@dataclass(frozen=True)
class _SyncItem:
    user_id: int
    remnawave_numeric_id: int
    fields: dict
    traffic_limit_bytes: int | None
    cleanup_pending: bool
    snapshot: tuple


@dataclass(frozen=True)
class _Claim:
    job_id: int
    plan_id: int
    plan_name: str
    target_revision: int
    cursor_before: int
    batch: tuple[_SyncItem, ...]


def _sync_snapshot(user: User) -> tuple:
    return (
        user.current_plan_name,
        user.is_banned,
        user.subscription_frozen_at,
        user.subscription_status,
        user.traffic_limit_override_bytes,
        user.traffic_limit_override_permanent,
        user.traffic_limit_override_source,
        user.device_limit_override,
        user.device_limit_override_permanent,
        user.device_limit_override_source,
        user.device_addon_count,
        user.device_addon_expires_at,
        user.planless_migration_pending,
    )


async def _claim_batch(db: AsyncSession) -> _Claim | None:
    now = datetime.now(timezone.utc)
    result = await db.execute(
        select(PlanSyncJob)
        .where(
            PlanSyncJob.status.in_(('pending', 'running')),
            PlanSyncJob.next_attempt_at <= now,
        )
        .order_by(PlanSyncJob.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    job = result.scalar_one_or_none()
    if job is None:
        return None

    plan = await db.get(Plan, job.plan_id)
    if plan is None:
        job.status = "failed"
        job.errors = [*list(job.errors or []), {"error": "plan_not_found"}][-_MAX_ERRORS:]
        job.completed_at = now
        await db.commit()
        return None

    if job.target_revision != plan.config_revision:
        job.target_revision = plan.config_revision
        job.cursor_user_id = 0
        job.retry_count = 0

    target_revision = job.target_revision
    cursor_before = job.cursor_user_id
    users_result = await db.execute(
        select(User)
        .where(
            User.current_plan_name == plan.name,
            User.remnawave_numeric_id.isnot(None),
            User.id > cursor_before,
            or_(
                User.plan_config_revision < target_revision,
                User.planless_migration_pending.is_(True),
            ),
        )
        .order_by(User.id)
        .limit(settings.plan_sync_batch_size)
    )
    users = users_result.scalars().all()

    job.status = "running"
    job.started_at = job.started_at or now
    job.next_attempt_at = now
    job.attempted_count += len(users)

    batch: list[_SyncItem] = []
    for user in users:
        fields, traffic_limit_bytes, cleanup_pending = build_desired_plan_config(plan, user)
        batch.append(
            _SyncItem(
                user_id=user.id,
                remnawave_numeric_id=user.remnawave_numeric_id,
                fields=fields,
                traffic_limit_bytes=traffic_limit_bytes,
                cleanup_pending=cleanup_pending,
                snapshot=_sync_snapshot(user),
            )
        )

    await db.commit()

    if not batch:
        job.status = "completed"
        job.completed_at = now
        await db.commit()
        return None

    return _Claim(
        job_id=job.id,
        plan_id=plan.id,
        plan_name=plan.name,
        target_revision=target_revision,
        cursor_before=cursor_before,
        batch=tuple(batch),
    )


async def _push_one(db: AsyncSession, item: _SyncItem) -> dict:
    from app.services import panel_delivery
    payload = {
        "remnawave_id": item.remnawave_numeric_id,
        "traffic_limit_bytes": item.traffic_limit_bytes,
        **item.fields,
    }
    if item.traffic_limit_bytes is None:
        payload["clear_traffic_limit"] = True
    lock = await panel_delivery.acquire_user_panel_lock(db, item.user_id, wait=True)
    try:
        return await remnawave.update_user(**payload)
    finally:
        await panel_delivery.release_user_panel_lock(lock, item.user_id)


async def _finalize_batch(
    db: AsyncSession,
    claim: _Claim,
    responses: dict[int, dict],
    errors: list[dict],
) -> list[int]:
    now = datetime.now(timezone.utc)
    job_result = await db.execute(
        select(PlanSyncJob).where(PlanSyncJob.id == claim.job_id).with_for_update()
    )
    job = job_result.scalar_one_or_none()
    if job is None:
        return []

    latest_revision = await db.scalar(select(Plan.config_revision).where(Plan.id == claim.plan_id))
    if latest_revision is None:
        job.status = "failed"
        job.errors = [*list(job.errors or []), {"error": "plan_not_found"}][-_MAX_ERRORS:]
        job.completed_at = now
        await db.commit()
        return []

    users_result = await db.execute(
        select(User).where(User.id.in_(list(responses))).with_for_update().execution_options(populate_existing=True)
    ) if responses else None
    users_by_id = {user.id: user for user in users_result.scalars().all()} if users_result else {}
    applied = 0
    repush: list[int] = []
    for item in claim.batch:
        response = responses.get(item.user_id)
        if response is None:
            continue
        user = users_by_id.get(item.user_id)
        if user is None:
            continue
        if user.current_plan_name != claim.plan_name:
            repush.append(item.user_id)
            continue
        if _sync_snapshot(user) != item.snapshot:
            # The user changed locally while the old patch was in flight. Even
            # if the new local revision is already current, the stale panel
            # write must be repaired with the latest configuration.
            errors.append({"user_id": item.user_id, "error": "local_state_changed_during_sync"})
            repush.append(item.user_id)
            continue
        if user.plan_config_revision >= claim.target_revision and not (
            item.cleanup_pending and user.planless_migration_pending
        ):
            continue

        user.plan_config_revision = claim.target_revision
        user.traffic_limit_bytes = remnawave.normalize_panel_traffic_limit(
            response.get("trafficLimitBytes", item.traffic_limit_bytes)
        )
        user.remnawave_description = item.fields["description"]
        user.remnawave_description_synced = True
        if item.cleanup_pending:
            clear_planless_migration_overrides(user)
        applied += 1

    job.succeeded_count += applied
    job.failed_count += len(errors)
    if errors:
        job.errors = [*(job.errors or []), *errors][-_MAX_ERRORS:]

    if latest_revision != claim.target_revision:
        job.target_revision = latest_revision
        job.cursor_user_id = 0
        job.retry_count = 0
        job.status = "pending"
        job.next_attempt_at = now
        await db.commit()
        return repush

    if errors:
        job.retry_count += 1
        if job.retry_count <= settings.plan_sync_max_attempts:
            job.cursor_user_id = claim.cursor_before
            job.status = "pending"
            job.next_attempt_at = now + timedelta(
                seconds=settings.plan_sync_retry_delay_seconds * (2 ** (job.retry_count - 1))
            )
        else:
            job.status = "completed_with_errors"
            job.completed_at = now
    else:
        job.cursor_user_id = claim.batch[-1].user_id
        if len(claim.batch) < settings.plan_sync_batch_size:
            job.status = "completed"
            job.completed_at = now
        else:
            job.status = "pending"
            job.next_attempt_at = now

    await db.commit()
    return repush


def _remote_config_state(user: User) -> tuple:
    return (user.remnawave_numeric_id, user.is_banned, *_sync_snapshot(user))


async def _current_config_payload(db: AsyncSession, user_id: int) -> tuple[dict, tuple] | None:
    user = await db.scalar(select(User).where(User.id == user_id).execution_options(populate_existing=True))
    if user is None or user.remnawave_numeric_id is None:
        await db.commit()
        return None
    plan = await current_plan(db, user)
    if plan is None:
        payload = {"remnawave_id": user.remnawave_numeric_id, "active_internal_squads": []}
    else:
        traffic_limit_bytes = compute_effective_traffic_limit_bytes(plan, user)
        payload = {
            "remnawave_id": user.remnawave_numeric_id,
            "traffic_limit_bytes": traffic_limit_bytes,
            **compute_remnawave_fields(plan, user),
        }
        if traffic_limit_bytes is None:
            payload["clear_traffic_limit"] = True
    state = _remote_config_state(user)
    await db.commit()
    return payload, state


async def _repush_current_config(db: AsyncSession, user_id: int) -> None:
    for _ in range(_REPUSH_ATTEMPTS):
        prepared = await _current_config_payload(db, user_id)
        if prepared is None:
            return
        payload, pushed_state = prepared
        from app.services import panel_delivery
        lock = await panel_delivery.acquire_user_panel_lock(db, user_id, wait=True)
        try:
            await remnawave.update_user(**payload)
        except remnawave.RemnawaveError as exc:
            logger.warning(
                "Plan config re-push failed for user %s; Remnawave drift repair restores it: %s",
                user_id, exc,
            )
            return
        finally:
            await panel_delivery.release_user_panel_lock(lock, user_id)
        current = await db.scalar(select(User).where(User.id == user_id).execution_options(populate_existing=True))
        state = _remote_config_state(current) if current is not None else None
        await db.commit()
        if state == pushed_state:
            logger.info("Plan config sync re-pushed the current config of user %s after a plan change", user_id)
            return
    logger.warning(
        "Plan config of user %s kept changing during %d re-pushes; Remnawave drift repair restores it",
        user_id, _REPUSH_ATTEMPTS,
    )


async def _process_one_batch(db: AsyncSession) -> None:
    claim = await _claim_batch(db)
    if claim is None:
        return

    responses: dict[int, dict] = {}
    errors: list[dict] = []
    for item in claim.batch:
        try:
            responses[item.user_id] = await _push_one(db, item)
        except remnawave.RemnawaveError as exc:
            logger.warning(
                "Plan config sync failed for user %s (plan=%s): %s",
                item.user_id, claim.plan_name, exc,
            )
            errors.append({"user_id": item.user_id, "error": str(exc)[:500]})
        except Exception as exc:  # noqa: BLE001
            logger.exception("Unexpected plan config sync failure for user %s", item.user_id)
            errors.append({"user_id": item.user_id, "error": str(exc)[:500]})

    repush = await _finalize_batch(db, claim, responses, errors)
    for user_id in repush:
        await _repush_current_config(db, user_id)


async def run_plan_config_sync() -> None:
    async with AsyncSessionFactory() as db:
        try:
            await _process_one_batch(db)
        except Exception:
            await db.rollback()
            logger.exception("Plan config sync tick failed")
