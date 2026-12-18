import asyncio
import logging
import time
from collections import Counter
from contextlib import suppress
from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import delete, func, insert, or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError, TimeoutError as SQLAlchemyTimeoutError

from app.config import settings
from app.database import AsyncSessionFactory
from app.models import (
    Plan,
    RemnawaveHwidDeviceStage,
    RemnawaveNode,
    RemnawavePanelUserStage,
    RemnawaveSquad,
    RemnawaveSystemStats,
    RemnawaveSyncRun,
    RemnawaveUserDevice,
    RemnawaveUserIp,
    RemnawaveUserIpStage,
    User,
)
from app.services import notify, remnawave, remnawave_profiles
from app.services.plan_sync import (
    build_desired_plan_config,
    clear_planless_migration_overrides,
    enqueue_plan_sync,
)
from app.services.user.provisioning import apply_remnawave_data_keeping_term, users_with_unconfirmed_autopay_term
from app.services.user_service import _apply_remnawave_data

logger = logging.getLogger(__name__)

_sync_in_progress: bool = False
_remnawave_circuit_open = False
_recovery_probe_task: asyncio.Task | None = None


def sync_in_progress() -> bool:
    return _sync_in_progress


def remnawave_sync_blocked() -> bool:
    return _remnawave_circuit_open


def _safe_exception_detail(exc: Exception) -> str:
    if not isinstance(exc, SQLAlchemyError):
        return str(exc)

    original = getattr(exc, "orig", None)
    sqlstate = getattr(original, "sqlstate", None) or getattr(original, "pgcode", None)
    if (
        isinstance(sqlstate, str)
        and len(sqlstate) == 5
        and all(character in "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ" for character in sqlstate)
    ):
        return f"{type(exc).__name__} SQLSTATE={sqlstate}"
    return type(exc).__name__


async def _recovery_probe_loop() -> None:
    global _remnawave_circuit_open, _recovery_probe_task
    interval = max(settings.remnawave_health_check_interval, 1)
    try:
        while _remnawave_circuit_open:
            await asyncio.sleep(interval)
            online, version = await remnawave.ping()
            if online:
                _remnawave_circuit_open = False
                logger.info(
                    "Remnawave recovery probe succeeded%s; scheduled sync resumed",
                    f" (v{version})" if version else "",
                )
                return
            logger.warning(
                "Remnawave recovery probe failed; retrying in %d seconds",
                interval,
            )
    except asyncio.CancelledError:
        raise
    finally:
        _recovery_probe_task = None


async def _open_remnawave_circuit(step: str, exc: remnawave.RemnawaveUnavailable) -> None:
    global _remnawave_circuit_open, _recovery_probe_task
    if not _remnawave_circuit_open:
        _remnawave_circuit_open = True
        logger.warning(
            "Remnawave circuit opened: step=%s kind=%s error=%s; recovery probe will run every %d seconds",
            step,
            exc.kind,
            str(exc) or type(exc).__name__,
            max(settings.remnawave_health_check_interval, 1),
        )
    if _recovery_probe_task is None or _recovery_probe_task.done():
        _recovery_probe_task = asyncio.create_task(_recovery_probe_loop())


async def stop_recovery_probe() -> None:
    global _remnawave_circuit_open, _recovery_probe_task
    _remnawave_circuit_open = False
    task = _recovery_probe_task
    if task is not None and not task.done():
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
    _recovery_probe_task = None


async def _plan_by_name(db, name: str) -> Plan | None:
    return await db.scalar(
        select(Plan).where(Plan.name == name).order_by(Plan.id).limit(1)
    )


async def _gap_fill_provisioning(db) -> int:
    return await remnawave_profiles.restore_missing_profiles(db)


async def run_startup_profile_restore() -> int:
    """Restore missing Remnawave profiles once on scheduler start, in ascending DB id order."""
    try:
        async with AsyncSessionFactory() as db:
            created = await remnawave_profiles.restore_missing_profiles(db)
        if created:
            logger.info("Startup Remnawave profile restore created %d profile(s)", created)
        return created
    except remnawave.RemnawaveUnavailable as exc:
        logger.warning("Startup Remnawave profile restore deferred: %s", type(exc).__name__)
        return 0
    except Exception as exc:  # noqa: BLE001
        logger.error("Startup Remnawave profile restore failed: %s", type(exc).__name__)
        return 0


async def _prune_missing_plan_squads(db) -> int:
    panel_squads = remnawave.normalize_squad_uuids(await remnawave.get_internal_squads())
    if not panel_squads:
        logger.warning("Remnawave sync: the panel returned no internal squads; plan squads are left unchanged")
        return 0

    candidates = (await db.execute(select(Plan.id, Plan.squad_ids).order_by(Plan.id))).all()
    await db.commit()
    pruned = 0
    for plan_id, squad_ids in candidates:
        if not set(squad_ids or []) - panel_squads:
            continue
        plan = await db.scalar(
            select(Plan)
            .where(Plan.id == plan_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        current = list(plan.squad_ids or []) if plan is not None else []
        kept = [squad_uuid for squad_uuid in current if squad_uuid in panel_squads]
        removed = [squad_uuid for squad_uuid in current if squad_uuid not in panel_squads]
        if not removed:
            await db.commit()
            continue
        if not kept:
            await db.commit()
            logger.error(
                "Plan %r (id=%s) keeps squads %s missing on the Remnawave panel because removing them would "
                "leave the plan without squads; choose new plan squads in the admin panel",
                plan.name, plan.id, ", ".join(removed),
            )
            continue

        plan.squad_ids = kept
        plan.config_revision += 1
        await enqueue_plan_sync(db, plan)
        await db.commit()
        pruned += 1
        logger.warning(
            "Remnawave sync: removed squads %s missing on the panel from plan %r (id=%s); %d squads remain",
            ", ".join(removed), plan.name, plan.id, len(kept),
        )
        try:
            await notify.notify_plan_squads_removed(plan.name, removed, kept)
        except Exception as exc:
            logger.error("Failed to send plan-squads-removed notification: %s", exc)
    return pruned


SYNC_PAGE_SIZE = 500

_PANEL_FIELDS = (
    "id", "username", "telegramId", "email", "shortUuid", "subscriptionUrl",
    "vlessUuid", "trojanPassword", "ssPassword", "status", "expireAt", "createdAt",
    "trafficLimitBytes", "userTraffic", "description", "activeInternalSquads",
    "hwidDeviceLimit", "trafficLimitStrategy", "tag",
)


def _compact_panel_user(raw: dict) -> dict:
    return {key: raw[key] for key in _PANEL_FIELDS if key in raw}


async def _iter_linked_users(db, run_id: UUID, *, require_plan: bool = False):
    last_id = 0
    while True:
        conditions = [User.remnawave_numeric_id.isnot(None), User.id > last_id]
        if require_plan:
            conditions.append(User.current_plan_name.isnot(None))
        result = await db.execute(
            select(User, RemnawavePanelUserStage.payload)
            .join(
                RemnawavePanelUserStage,
                (RemnawavePanelUserStage.run_id == run_id)
                & (RemnawavePanelUserStage.remnawave_user_id == User.remnawave_numeric_id),
            )
            .where(*conditions)
            .order_by(User.id)
            .limit(SYNC_PAGE_SIZE)
        )
        page = result.all()
        if not page:
            return
        last_id = page[-1][0].id
        for user, panel_payload in page:
            yield user, panel_payload
        await db.commit()


BULK_PULL_PAGE_SIZE = 200
HWID_PAGE_SIZE = 500
IP_STAGE_BATCH_SIZE = 500


class IncompleteRemnawaveSnapshot(RuntimeError):
    pass


async def _lock_sync_run_for_publish(db, run_id: UUID) -> None:
    found_id = await db.scalar(
        select(RemnawaveSyncRun.id)
        .where(RemnawaveSyncRun.id == run_id)
        .with_for_update()
    )
    if found_id is None:
        raise IncompleteRemnawaveSnapshot(
            f"Staging run {run_id} is missing; preserving the existing Remnawave cache"
        )


async def _stage_panel_snapshot(db, run_id: UUID) -> int:
    staged = 0
    async for panel_page in remnawave.iter_all_users(size=1000):
        rows = [
            {
                "run_id": run_id,
                "remnawave_user_id": raw["id"],
                "payload": _compact_panel_user(raw),
            }
            for raw in panel_page
        ]
        if rows:
            stage_table = RemnawavePanelUserStage.__table__
            statement = pg_insert(stage_table)
            statement = statement.on_conflict_do_update(
                index_elements=[
                    stage_table.c.run_id,
                    stage_table.c.remnawave_user_id,
                ],
                set_={"payload": statement.excluded.payload},
            )
            await db.execute(statement, rows)
            staged += len(rows)
        await db.commit()
    return staged


async def _create_sync_run(db, *, cleanup_stale: bool = False) -> UUID:
    if cleanup_stale:
        await db.execute(
            delete(RemnawaveSyncRun).where(
                RemnawaveSyncRun.created_at < func.now() - text("INTERVAL '1 day'")
            )
        )
        await db.commit()
    run_id = uuid4()
    db.add(RemnawaveSyncRun(id=run_id))
    await db.commit()
    return run_id


async def _cleanup_sync_run(db, run_id: UUID) -> None:
    await db.rollback()
    await db.execute(delete(RemnawaveSyncRun).where(RemnawaveSyncRun.id == run_id))
    await db.commit()


async def _cleanup_owned_sync_run(db, run_id: UUID) -> None:
    try:
        await _cleanup_sync_run(db, run_id)
    except Exception as exc:
        logger.error("Remnawave sync: failed to clean staging run %s: %s", run_id, _safe_exception_detail(exc))


async def _database_clock(db) -> datetime:
    value = await db.scalar(select(func.clock_timestamp()))
    await db.commit()
    return value


async def _apply_panel_snapshot(db, run_id: UUID, snapshot_started_at: datetime) -> None:
    last_id = 0
    seen = skipped_locked = skipped_fresh = 0
    while True:
        page_ids = (await db.scalars(
            select(User.id)
            .where(User.remnawave_numeric_id.isnot(None), User.id > last_id)
            .order_by(User.id)
            .limit(BULK_PULL_PAGE_SIZE)
        )).all()
        if not page_ids:
            break
        last_id = page_ids[-1]
        users = (await db.scalars(
            select(User)
            .where(User.id.in_(page_ids))
            .order_by(User.id)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )).all()
        skipped_locked += len(page_ids) - len(users)
        panel_rows = await db.execute(
            select(RemnawavePanelUserStage.remnawave_user_id, RemnawavePanelUserStage.payload).where(
                RemnawavePanelUserStage.run_id == run_id,
                RemnawavePanelUserStage.remnawave_user_id.in_(
                    [user.remnawave_numeric_id for user in users]
                ),
            )
        ) if users else None
        rw_by_id = {
            remnawave_user_id: payload
            for remnawave_user_id, payload in panel_rows.all()
        } if panel_rows is not None else {}
        unconfirmed_term = await users_with_unconfirmed_autopay_term(db, [user.id for user in users])
        for user in users:
            seen += 1
            rw_data = rw_by_id.get(user.remnawave_numeric_id)
            if not rw_data:
                continue
            if user.updated_at is not None and user.updated_at >= snapshot_started_at:
                skipped_fresh += 1
                continue
            if user.id in unconfirmed_term:
                apply_remnawave_data_keeping_term(user, rw_data)
            else:
                _apply_remnawave_data(user, rw_data)
        await db.commit()

    panel_count = await db.scalar(
        select(func.count()).select_from(RemnawavePanelUserStage).where(
            RemnawavePanelUserStage.run_id == run_id
        )
    ) or 0
    await db.commit()
    logger.info(
        "Remnawave sync: traffic/expiry pull complete, %d local users against %d panel profiles; "
        "%d locked and %d changed after the snapshot are left for the next run",
        seen, panel_count, skipped_locked, skipped_fresh,
    )


async def _bulk_pull(db) -> int:
    run_id = await _create_sync_run(db)
    try:
        snapshot_started_at = await _database_clock(db)
        staged = await _stage_panel_snapshot(db, run_id)
        await _apply_panel_snapshot(db, run_id, snapshot_started_at)
        return staged
    finally:
        await _cleanup_owned_sync_run(db, run_id)


def _drift_guard_state(user: User) -> tuple:
    return (
        user.remnawave_numeric_id,
        user.current_plan_name,
        user.subscription_status,
        user.is_banned,
        user.subscription_frozen_at,
        user.subscription_state_locked,
        user.traffic_limit_override_bytes,
        user.traffic_limit_override_permanent,
        user.traffic_limit_override_source,
        user.device_limit_override,
        user.device_limit_override_permanent,
        user.device_limit_override_source,
        user.device_addon_count,
        user.device_addon_expires_at,
        user.planless_migration_pending,
        user.plan_config_revision,
        user.remnawave_description,
        user.remnawave_description_synced,
    )


async def _push_plan_drift(db, run_id: UUID) -> int:
    plan_cache: dict[str, Plan | None] = {}
    panel_squads: set[str] | None = None
    missing_squads_by_plan: dict[int, set[str]] = {}
    skipped_by_plan: Counter[int] = Counter()
    updated = 0
    async for user, rw_data in _iter_linked_users(db, run_id, require_plan=True):
        plan = plan_cache.get(user.current_plan_name)
        if user.current_plan_name not in plan_cache:
            plan = await _plan_by_name(db, user.current_plan_name)
            plan_cache[user.current_plan_name] = plan
        if not plan:
            continue

        desired, desired_traffic_limit, cleanup_pending = build_desired_plan_config(plan, user)
        description = desired["description"]
        description_matches = rw_data.get("description") == description
        description_state_changed = False
        if description_matches:
            if (
                user.remnawave_description != description
                or not user.remnawave_description_synced
            ):
                user.remnawave_description = description
                user.remnawave_description_synced = True
                description_state_changed = True
        elif user.remnawave_description_synced:
            user.remnawave_description_synced = False
            description_state_changed = True

        config_drift = False
        desired_squads: set[str] = set()
        if user.subscription_status == "active":
            current_squads = remnawave.normalize_squad_uuids(rw_data.get("activeInternalSquads"))
            desired_squads = set(desired["active_internal_squads"])
            config_drift = (
                current_squads != desired_squads
                or rw_data.get("hwidDeviceLimit") != desired["hwid_device_limit"]
                or not remnawave.traffic_limit_matches(
                    rw_data.get("trafficLimitBytes"), desired_traffic_limit
                )
                or rw_data.get("trafficLimitStrategy") != desired["traffic_limit_strategy"]
                or rw_data.get("tag") != desired["tag"]
            )

        if config_drift and desired_squads:
            if panel_squads is None:
                await db.commit()
                panel_squads = remnawave.normalize_squad_uuids(await remnawave.get_internal_squads())
            missing_squads = desired_squads - panel_squads
            if missing_squads:
                missing_squads_by_plan.setdefault(plan.id, set()).update(missing_squads)
                skipped_by_plan[plan.id] += 1
                if description_state_changed:
                    await db.commit()
                continue

        if not config_drift and description_matches:
            if user.subscription_status == "active" and user.plan_config_revision < plan.config_revision:
                if cleanup_pending:
                    clear_planless_migration_overrides(user)
                user.plan_config_revision = plan.config_revision
            if description_state_changed:
                await db.commit()
            continue

        try:
            guard_state = _drift_guard_state(user)
            plan_guard = (plan.id, plan.name, plan.config_revision, tuple(plan.squad_ids or []))
            await db.commit()
            patch = dict(desired) if config_drift else {"description": description}
            if config_drift:
                patch["traffic_limit_bytes"] = desired_traffic_limit
                if desired_traffic_limit is None:
                    patch["clear_traffic_limit"] = True
            from app.services import panel_delivery
            lock = await panel_delivery.acquire_user_panel_lock(db, user.id, wait=True)
            try:
                fresh = await db.scalar(select(User).where(User.id == user.id)
                                        .execution_options(populate_existing=True))
                fresh_plan = await db.scalar(select(Plan).where(Plan.id == plan.id)
                                             .execution_options(populate_existing=True))
                fresh_plan_guard = (
                    (fresh_plan.id, fresh_plan.name, fresh_plan.config_revision,
                     tuple(fresh_plan.squad_ids or []))
                    if fresh_plan is not None else None
                )
                await db.commit()
                if (fresh is None or _drift_guard_state(fresh) != guard_state
                        or fresh_plan_guard != plan_guard):
                    # A newer local operation changed this user or plan while
                    # the drift patch was being prepared. Never overwrite it
                    # on the panel with a stale configuration.
                    continue
                response = await remnawave.update_user(remnawave_id=user.remnawave_numeric_id, **patch)
            finally:
                await panel_delivery.release_user_panel_lock(lock, user.id)
            updated += 1
            fresh = await db.scalar(select(User).where(User.id == user.id)
                                    .execution_options(populate_existing=True))
            fresh_plan = await db.scalar(select(Plan).where(Plan.id == plan.id)
                                         .execution_options(populate_existing=True))
            post_plan_guard = (
                (fresh_plan.id, fresh_plan.name, fresh_plan.config_revision,
                 tuple(fresh_plan.squad_ids or []))
                if fresh_plan is not None else None
            )
            if (fresh is not None and _drift_guard_state(fresh) == guard_state
                    and post_plan_guard == plan_guard):
                if not description_matches:
                    fresh.remnawave_description = description
                    fresh.remnawave_description_synced = True
                if config_drift and fresh.subscription_status == "active":
                    fresh.plan_config_revision = plan.config_revision
                    fresh.traffic_limit_bytes = remnawave.normalize_panel_traffic_limit(
                        response.get("trafficLimitBytes", desired_traffic_limit)
                    )
                    if cleanup_pending:
                        clear_planless_migration_overrides(fresh)
            await db.commit()
        except remnawave.RemnawaveError as exc:
            logger.error("Plan-drift push failed for user %s: %s", user.telegram_id, exc)

    await db.commit()
    for plan in plan_cache.values():
        if plan is not None and skipped_by_plan[plan.id]:
            logger.error(
                "Plan-drift push skipped for %d active users of plan %r (id=%s): squads %s do not exist "
                "on the Remnawave panel; replace them in the plan squads of the admin panel",
                skipped_by_plan[plan.id], plan.name, plan.id,
                ", ".join(sorted(missing_squads_by_plan[plan.id])),
            )
    if updated:
        logger.info("Remnawave sync: pushed plan-config drift to %d users", updated)
    return updated


async def _enforce_ban_status(db, run_id: UUID) -> int:
    last_id = 0
    fixed = 0
    while True:
        result = await db.execute(
            select(User, RemnawavePanelUserStage.payload)
            .join(
                RemnawavePanelUserStage,
                (RemnawavePanelUserStage.run_id == run_id)
                & (RemnawavePanelUserStage.remnawave_user_id == User.remnawave_numeric_id),
            )
            .where(
                or_(User.is_banned.is_(True), User.subscription_frozen_at.isnot(None)),
                User.remnawave_numeric_id.isnot(None),
                User.id > last_id,
            )
            .order_by(User.id)
            .limit(SYNC_PAGE_SIZE)
        )
        page = result.all()
        if not page:
            break
        last_id = page[-1][0].id
        await db.commit()
        for user, rw_data in page:
            if rw_data.get("status") == "DISABLED" and not remnawave.normalize_squad_uuids(
                rw_data.get("activeInternalSquads")
            ):
                continue
            try:
                from app.services import panel_delivery
                lock = await panel_delivery.acquire_user_panel_lock(db, user.id, wait=True)
                try:
                    current_state = (await db.execute(select(
                        User.is_banned, User.subscription_frozen_at,
                    ).where(User.id == user.id))).one_or_none()
                    if current_state is not None and (current_state.is_banned
                                                      or current_state.subscription_frozen_at is not None):
                        await remnawave.update_user(
                            remnawave_id=user.remnawave_numeric_id,
                            status="DISABLED",
                            active_internal_squads=[],
                        )
                        fixed += 1
                finally:
                    await panel_delivery.release_user_panel_lock(lock, user.id)
            except remnawave.RemnawaveError as exc:
                logger.error("Ban-status push failed for user %s: %s", user.id, exc)
    if fixed:
        logger.info("Remnawave sync: disabled %d banned or frozen profiles still active on the panel", fixed)
    return fixed


async def _sync_squads(db) -> None:
    squads = await remnawave.get_internal_squads()
    await db.execute(delete(RemnawaveSquad))
    db.add_all([
        RemnawaveSquad(
            uuid=s["uuid"], name=s["name"],
            member_count=s["info"]["membersCount"], inbound_count=s["info"]["inboundsCount"],
        )
        for s in squads
    ])
    await db.commit()
    logger.info("Remnawave sync: squads cache refreshed, %d squads", len(squads))


async def _stage_hwid_devices(db, run_id: UUID) -> int:
    start = 0
    expected_total: int | None = None
    while True:
        page, total = await remnawave.get_all_hwid_devices_page(start=start, size=HWID_PAGE_SIZE)
        if not isinstance(total, int) or total < 0:
            raise IncompleteRemnawaveSnapshot("HWID response has an invalid total")
        if expected_total is None:
            expected_total = total
        elif total != expected_total:
            raise IncompleteRemnawaveSnapshot(
                f"HWID total changed while paging: expected {expected_total}, received {total}"
            )

        expected_page_size = min(HWID_PAGE_SIZE, max(expected_total - start, 0))
        if len(page) != expected_page_size:
            raise IncompleteRemnawaveSnapshot(
                f"HWID page at offset {start} has {len(page)} rows; expected {expected_page_size}"
            )

        if page:
            rows = [
                {
                    "run_id": run_id,
                    "row_number": start + index,
                    "remnawave_user_id": device["userId"],
                    "hwid": device["hwid"],
                    "platform": device.get("platform"),
                    "os_version": device.get("osVersion"),
                    "device_model": device.get("deviceModel"),
                    "user_agent": device.get("userAgent"),
                    "request_ip": device.get("requestIp"),
                    "created_at": remnawave.parse_datetime(device["createdAt"]),
                    "updated_at": remnawave.parse_datetime(device["updatedAt"]),
                }
                for index, device in enumerate(page)
            ]
            await db.execute(pg_insert(RemnawaveHwidDeviceStage.__table__), rows)
            await db.commit()
            start += len(page)

        if start >= expected_total:
            break

    return expected_total or 0


async def _publish_hwid_devices(db, run_id: UUID) -> None:
    await _lock_sync_run_for_publish(db, run_id)
    await db.execute(delete(RemnawaveUserDevice))
    statement = insert(RemnawaveUserDevice).from_select(
        [
            "remnawave_user_id",
            "hwid",
            "platform",
            "os_version",
            "device_model",
            "user_agent",
            "request_ip",
            "created_at",
            "updated_at",
        ],
        select(
            RemnawaveHwidDeviceStage.remnawave_user_id,
            RemnawaveHwidDeviceStage.hwid,
            RemnawaveHwidDeviceStage.platform,
            RemnawaveHwidDeviceStage.os_version,
            RemnawaveHwidDeviceStage.device_model,
            RemnawaveHwidDeviceStage.user_agent,
            RemnawaveHwidDeviceStage.request_ip,
            RemnawaveHwidDeviceStage.created_at,
            RemnawaveHwidDeviceStage.updated_at,
        ).where(RemnawaveHwidDeviceStage.run_id == run_id),
    )
    await db.execute(statement)
    await db.commit()


async def _sync_hwid_devices(db, run_id: UUID | None = None) -> None:
    owns_run = run_id is None
    if run_id is None:
        run_id = await _create_sync_run(db)
    try:
        await db.commit()
        total = await _stage_hwid_devices(db, run_id)
        try:
            await _publish_hwid_devices(db, run_id)
        except Exception:
            await db.rollback()
            raise
        logger.info("Remnawave sync: HWID devices cache refreshed, %d devices", total)
    finally:
        if owns_run:
            await _cleanup_owned_sync_run(db, run_id)


def _parse_bytes(value: str | int | None) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


async def _sync_system_stats(db) -> None:
    stats = await remnawave.get_system_stats()
    bandwidth = await remnawave.get_bandwidth_overview()
    recap = await remnawave.get_system_recap()

    row = (await db.execute(select(RemnawaveSystemStats).where(RemnawaveSystemStats.id == 1))).scalar_one_or_none()
    if not row:
        row = RemnawaveSystemStats(id=1)
        db.add(row)

    row.total_users = stats["users"]["totalUsers"]
    row.status_counts = stats["users"]["statusCounts"]
    row.nodes_online = stats["nodes"]["totalOnline"]
    row.nodes_total_bytes_lifetime = _parse_bytes(stats["nodes"]["totalBytesLifetime"])
    row.online_now = stats["onlineStats"]["onlineNow"]
    row.online_last_day = stats["onlineStats"]["lastDay"]
    row.online_last_week = stats["onlineStats"]["lastWeek"]
    row.never_online = stats["onlineStats"]["neverOnline"]
    row.bandwidth_today_bytes = _parse_bytes(bandwidth["bandwidthLastTwoDays"]["current"])
    row.bandwidth_7d_bytes = _parse_bytes(bandwidth["bandwidthLastSevenDays"]["current"])
    row.bandwidth_30d_bytes = _parse_bytes(bandwidth["bandwidthLast30Days"]["current"])
    row.bandwidth_calendar_month_bytes = _parse_bytes(bandwidth["bandwidthCalendarMonth"]["current"])
    row.bandwidth_year_bytes = _parse_bytes(bandwidth["bandwidthCurrentYear"]["current"])
    row.lifetime_traffic_bytes = _parse_bytes(recap["total"]["traffic"])

    await db.commit()
    logger.info("Remnawave sync: system stats refreshed")


async def _fetch_node_sessions(
    node: dict,
    poll_client,
) -> tuple[dict | None, str]:
    try:
        job_id = await remnawave.trigger_fetch_node_connections(node["uuid"])
    except remnawave.RemnawaveUnavailable:
        raise
    except remnawave.RemnawaveError as exc:
        logger.warning("Session sync: failed to start the connection job for node %s: %s", node["name"], exc)
        return None, "trigger_failed"

    timeout = max(settings.remnawave_ip_job_poll_timeout_seconds, 1)
    deadline = time.monotonic() + timeout
    completed = False
    result = None
    while time.monotonic() < deadline:
        await asyncio.sleep(1)
        try:
            poll = await remnawave.get_node_connections_result(job_id, client=poll_client)
        except remnawave.RemnawaveUnavailable:
            raise
        except remnawave.RemnawaveJobNotFound:
            logger.warning(
                "Session sync: job %s for node %s is not known to the panel, skipping the node",
                job_id, node["name"],
            )
            return None, "not_found"
        except remnawave.RemnawaveError as exc:
            logger.warning("Session sync: poll of job %s failed for node %s: %s", job_id, node["name"], exc)
            return None, "poll_failed"
        if poll.get("isFailed"):
            logger.warning("Session sync: job %s failed on node %s, skipping the node", job_id, node["name"])
            return None, "failed"
        if poll.get("isCompleted"):
            completed = True
            result = poll.get("result")
            break

    if not completed:
        logger.warning(
            "Session sync: job %s for node %s did not complete within %d seconds, skipping the node",
            job_id, node["name"], timeout,
        )
        return None, "timeout"
    if not result or not result.get("success"):
        logger.warning("Session sync: node %s returned no connection data for job %s", node["name"], job_id)
        return None, "no_result"

    return result, "ok"


async def _stage_ip_batch(db, run_id: UUID, rows: list[dict]) -> None:
    stage_table = RemnawaveUserIpStage.__table__
    statement = pg_insert(stage_table)
    statement = statement.on_conflict_do_update(
        index_elements=[
            stage_table.c.run_id,
            stage_table.c.remnawave_user_id,
            stage_table.c.ip,
        ],
        set_={
            "last_seen": func.greatest(
                stage_table.c.last_seen,
                statement.excluded.last_seen,
            )
        },
    )
    await db.execute(statement, rows)
    await db.commit()


async def _publish_ip_cache(db, run_id: UUID) -> None:
    try:
        await _lock_sync_run_for_publish(db, run_id)
        await db.execute(delete(RemnawaveUserIp))
        statement = insert(RemnawaveUserIp).from_select(
            ["remnawave_user_id", "ip", "last_seen"],
            select(
                RemnawaveUserIpStage.remnawave_user_id,
                RemnawaveUserIpStage.ip,
                RemnawaveUserIpStage.last_seen,
            ).where(RemnawaveUserIpStage.run_id == run_id),
        )
        await db.execute(statement)
        await db.commit()
    except Exception:
        await db.rollback()
        raise


def _ip_stage_rows(run_id: UUID, latest_by_ip: dict[tuple[int, str], datetime]) -> list[dict]:
    return [
        {
            "run_id": run_id,
            "remnawave_user_id": remnawave_user_id,
            "ip": ip,
            "last_seen": last_seen,
        }
        for (remnawave_user_id, ip), last_seen in latest_by_ip.items()
    ]


async def _sync_sessions(db, run_id: UUID | None = None) -> bool:
    owns_run = run_id is None
    if run_id is None:
        run_id = await _create_sync_run(db)

    try:
        await db.commit()
        nodes = await remnawave.get_all_nodes()
        connected = [node for node in nodes if node.get("isConnected") and not node.get("isDisabled")]
        skipped = len(nodes) - len(connected)
        if not connected:
            logger.warning(
                "Session sync: no connected nodes (%d disabled or disconnected); preserving the existing IP cache",
                skipped,
            )
            return False

        worker_count = min(
            max(settings.remnawave_session_sync_concurrency, 1),
            len(connected),
        )
        node_queue: asyncio.Queue[dict | None] = asyncio.Queue()
        for node in connected:
            node_queue.put_nowait(node)
        for _ in range(worker_count):
            node_queue.put_nowait(None)

        events: asyncio.Queue[tuple[str, object]] = asyncio.Queue(maxsize=worker_count * 2)

        async with remnawave._client() as poll_client:
            async def worker() -> None:
                try:
                    while True:
                        node = await node_queue.get()
                        if node is None:
                            return
                        result, reason = await _fetch_node_sessions(node, poll_client)
                        if result is None:
                            await events.put(("node_failure", reason))
                            continue

                        batch: dict[tuple[int, str], datetime] = {}
                        for user_entry in result["users"]:
                            remnawave_user_id = int(user_entry["userId"])
                            for ip_entry in user_entry["ips"]:
                                last_seen = remnawave.parse_datetime(ip_entry["lastSeen"])
                                if last_seen is None:
                                    raise ValueError("Remnawave node returned an IP without lastSeen")
                                key = (remnawave_user_id, ip_entry["ip"])
                                if key not in batch or last_seen > batch[key]:
                                    batch[key] = last_seen
                                if len(batch) >= IP_STAGE_BATCH_SIZE:
                                    await events.put(("rows", _ip_stage_rows(run_id, batch)))
                                    batch = {}
                        del result
                        if batch:
                            await events.put(("rows", _ip_stage_rows(run_id, batch)))
                        await events.put(("node_success", None))
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    await events.put(("fatal", exc))
                    raise

            workers = [asyncio.create_task(worker()) for _ in range(worker_count)]
            nodes_completed = 0
            failures: Counter[str] = Counter()
            try:
                while nodes_completed < len(connected):
                    event, payload = await events.get()
                    if event == "rows":
                        await _stage_ip_batch(db, run_id, payload)
                    elif event == "node_failure":
                        failures[str(payload)] += 1
                        nodes_completed += 1
                    elif event == "node_success":
                        nodes_completed += 1
                    elif event == "fatal":
                        raise payload
                await asyncio.gather(*workers)
            except BaseException:
                for task in workers:
                    task.cancel()
                await asyncio.gather(*workers, return_exceptions=True)
                raise

        if failures:
            logger.warning(
                "Session sync incomplete: %d/%d connected nodes returned data (%s); preserving the existing IP cache",
                len(connected) - failures.total(),
                len(connected),
                ", ".join(f"{reason}={count}" for reason, count in sorted(failures.items())),
            )
            return False

        staged_users = await db.scalar(
            select(func.count(func.distinct(RemnawaveUserIpStage.remnawave_user_id))).where(
                RemnawaveUserIpStage.run_id == run_id
            )
        ) or 0
        await db.commit()
        await _publish_ip_cache(db, run_id)
        logger.info(
            "Remnawave sync: session/IP cache refreshed, %d users with active IPs from %d nodes (%d skipped as disabled or disconnected)",
            staged_users,
            len(connected),
            skipped,
        )
        return True
    finally:
        if owns_run:
            await _cleanup_owned_sync_run(db, run_id)


async def run_remnawave_sync() -> None:
    global _sync_in_progress
    if remnawave_sync_blocked():
        logger.info("Remnawave sync skipped while recovery probe is active")
        return
    if _sync_in_progress:
        logger.warning("Remnawave sync already in progress, skipping this tick")
        return

    _sync_in_progress = True
    logger.info("Running hourly Remnawave sync")
    sync_run_id: UUID | None = None
    try:
        async with AsyncSessionFactory() as db:
            try:
                await _prune_missing_plan_squads(db)
            except remnawave.RemnawaveUnavailable as exc:
                await _open_remnawave_circuit("plan squads check", exc)
                logger.warning("Remnawave unavailable during plan squads check, skipping the remaining sync")
                return
            except Exception as exc:
                await db.rollback()
                logger.error("Plan squads check step failed: %s", _safe_exception_detail(exc))

        async with AsyncSessionFactory() as db:
            try:
                fixed = await _gap_fill_provisioning(db)
                if fixed:
                    logger.info("Remnawave sync: gap-filled %d missing profiles", fixed)
            except remnawave.RemnawaveUnavailable as exc:
                await _open_remnawave_circuit("gap-fill", exc)
                logger.warning("Remnawave unavailable during gap-fill, skipping the remaining sync")
                return
            except Exception as exc:
                logger.error("Gap-fill step failed: %s", _safe_exception_detail(exc))

        async with AsyncSessionFactory() as db:
            sync_run_id = await _create_sync_run(db, cleanup_stale=True)

        async with AsyncSessionFactory() as db:
            panel_snapshot_ready = False
            try:
                snapshot_started_at = await _database_clock(db)
                staged = await _stage_panel_snapshot(db, sync_run_id)
                panel_snapshot_ready = True
                logger.info("Remnawave sync: staged %d compact panel profiles", staged)
            except remnawave.RemnawaveUnavailable as exc:
                await _open_remnawave_circuit("bulk pull", exc)
                logger.warning("Remnawave unavailable during bulk pull, skipping the remaining sync")
                return
            except Exception as exc:
                await db.rollback()
                logger.error(
                    "Bulk pull step failed, skipping plan-drift and ban steps: %s",
                    _safe_exception_detail(exc),
                )

            if panel_snapshot_ready:
                try:
                    await _apply_panel_snapshot(db, sync_run_id, snapshot_started_at)
                except Exception as exc:
                    await db.rollback()
                    logger.error(
                        "Bulk pull step failed, continuing with the fetched panel snapshot: %s",
                        _safe_exception_detail(exc),
                    )

                try:
                    await _push_plan_drift(db, sync_run_id)
                except Exception as exc:
                    await db.rollback()
                    logger.error("Plan-drift push step failed: %s", _safe_exception_detail(exc))

                try:
                    await _enforce_ban_status(db, sync_run_id)
                except Exception as exc:
                    await db.rollback()
                    logger.error("Ban-status enforcement step failed: %s", _safe_exception_detail(exc))

        async with AsyncSessionFactory() as db:
            try:
                await _sync_squads(db)
            except remnawave.RemnawaveUnavailable as exc:
                await _open_remnawave_circuit("squads sync", exc)
                logger.warning("Remnawave unavailable during squads sync, skipping the remaining sync")
                return
            except Exception as exc:
                logger.error("Squads sync step failed: %s", _safe_exception_detail(exc))

        async with AsyncSessionFactory() as db:
            try:
                await _sync_hwid_devices(db, sync_run_id)
            except remnawave.RemnawaveUnavailable as exc:
                await _open_remnawave_circuit("HWID sync", exc)
                logger.warning("Remnawave unavailable during HWID sync, skipping the remaining sync")
                return
            except Exception as exc:
                logger.error("HWID devices sync step failed: %s", _safe_exception_detail(exc))

        async with AsyncSessionFactory() as db:
            try:
                await _sync_system_stats(db)
            except remnawave.RemnawaveUnavailable as exc:
                await _open_remnawave_circuit("system stats sync", exc)
                logger.warning("Remnawave unavailable during system stats sync, skipping the remaining sync")
                return
            except Exception as exc:
                logger.error("System stats sync step failed: %s", _safe_exception_detail(exc))

        if settings.remnawave_session_sync_enabled:
            async with AsyncSessionFactory() as db:
                try:
                    await _sync_sessions(db, sync_run_id)
                except remnawave.RemnawaveUnavailable as exc:
                    await _open_remnawave_circuit("session sync", exc)
                    logger.warning("Remnawave unavailable during session sync, skipping the remaining sync")
                    return
                except Exception as exc:
                    logger.error("Session/IP sync step failed: %s", _safe_exception_detail(exc))

        logger.info("Hourly Remnawave sync complete")
    finally:
        if sync_run_id is not None:
            try:
                async with AsyncSessionFactory() as db:
                    await _cleanup_sync_run(db, sync_run_id)
            except Exception as exc:
                logger.error(
                    "Remnawave sync: failed to clean staging run %s: %s",
                    sync_run_id,
                    _safe_exception_detail(exc),
                )
        _sync_in_progress = False


async def run_remnawave_node_sync() -> None:
    if remnawave_sync_blocked():
        logger.info("Remnawave node sync skipped while recovery probe is active")
        return
    try:
        nodes = await remnawave.get_all_nodes()
    except remnawave.RemnawaveUnavailable as exc:
        await _open_remnawave_circuit("node sync", exc)
        return
    except Exception as exc:
        logger.error("Node sync failed: %s", exc)
        return

    try:
        async with AsyncSessionFactory() as db:
            await db.execute(delete(RemnawaveNode))
            rows = []
            for n in nodes:
                system = n.get("system") or {}
                stats = system.get("stats") or {}
                iface = stats.get("interface") or {}
                load_avg = stats.get("loadAvg") or [None, None, None]
                versions = n.get("versions") or {}
                rows.append(RemnawaveNode(
                    uuid=n["uuid"], name=n["name"], address=n["address"],
                    country_code=n["countryCode"], is_connected=n["isConnected"], is_disabled=n["isDisabled"],
                    xray_version=versions.get("xray"), node_version=versions.get("node"),
                    users_online=n["usersOnline"], uptime_seconds=stats.get("uptime"),
                    load_avg_1m=load_avg[0] if len(load_avg) > 0 else None,
                    load_avg_5m=load_avg[1] if len(load_avg) > 1 else None,
                    load_avg_15m=load_avg[2] if len(load_avg) > 2 else None,
                    traffic_used_bytes=n.get("trafficUsedBytes"), traffic_limit_bytes=n.get("trafficLimitBytes"),
                    rx_bytes_per_sec=iface.get("rxBytesPerSec"), tx_bytes_per_sec=iface.get("txBytesPerSec"),
                ))
            db.add_all(rows)
            await db.commit()
    except SQLAlchemyTimeoutError as exc:
        logger.warning("Node sync skipped because the database connection pool is busy: %s", exc)
