import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import LegacyProviderIdentity, MigrationItem, MigrationSession, Plan, PlanPeriod, User
from app.schemas.user import UserCreate
from app.services import device_addon, remnawave, user_service
from app.services.bedolaga_migration import analyzer
from app.services.bedolaga_migration.analyzer import parse_iso_datetime
from app.services.bedolaga_migration.money import MigrationMoneyOverflow, kopeks_to_rub
from app.services.user.identity import (
    compute_effective_traffic_limit_bytes,
    compute_migration_device_addon_count,
)

logger = logging.getLogger(__name__)

_REMNAWAVE_MIGRATION_RETRY_DELAYS_SECONDS = [2, 8, 20]
_ERROR_CODE_MAX_LENGTH = 500
_SUPPORTED_LEGACY_PROVIDERS = ("google", "yandex", "discord")


class StopRequested(Exception):
    pass


async def _resolve_plan_and_period(db: AsyncSession, tariff_mapping: dict, tariff_id: int | None) -> tuple[Plan | None, PlanPeriod | None, str | None]:
    bucket = "null" if tariff_id is None else str(tariff_id)
    mapping = tariff_mapping.get(bucket)
    if not mapping or not mapping.get("plan_id"):
        return None, None, None
    plan = await db.get(Plan, mapping["plan_id"])
    if plan is None:
        return None, None, "tariff_mapped_to_missing_plan"
    period = None
    if mapping.get("period_id"):
        period = await db.get(PlanPeriod, mapping["period_id"])
        if period is None:
            return plan, None, "tariff_mapped_to_missing_period"
    return plan, period, None


async def _sync_legacy_identities(db: AsyncSession, target_user: User, snapshot: dict) -> str | None:
    for provider in _SUPPORTED_LEGACY_PROVIDERS:
        subject = snapshot.get(f"{provider}_id")
        if not subject:
            continue
        result = await db.execute(
            select(LegacyProviderIdentity).where(
                LegacyProviderIdentity.source == "bedolaga",
                LegacyProviderIdentity.provider == provider,
                LegacyProviderIdentity.legacy_subject == subject,
            )
        )
        existing = result.scalar_one_or_none()
        if existing is not None:
            if existing.user_id != target_user.id:
                return "legacy_provider_identity_duplicate"
            continue

        email = snapshot.get("email") if snapshot.get("email_verified_provider") == provider else None
        db.add(LegacyProviderIdentity(
            source="bedolaga", provider=provider, legacy_subject=subject, user_id=target_user.id,
            email=email, email_verified=True if email else None,
        ))
    return None


_BYTES_PER_GB = 1024 ** 3


def _compute_traffic_limit_bytes(source_traffic_limit_gb: int | float | None) -> int | None:
    if not source_traffic_limit_gb:
        return None
    return int(source_traffic_limit_gb * _BYTES_PER_GB)


def _compute_expected_autopay(source_autopay_flag: bool | None, period: "PlanPeriod | None") -> bool:
    if source_autopay_flag is False:
        return False
    return period is not None


def _compute_target_expiry(sub: dict, period: "PlanPeriod | None", migration_started_at: datetime) -> datetime | None:
    source_end = parse_iso_datetime(sub.get("end_date"))
    if source_end is None:
        return None
    if period is not None and sub.get("effective_active"):
        return migration_started_at + timedelta(days=period.duration_days)
    return source_end


def _compute_device_limit_override(source_device_limit: int | None) -> int | None:
    return source_device_limit


def _expected_migration_device_addon_count(
    plan: Plan, source_device_limit: int, addon_expires_at: datetime | None,
) -> int:
    if addon_expires_at is None or addon_expires_at <= datetime.now(timezone.utc):
        return 0
    return compute_migration_device_addon_count(plan, source_device_limit)


def _apply_device_limit(
    target_user: User, plan: Plan | None, source_device_limit: int | None, addon_expires_at: datetime | None,
) -> None:
    if source_device_limit is None:
        return
    target_user.device_addon_pending_count = None
    if plan is None:
        target_user.device_limit_override = _compute_device_limit_override(source_device_limit)
        target_user.device_limit_override_permanent = True
        target_user.device_limit_override_source = "migration"
        target_user.device_addon_count = 0
        return

    target_user.device_limit_override = None
    target_user.device_limit_override_permanent = False
    target_user.device_limit_override_source = None
    addon_count = compute_migration_device_addon_count(plan, source_device_limit)
    target_user.device_addon_count = addon_count
    target_user.device_addon_expires_at = addon_expires_at if addon_count else None


class ShortUuidOwnedByOtherProfile(Exception):
    pass


async def _provision_for_item(
    db: AsyncSession, item: MigrationItem, target_user: User, plan: Plan | None, period: PlanPeriod | None, sub: dict,
    migration_started_at: datetime,
) -> None:
    short_uuid_key = sub.get("short_uuid_key")

    end_date = _compute_target_expiry(sub, period, migration_started_at)
    already_expired = end_date is not None and end_date <= migration_started_at

    if not target_user.remnawave_numeric_id:
        username = target_user.remnawave_username or user_service.build_remnawave_username(target_user)
        try:
            existing_remote = await remnawave.find_user_by_username(username)
        except remnawave.RemnawaveUnavailable:
            existing_remote = None
        if existing_remote is not None:
            target_user.remnawave_numeric_id = existing_remote["id"]
            target_user.remnawave_username = existing_remote["username"]

    current_short_uuid: str | None = None
    if target_user.remnawave_numeric_id and (short_uuid_key or already_expired):
        try:
            live = await remnawave.get_user_by_id(target_user.remnawave_numeric_id)
            current_short_uuid = live.get("shortUuid")
        except remnawave.RemnawaveNotFound:
            target_user.remnawave_numeric_id = None

    short_uuid_mismatch = bool(
        target_user.remnawave_numeric_id and short_uuid_key and current_short_uuid != short_uuid_key
    )
    needs_expiry_recreate = bool(target_user.remnawave_numeric_id and already_expired)

    if short_uuid_mismatch:
        owner = await remnawave.find_user_by_short_uuid(short_uuid_key)
        if owner is not None and owner.get("id") != target_user.remnawave_numeric_id:
            raise ShortUuidOwnedByOtherProfile(short_uuid_key)

    if short_uuid_mismatch or needs_expiry_recreate:
        await remnawave.delete_user(target_user.remnawave_numeric_id)
        target_user.remnawave_numeric_id = None

    apply_short_uuid = (short_uuid_key or current_short_uuid) if not target_user.remnawave_numeric_id else None
    item.snapshot = {
        **item.snapshot,
        "_short_uuid_expectation": "source" if apply_short_uuid else "pre_existing_target",
    }

    traffic_limit_bytes = _compute_traffic_limit_bytes(sub.get("traffic_limit_gb"))
    if plan is None and traffic_limit_bytes is not None:
        target_user.traffic_limit_override_bytes = traffic_limit_bytes
        target_user.traffic_limit_override_permanent = True
        target_user.traffic_limit_override_source = "migration"
    elif plan is not None and (
        traffic_limit_bytes is not None or target_user.traffic_limit_override_source == "migration"
    ):
        target_user.traffic_limit_override_bytes = None
        target_user.traffic_limit_override_permanent = False
        target_user.traffic_limit_override_source = None

    now = datetime.now(timezone.utc)
    wire_needs_fuzzing = (
        not already_expired
        and target_user.remnawave_numeric_id is not None
        and end_date is not None
        and end_date <= now
    )

    wire_expire_at = end_date
    if wire_needs_fuzzing:
        wire_expire_at = now + timedelta(minutes=5)
        target_user.subscription_state_locked = True

    try:
        await user_service.provision_remnawave(
            db=db, user=target_user, expire_at=wire_expire_at, plan=plan, short_uuid=apply_short_uuid,
            traffic_limit_bytes=traffic_limit_bytes,
        )
    except remnawave.RemnawaveShortUuidTaken:
        if apply_short_uuid:
            raise ShortUuidOwnedByOtherProfile(apply_short_uuid) from None
        raise

    if already_expired or wire_needs_fuzzing:
        target_user.subscription_status = "expired" if already_expired else "active"
        target_user.subscription_expires_at = end_date


async def _provision_with_retry(
    db: AsyncSession, item: MigrationItem, target_user: User, plan: Plan | None, period: PlanPeriod | None, sub: dict,
    migration_started_at: datetime,
) -> str | None:
    last_exc: Exception | None = None
    for attempt, delay in enumerate([0, *_REMNAWAVE_MIGRATION_RETRY_DELAYS_SECONDS]):
        if delay:
            await asyncio.sleep(delay)
        try:
            await _provision_for_item(db, item, target_user, plan, period, sub, migration_started_at)
            return None
        except remnawave.RemnawaveUnavailable as exc:
            last_exc = exc
            continue
        except ShortUuidOwnedByOtherProfile:
            return "source_short_uuid_owned_by_other_user"
        except remnawave.RemnawaveError as exc:
            return f"remnawave_error:{exc}"
    return f"remnawave_unavailable_after_retries:{last_exc}"


def _error_code(value: str) -> str:
    return value[:_ERROR_CODE_MAX_LENGTH]


async def execute_item(db: AsyncSession, session: MigrationSession, item: MigrationItem) -> None:
    item.status = "running"
    item.stage = "execute_users"
    item.started_at = datetime.now(timezone.utc)
    item.attempts += 1
    await db.commit()

    snapshot = item.snapshot
    config = session.config
    resolution = item.conflict_resolution or {}

    if item.existing_user_action == "skip":
        item.status = "skipped"
        item.completed_at = datetime.now(timezone.utc)
        await db.commit()
        return

    if resolution.get("action") == "select_target":
        target_user = await db.get(User, resolution["user_id"])
        outcome_status = "merged"
        if item.existing_user_action is None:
            item.existing_user_action = "sync"
    elif item.existing_user_action == "sync" and item.target_user_id is not None:
        target_user = await db.get(User, item.target_user_id)
        outcome_status = "merged"
    elif item.target_user_id is not None:
        target_user = await db.get(User, item.target_user_id)
        outcome_status = "successful"
    elif snapshot.get("telegram_id") is not None:
        target_user, _ = await user_service.get_or_create_user(db, UserCreate(telegram_id=snapshot["telegram_id"]))
        outcome_status = "successful"
    else:
        target_user = await user_service.create_user_without_login_identity(db)
        outcome_status = "successful"

    if target_user is None:
        item.status = "failed"
        item.error_code = "target_user_resolution_failed"
        item.completed_at = datetime.now(timezone.utc)
        await db.commit()
        return

    item.target_user_id = target_user.id

    legacy_conflict = await _sync_legacy_identities(db, target_user, snapshot)
    if legacy_conflict:
        item.status = "conflict"
        item.error_code = legacy_conflict
        await db.commit()
        return

    try:
        target_user.balance = kopeks_to_rub(snapshot.get("balance_kopeks") or 0)
    except MigrationMoneyOverflow:
        item.status = "conflict"
        item.error_code = "balance_overflow"
        await db.commit()
        return

    if target_user.telegram_id is None and snapshot.get("telegram_id") is not None:
        target_user.telegram_id = snapshot["telegram_id"]

    sub = snapshot.get("source_subscription")
    if sub is not None:
        plan, period, tariff_error = await _resolve_plan_and_period(db, config.get("tariff_mapping") or {}, sub.get("tariff_id"))
        if tariff_error:
            item.status = "conflict"
            item.error_code = tariff_error
            await db.commit()
            return

        _apply_device_limit(
            target_user, plan, sub.get("device_limit"),
            _compute_target_expiry(sub, period, session.migration_started_at),
        )

        target_user.autopay_enabled = _compute_expected_autopay(sub.get("autopay_enabled"), period)
        target_user.current_plan_period_id = period.id if period is not None else None
        if plan is None:
            target_user.current_plan_name = None
            target_user.planless_migration_pending = True
        else:
            target_user.planless_migration_pending = False

        remnawave_error = await _provision_with_retry(db, item, target_user, plan, period, sub, session.migration_started_at)
        if remnawave_error == "source_short_uuid_owned_by_other_user":
            item.status = "conflict"
            item.error_code = remnawave_error
            await db.commit()
            return
        elif remnawave_error:
            item.status = "failed"
            item.error_code = _error_code(remnawave_error)
            item.completed_at = datetime.now(timezone.utc)
            await db.commit()
            return

    if target_user.current_plan_period_id is None:
        target_user.autopay_enabled = False

    item.status = outcome_status
    item.completed_at = datetime.now(timezone.utc)
    await db.commit()


async def _apply_existing_user_actions(db: AsyncSession, session: MigrationSession) -> None:
    config = session.config
    default_action = config.get("existing_user_default_action") or "sync"
    overrides = config.get("existing_user_overrides") or {}

    result = await db.execute(
        select(MigrationItem).where(
            MigrationItem.session_id == session.id,
            MigrationItem.existing_user_match.is_(True),
            MigrationItem.existing_user_action.is_(None),
            MigrationItem.status == "pending",
        )
    )
    for item in result.scalars().all():
        item.existing_user_action = overrides.get(str(item.source_user_id), default_action)
    await db.commit()


async def apply_scope_filter(db: AsyncSession, session: MigrationSession) -> None:
    result = await db.execute(
        select(MigrationItem).where(MigrationItem.session_id == session.id, MigrationItem.status == "pending")
    )
    for item in result.scalars().all():
        if not analyzer.compute_item_scope(item.snapshot, session.config):
            item.status = "excluded"
    await db.commit()


async def run_users_pass(db: AsyncSession, session: MigrationSession) -> None:
    session.stage = "execute_users"
    await db.commit()
    await apply_scope_filter(db, session)
    await _apply_existing_user_actions(db, session)

    result = await db.execute(
        select(MigrationItem)
        .where(MigrationItem.session_id == session.id, MigrationItem.status == "pending")
        .order_by(MigrationItem.source_user_id)
    )
    pending_items = result.scalars().all()

    for item in pending_items:
        await db.refresh(session)
        if session.status == "stop_requested":
            return
        await db.refresh(item)
        item_id = item.id

        try:
            await execute_item(db, session, item)
        except Exception as exc:
            logger.exception("bedolaga migration item %s failed", item_id)
            await db.rollback()
            item = await db.get(MigrationItem, item_id)
            item.status = "failed"
            item.error_code = _error_code(f"unhandled_error:{exc}")
            item.completed_at = datetime.now(timezone.utc)
            await db.commit()
            await db.refresh(session)

        session.processed += 1
        if item.status == "successful":
            session.successful += 1
        elif item.status == "merged":
            session.merged += 1
        elif item.status == "skipped":
            session.skipped += 1
        elif item.status == "conflict":
            session.conflicts += 1
        elif item.status == "failed":
            session.failed += 1
        await db.commit()

        from app.services import sse
        sse.publish_migration(session.id, "progress", {
            "processed": session.processed, "successful": session.successful, "merged": session.merged,
            "skipped": session.skipped, "conflicts": session.conflicts, "failed": session.failed,
            "current_source_user_id": item.source_user_id, "stage": session.stage,
        })


def _source_to_target_map(items: list[MigrationItem]) -> dict[int, int]:
    return {item.source_user_id: item.target_user_id for item in items if item.target_user_id is not None}


async def run_referrals_pass(db: AsyncSession, session: MigrationSession) -> None:
    session.stage = "execute_referrals"
    await db.commit()

    result = await db.execute(
        select(MigrationItem).where(
            MigrationItem.session_id == session.id,
            MigrationItem.status.in_(("successful", "merged")),
            MigrationItem.target_user_id.isnot(None),
        )
    )
    items = result.scalars().all()
    source_to_target = _source_to_target_map(items)

    for item in items:
        referred_by_source_id = item.snapshot.get("referred_by_id")
        if referred_by_source_id is None:
            continue
        target_referrer_id = source_to_target.get(referred_by_source_id)
        if target_referrer_id is None:
            item.warning_codes = list({*item.warning_codes, "referral_target_not_migrated"})
            continue
        target_user = await db.get(User, item.target_user_id)
        if target_user is not None:
            target_user.referred_by_id = target_referrer_id
            target_user.was_referred = True
    await db.commit()


async def _reconcile_local_state(
    db: AsyncSession, session: MigrationSession, item: MigrationItem, target_user: User,
    source_to_target: dict[int, int],
) -> tuple[list[str], Plan | None, PlanPeriod | None, dict | None]:
    reasons: list[str] = []

    expected_balance = kopeks_to_rub(item.snapshot.get("balance_kopeks") or 0)
    if target_user.balance != expected_balance:
        reasons.append("balance_mismatch")

    referred_by_source_id = item.snapshot.get("referred_by_id")
    if referred_by_source_id is not None:
        expected_referrer_id = source_to_target.get(referred_by_source_id)
        if expected_referrer_id is not None and target_user.referred_by_id != expected_referrer_id:
            reasons.append("referral_mismatch")

    for provider in _SUPPORTED_LEGACY_PROVIDERS:
        subject = item.snapshot.get(f"{provider}_id")
        if not subject:
            continue
        result = await db.execute(
            select(LegacyProviderIdentity).where(
                LegacyProviderIdentity.source == "bedolaga",
                LegacyProviderIdentity.provider == provider,
                LegacyProviderIdentity.legacy_subject == subject,
            )
        )
        row = result.scalar_one_or_none()
        if row is None or row.user_id != target_user.id:
            reasons.append(f"legacy_identity_mismatch:{provider}")

    sub = item.snapshot.get("source_subscription")
    if sub is None:
        if target_user.autopay_enabled:
            reasons.append("autopay_mismatch")
        return reasons, None, None, None

    plan, period, tariff_error = await _resolve_plan_and_period(
        db, session.config.get("tariff_mapping") or {}, sub.get("tariff_id"),
    )
    if tariff_error:
        reasons.append("tariff_mapping_missing_at_reconcile")
        return reasons, None, None, sub

    expected_plan_name = plan.name if plan is not None else None
    if target_user.current_plan_name != expected_plan_name:
        reasons.append("plan_mismatch")
    expected_period_id = period.id if period is not None else None
    if target_user.current_plan_period_id != expected_period_id:
        stored = (
            await db.get(PlanPeriod, target_user.current_plan_period_id)
            if expected_period_id is None and plan is not None and target_user.current_plan_period_id
            else None
        )
        if stored is None or stored.plan_id != plan.id:
            reasons.append("plan_period_mismatch")
    if target_user.autopay_enabled != _compute_expected_autopay(sub.get("autopay_enabled"), period):
        reasons.append("autopay_mismatch")

    expected_end = _compute_target_expiry(sub, period, session.migration_started_at)

    if sub.get("device_limit") is not None and plan is None:
        expected_override = _compute_device_limit_override(sub.get("device_limit"))
        if target_user.device_limit_override != expected_override:
            reasons.append("device_limit_mismatch")
        if device_addon.active_addon_count(target_user):
            reasons.append("device_limit_addon_not_neutralized")
    elif sub.get("device_limit") is not None:
        expected_addon_count = _expected_migration_device_addon_count(plan, sub["device_limit"], expected_end)
        if (
            target_user.device_limit_override is not None
            or device_addon.active_addon_count(target_user) != expected_addon_count
        ):
            reasons.append("device_limit_mismatch")

    expected_traffic_bytes = _compute_traffic_limit_bytes(sub.get("traffic_limit_gb"))
    if plan is None and expected_traffic_bytes is not None:
        if target_user.traffic_limit_override_bytes != expected_traffic_bytes:
            reasons.append("traffic_limit_override_mismatch")
        if target_user.traffic_limit_bytes != expected_traffic_bytes:
            reasons.append("traffic_limit_mismatch")
    elif plan is not None:
        if target_user.traffic_limit_override_source == "migration":
            reasons.append("traffic_limit_override_mismatch")
        if target_user.traffic_limit_bytes != compute_effective_traffic_limit_bytes(plan, target_user):
            reasons.append("traffic_limit_mismatch")

    if expected_end is not None:
        expected_status = "active" if expected_end > session.migration_started_at else "expired"
        if target_user.subscription_status != expected_status:
            reasons.append("subscription_status_mismatch")
        if target_user.subscription_expires_at is None or abs(
            (target_user.subscription_expires_at - expected_end).total_seconds()
        ) > 60:
            reasons.append("expiry_mismatch")

    return reasons, plan, period, sub


async def _reconcile_remnawave_state(
    item: MigrationItem, target_user: User, sub: dict, plan: Plan | None, period: PlanPeriod | None,
    migration_started_at: datetime,
) -> list[str]:
    reasons: list[str] = []
    try:
        rw_user = await remnawave.get_user_by_id(target_user.remnawave_numeric_id)
    except remnawave.RemnawaveNotFound:
        reasons.append("remnawave_profile_missing")
        return reasons
    except remnawave.RemnawaveUnavailable:
        reasons.append("remnawave_unreachable")
        return reasons

    expected_username = target_user.remnawave_username or user_service.build_remnawave_username(target_user)
    if rw_user.get("username") != expected_username:
        reasons.append("remnawave_username_mismatch")

    expected_end = _compute_target_expiry(sub, period, migration_started_at) if sub else None
    already_expired = expected_end is not None and expected_end <= migration_started_at
    skip_exact_live_check = (
        expected_end is not None and not already_expired and expected_end <= datetime.now(timezone.utc)
    )

    raw_status = rw_user.get("status", "INACTIVE")
    live_status = raw_status.lower() if raw_status else "inactive"

    if skip_exact_live_check:
        pass
    else:
        expire_raw = rw_user.get("expireAt")
        live_expire = remnawave.parse_datetime(expire_raw)
        if expected_end is not None and (live_expire is None or abs((live_expire - expected_end).total_seconds()) > 60):
            reasons.append("remnawave_expiry_mismatch")
        if live_status != target_user.subscription_status:
            reasons.append("remnawave_status_drift")

    if plan is not None:
        expected_fields = user_service.compute_remnawave_fields(plan, target_user)
        if rw_user.get("hwidDeviceLimit") != expected_fields["hwid_device_limit"]:
            reasons.append("remnawave_device_limit_mismatch")
        expected_squads = set(expected_fields["active_internal_squads"])
        live_squads = remnawave.normalize_squad_uuids(rw_user.get("activeInternalSquads"))
        if expected_squads != live_squads:
            reasons.append("remnawave_squads_mismatch")

    if plan is not None:
        if not remnawave.traffic_limit_matches(
            rw_user.get("trafficLimitBytes"), compute_effective_traffic_limit_bytes(plan, target_user)
        ):
            reasons.append("remnawave_traffic_limit_mismatch")
    elif sub is not None:
        expected_traffic_bytes = _compute_traffic_limit_bytes(sub.get("traffic_limit_gb"))
        if expected_traffic_bytes is not None and not remnawave.traffic_limit_matches(
            rw_user.get("trafficLimitBytes"), expected_traffic_bytes
        ):
            reasons.append("remnawave_traffic_limit_mismatch")

    expectation = item.snapshot.get("_short_uuid_expectation")
    source_short_uuid = sub.get("short_uuid_key") if sub else None
    if source_short_uuid and expectation != "generated_after_a020":
        if rw_user.get("shortUuid") != source_short_uuid:
            reasons.append("remnawave_short_uuid_mismatch")

    return reasons


async def run_reconciliation(db: AsyncSession, session: MigrationSession) -> None:
    session.stage = "reconcile"
    session.status = "reconciling"
    await db.commit()

    result = await db.execute(
        select(MigrationItem).where(MigrationItem.session_id == session.id, MigrationItem.status.in_(("successful", "merged")))
    )
    items = result.scalars().all()
    source_to_target = _source_to_target_map(items)

    failures: list[dict] = []
    for item in items:
        target_user = await db.get(User, item.target_user_id) if item.target_user_id else None
        if target_user is None:
            failures.append({"item_id": item.id, "reason": "target_user_missing"})
            continue

        reasons, plan, period, sub = await _reconcile_local_state(db, session, item, target_user, source_to_target)

        if sub is not None and target_user.remnawave_numeric_id is not None:
            try:
                reasons = [
                    *reasons,
                    *await _reconcile_remnawave_state(item, target_user, sub, plan, period, session.migration_started_at),
                ]
            except Exception as exc:
                logger.exception("bedolaga reconciliation: unexpected error re-reading Remnawave for item %s", item.id)
                reasons = [*reasons, f"remnawave_reconcile_error:{exc}"]

        for reason in reasons:
            failures.append({"item_id": item.id, "reason": reason})

    session.reconciliation_failures = failures

    counts_result = await db.execute(
        select(MigrationItem.status, func.count()).where(MigrationItem.session_id == session.id).group_by(MigrationItem.status)
    )
    counts = dict(counts_result.all())
    session.successful = counts.get("successful", 0)
    session.merged = counts.get("merged", 0)
    session.skipped = counts.get("skipped", 0)
    session.conflicts = counts.get("conflict", 0)
    session.failed = counts.get("failed", 0)
    session.processed = session.successful + session.merged + session.skipped + session.conflicts + session.failed

    session.stage = "done"
    session.status = "completed_with_errors" if (failures or session.conflicts or session.failed) else "completed"
    session.completed_at = datetime.now(timezone.utc)
    await db.commit()


async def run_migration(db: AsyncSession, session: MigrationSession) -> None:
    if session.stage in ("upload", "analyze", "configure", "execute_users", "done"):
        await run_users_pass(db, session)
        await db.refresh(session)
        if session.status == "stop_requested":
            session.status = "stopped"
            session.stopped_at = datetime.now(timezone.utc)
            await db.commit()
            return

    if session.stage == "execute_referrals" or session.stage == "execute_users":
        await run_referrals_pass(db, session)

    await run_reconciliation(db, session)
