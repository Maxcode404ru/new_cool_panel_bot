import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import and_, exists, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.models import AutopayAttempt, AutopayRefund, Payment, Plan, PlanPeriod, SubscriptionProvisioning, User
from app.services import community_discount, device_addon, remnawave, renewal_period, traffic_reset, user_service
from app.services.user import provisioning
from app.services.plan_purchase_lock import lock_purchase_terms
from app.services.subscription_segments import grant_personal_time, lock_accounting
from app.services.subscription_state import dispatch_panel_intents, mutate_user_balance

logger = logging.getLogger(__name__)

_ATTEMPT_OFFSETS_HOURS = {1: 72, 2: 48, 3: 24}
_MEMBERSHIP_DEFERRAL_DEADLINE = timedelta(hours=min(_ATTEMPT_OFFSETS_HOURS.values()))
_DEFERRED = object()
_STUCK_SAFETY_WINDOW_MINUTES = 10
_ROLLING_GUARD_HOURS = 24
_BATCH_SIZE = 500
_CYCLE_BLOCKING_STATUSES = (
    "charging", "charged_pending_provision", "autopay_reconciliation_required", "succeeded",
)
_RECENT_FAILURE_STATUSES = ("failed_insufficient_balance", "failed_error")
_REFUND_REASON_PROVISIONING_FAILURE = "autopay_provisioning_failure"


async def ensure_attempts_for_cycle(db: AsyncSession, user: User) -> None:
    cycle_expires_at = user.subscription_expires_at
    if cycle_expires_at is None:
        return

    existing_result = await db.execute(
        select(AutopayAttempt.attempt_no).where(
            AutopayAttempt.user_id == user.id, AutopayAttempt.cycle_expires_at == cycle_expires_at
        )
    )
    existing_attempt_nos = {row for row in existing_result.scalars().all()}
    if existing_attempt_nos:
        return

    rows = _attempt_rows_for_cycle(user.id, cycle_expires_at, datetime.now(timezone.utc))
    try:
        await db.execute(
            pg_insert(AutopayAttempt).values(rows).on_conflict_do_nothing(
                constraint="uq_autopay_attempt_cycle_slot"
            )
        )
        await db.commit()
    except IntegrityError:
        await db.rollback()


def _attempt_rows_for_cycle(user_id: int, cycle_expires_at: datetime, now: datetime) -> list[dict]:
    computed = {
        attempt_no: cycle_expires_at - timedelta(hours=hours)
        for attempt_no, hours in _ATTEMPT_OFFSETS_HOURS.items()
    }
    past_due = {attempt_no for attempt_no, scheduled_for in computed.items() if scheduled_for <= now}
    latest_past_due = max(past_due) if past_due else None
    rows = []
    for attempt_no, scheduled_for in computed.items():
        status = "cancelled" if attempt_no in past_due and attempt_no != latest_past_due else "pending"
        if attempt_no == latest_past_due:
            scheduled_for = now
        rows.append({
            "user_id": user_id,
            "cycle_expires_at": cycle_expires_at,
            "attempt_no": attempt_no,
            "scheduled_for": scheduled_for,
            "status": status,
        })
    return rows


async def _ensure_attempts_for_active_users(db: AsyncSession, now: datetime) -> None:
    high_water_id = await db.scalar(select(func.max(User.id)))
    if high_water_id is None:
        return

    existing_cycle = exists().where(
        AutopayAttempt.user_id == User.id,
        AutopayAttempt.cycle_expires_at == User.subscription_expires_at,
    )
    last_user_id = 0
    while last_user_id < high_water_id:
        users = (await db.execute(
            select(User.id, User.subscription_expires_at).where(
                User.id > last_user_id,
                User.id <= high_water_id,
                User.subscription_status == "active",
                User.autopay_enabled.is_(True),
                User.current_plan_period_id.isnot(None),
                User.subscription_expires_at.isnot(None),
                ~existing_cycle,
            ).order_by(User.id).limit(_BATCH_SIZE)
        )).all()
        if not users:
            break
        last_user_id = users[-1].id
        rows = [
            attempt_row
            for user_id, cycle_expires_at in users
            for attempt_row in _attempt_rows_for_cycle(user_id, cycle_expires_at, now)
        ]
        try:
            await db.execute(
                pg_insert(AutopayAttempt).values(rows).on_conflict_do_nothing(
                    constraint="uq_autopay_attempt_cycle_slot"
                )
            )
            await db.commit()
        except IntegrityError:
            await db.rollback()
            logger.exception("Autopay attempt batch insert failed for users %s through %s", users[0].id, users[-1].id)


async def _resolve_plan_and_period(db: AsyncSession, user: User) -> tuple[Plan | None, PlanPeriod | None]:
    plan = await renewal_period.current_plan(db, user)
    period = await renewal_period.resolve_renewal_period(db, user, plan)
    if plan is None or period is None:
        return None, None
    if not user_service.plan_visible_to_user(plan, user):
        return None, None
    if not user_service.plan_purchasable_by_user(plan, user, datetime.now(timezone.utc)):
        return None, None
    return plan, period


async def _rolling_guard_blocks(
    db: AsyncSession, user_id: int, cycle_expires_at: datetime,
    exclude_attempt_id: int | None = None,
) -> bool:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=_ROLLING_GUARD_HOURS)
    query = select(AutopayAttempt.id).where(
        AutopayAttempt.user_id == user_id, AutopayAttempt.cycle_expires_at == cycle_expires_at,
        or_(
            AutopayAttempt.status.in_(_CYCLE_BLOCKING_STATUSES),
            and_(AutopayAttempt.status.in_(_RECENT_FAILURE_STATUSES), AutopayAttempt.updated_at >= cutoff),
        ),
    )
    if exclude_attempt_id is not None:
        query = query.where(AutopayAttempt.id != exclude_attempt_id)
    result = await db.execute(query.limit(1))
    return result.scalar_one_or_none() is not None


async def _claim_attempt(db: AsyncSession, attempt_id: int) -> bool:
    result = await db.execute(
        update(AutopayAttempt).where(AutopayAttempt.id == attempt_id, AutopayAttempt.status == "pending")
        .values(status="charging")
    )
    await db.commit()
    return result.rowcount > 0


async def cancel_pending_attempts(db: AsyncSession, user_id: int) -> None:
    await db.execute(
        update(AutopayAttempt)
        .where(AutopayAttempt.user_id == user_id, AutopayAttempt.status == "pending")
        .values(status="cancelled")
    )
    await db.commit()


async def _cancel_cycle_siblings(db: AsyncSession, user_id: int, cycle_expires_at: datetime, exclude_id: int) -> None:
    await db.execute(
        update(AutopayAttempt).where(
            AutopayAttempt.user_id == user_id, AutopayAttempt.cycle_expires_at == cycle_expires_at,
            AutopayAttempt.id != exclude_id, AutopayAttempt.status == "pending",
        ).values(status="cancelled")
    )
    await db.commit()


async def charge_attempt(
    db: AsyncSession,
    attempt: AutopayAttempt,
    community_membership_override: bool | None = None,
) -> None:
    await lock_accounting(db)
    result = await db.execute(
        select(User).where(User.id == attempt.user_id).with_for_update().execution_options(populate_existing=True)
    )
    user = result.scalar_one_or_none()
    if user is None:
        attempt.status = "failed_error"
        await db.commit()
        return

    await db.refresh(attempt)
    if attempt.status != "charging":
        await db.commit()
        return

    active_delivery = await db.scalar(select(SubscriptionProvisioning.id).where(
        SubscriptionProvisioning.user_id == user.id,
        SubscriptionProvisioning.status.in_(("prepared", "dispatching", "reconciliation_required")),
    ).limit(1))
    if active_delivery is not None:
        # Both paths lock the user before checking. Retry later without charging.
        attempt.status = "pending"
        await db.commit()
        return

    if await _rolling_guard_blocks(db, user.id, attempt.cycle_expires_at, exclude_attempt_id=attempt.id):
        attempt.status = "cancelled"
        await db.commit()
        return

    if (
        user.subscription_expires_at != attempt.cycle_expires_at
        or not user.autopay_enabled
        or user.subscription_status != "active"
        or user.is_banned
    ):
        attempt.status = "cancelled"
        await db.commit()
        return

    plan, period = await _resolve_plan_and_period(db, user)
    if plan is None or period is None:
        attempt.status = "failed_error"
        await db.commit()
        return
    addon_target = user_service.resolve_renewal_device_addon_target(user, plan)
    addon_price = Decimal("0")
    if addon_target:
        if plan.device_addon_price_per_30_days is None:
            logger.error("Autopay attempt %s cannot price existing extra devices for plan %s", attempt.id, plan.id)
            attempt.status = "failed_error"
            await db.commit()
            return
        addon_price = device_addon.calculate_addon_price(
            plan.device_addon_price_per_30_days, period.duration_days
        ) * addon_target

    price, discount_code = await user_service.compute_discounted_price(
        db, user, plan.id, period.price, period.id,
        community_membership_override=community_membership_override,
    )
    price = price + addon_price
    if price < 0:
        logger.error("Autopay attempt %s has an invalid quoted plan price", attempt.id)
        attempt.status = "failed_error"
        await db.commit()
        return

    attempt_id, user_id = attempt.id, user.id
    try:
        await lock_purchase_terms(db, plan, period)
    except HTTPException as exc:
        if exc.status_code != 409:
            raise
        await db.rollback()
        await db.scalar(select(User.id).where(User.id == user_id).with_for_update())
        current = await db.scalar(select(AutopayAttempt).where(AutopayAttempt.id == attempt_id).with_for_update())
        if current is not None and current.user_id == user_id and current.status == "charging":
            current.status = "pending"
        await db.commit()
        return
    attempt.target_expires_at = attempt.cycle_expires_at + timedelta(days=period.duration_days)
    if user.balance < price:
        attempt.status = "failed_insufficient_balance"
        await db.commit()
        return

    balance_intents = await mutate_user_balance(db, user, delta=-price)
    attempt.addon_snapshot_recorded = True
    attempt.addon_baseline_count = user.device_addon_count
    attempt.addon_baseline_pending_count = user.device_addon_pending_count
    attempt.addon_baseline_expires_at = user.device_addon_expires_at
    payment = Payment(
        user_id=user.id, plan_id=plan.id, plan_period_id=period.id, amount=price, currency="RUB",
        provider="balance", status="pending", payment_type="subscription", payment_method="balance",
        confirmation_method="autopay", promo_code=discount_code, autopay_attempt_id=attempt.id,
        device_addon_target=addon_target,
    )
    db.add(payment)
    await db.flush()
    attempt.payment_id = payment.id
    attempt.status = "charged_pending_provision"
    await db.commit()
    await dispatch_panel_intents(db, balance_intents)

    await finalize_provisioning(db, attempt)


@dataclass
class _ChargedCycle:
    user: User
    attempt: AutopayAttempt
    payment: Payment | None
    plan: Plan | None
    period: PlanPeriod | None


async def _lock_charged_cycle(db: AsyncSession, attempt_id: int, user_id: int) -> _ChargedCycle | None:
    await lock_accounting(db)
    user = await db.scalar(
        select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True)
    )
    attempt = await db.scalar(
        select(AutopayAttempt).where(AutopayAttempt.id == attempt_id)
        .with_for_update().execution_options(populate_existing=True)
    )
    if attempt is None or attempt.status != "charged_pending_provision":
        await db.commit()
        return None

    payment_ref = (
        Payment.id == attempt.payment_id if attempt.payment_id is not None
        else Payment.autopay_attempt_id == attempt.id
    )
    payment = await db.scalar(
        select(Payment).where(payment_ref).with_for_update().execution_options(populate_existing=True)
    )
    plan = period = None
    if payment is not None and payment.plan_id is not None:
        plan = await db.scalar(select(Plan).where(Plan.id == payment.plan_id).execution_options(populate_existing=True))
        if payment.plan_period_id is not None:
            period = await db.get(PlanPeriod, payment.plan_period_id)
    return _ChargedCycle(user=user, attempt=attempt, payment=payment, plan=plan, period=period)


def _charged_entitlement_valid(cycle: _ChargedCycle) -> bool:
    payment = cycle.payment
    return (
        cycle.user is not None
        and payment is not None
        and payment.status == "pending"
        and payment.user_id == cycle.attempt.user_id
        and payment.autopay_attempt_id in (None, cycle.attempt.id)
        and cycle.plan is not None
        and (payment.plan_period_id is None or (
            cycle.period is not None and cycle.period.plan_id == cycle.plan.id
        ))
        and cycle.attempt.target_expires_at is not None
        and (not cycle.attempt.addon_snapshot_recorded or (
            payment.device_addon_target is not None
            and cycle.user.device_addon_count == cycle.attempt.addon_baseline_count
            and cycle.user.device_addon_pending_count == cycle.attempt.addon_baseline_pending_count
            and cycle.user.device_addon_expires_at == cycle.attempt.addon_baseline_expires_at
        ))
    )


async def _superseded(db: AsyncSession, cycle: _ChargedCycle) -> bool:
    user, attempt, payment = cycle.user, cycle.attempt, cycle.payment
    expected_expiries = ((attempt.cycle_expires_at,) if attempt.addon_snapshot_recorded
                         else (attempt.cycle_expires_at, attempt.target_expires_at))
    if user.subscription_expires_at not in expected_expiries:
        return True
    if user.current_plan_name != cycle.plan.name:
        return True
    newer_purchase = await db.scalar(
        select(Payment.id).where(
            Payment.user_id == user.id, Payment.id != payment.id,
            Payment.payment_type == "subscription", Payment.status == "completed",
            Payment.completed_at >= payment.created_at,
        ).limit(1)
    )
    return newer_purchase is not None


async def _mark_reconciliation_required(db: AsyncSession, cycle: _ChargedCycle, reason: str) -> None:
    cycle.attempt.status = "autopay_reconciliation_required"
    logger.error("Autopay attempt %s requires reconciliation: %s", cycle.attempt.id, reason)
    await db.commit()


def _refund_locked(cycle: _ChargedCycle, reason: str, initiated_by: str) -> AutopayRefund:
    cycle.attempt.status = "failed_provisioning_refunded"
    cycle.payment.status = "refunded"
    return AutopayRefund(
        user_id=cycle.user.id, autopay_attempt_id=cycle.attempt.id, payment_id=cycle.payment.id,
        amount=cycle.payment.amount, reason=reason[:500], initiated_by=initiated_by,
    )


def _panel_result_matches_push(
    push: provisioning.RemnawavePush, result: provisioning.RemnawavePushResult, expected_id: int | None,
) -> bool:
    remote = result.rw_user
    if not isinstance(remote, dict):
        return False
    if expected_id is not None:
        if str(remote.get("id")) != str(expected_id):
            return False
    elif not push.username or remote.get("username") != push.username:
        return False
    required = {"expireAt", "status", "hwidDeviceLimit", "activeInternalSquads", "trafficLimitBytes",
                "trafficLimitStrategy", "tag"}
    if not required.issubset(remote):
        return False
    if not isinstance(remote.get("activeInternalSquads"), list) or not isinstance(remote.get("expireAt"), str):
        return False
    try:
        expiry = remnawave.parse_datetime(remote.get("expireAt"))
        if expiry is None or expiry.tzinfo is None:
            return False
    except (TypeError, ValueError):
        return False
    return bool(
        expiry is not None and abs(expiry - push.expire_at) < timedelta(milliseconds=1) and remote.get("status") == push.status
        and remote.get("hwidDeviceLimit") == push.fields.get("hwid_device_limit")
        and set(remnawave.normalize_squad_uuids(remote.get("activeInternalSquads")))
            == set(push.fields.get("active_internal_squads") or [])
        and (remote.get("trafficLimitBytes") or 0) == (push.traffic_limit_bytes or 0)
        and remote.get("trafficLimitStrategy") == push.fields.get("traffic_limit_strategy")
        and remote.get("tag") == push.fields.get("tag")
    )


async def finalize_provisioning(db: AsyncSession, attempt: AutopayAttempt) -> None:
    cycle = await _lock_charged_cycle(db, attempt.id, attempt.user_id)
    if cycle is None:
        return
    # This marker is committed before the network call. A second worker may
    # neither dispatch again nor infer that an interrupted request failed.
    if cycle.attempt.panel_dispatch_started:
        await db.commit()
        return
    if not _charged_entitlement_valid(cycle):
        await _mark_reconciliation_required(db, cycle, "charged payment entitlement is missing or invalid")
        return
    if cycle.user.is_banned or cycle.user.subscription_state_locked or cycle.user.subscription_frozen_at is not None:
        await _mark_reconciliation_required(db, cycle, "account became restricted before panel delivery")
        return
    if await _superseded(db, cycle):
        # No request was dispatched: the marker was checked under these locks.
        # Return the unused charge without issuing a second panel write.
        refund_intents = await mutate_user_balance(db, cycle.user, delta=cycle.payment.amount)
        db.add(_refund_locked(cycle, "subscription changed before panel delivery", "autopay_superseded"))
        await db.execute(update(AutopayAttempt).where(
            AutopayAttempt.user_id == cycle.user.id,
            AutopayAttempt.cycle_expires_at == cycle.attempt.cycle_expires_at,
            AutopayAttempt.id != cycle.attempt.id,
            AutopayAttempt.status.in_(("pending", "charging")),
        ).values(status="cancelled"))
        await db.commit()
        await dispatch_panel_intents(db, refund_intents)
        return

    overrides = {
        field: getattr(cycle.user, field)
        for field in (*provisioning.RENEWAL_OVERRIDE_FIELDS, "remnawave_description_synced",
                      "device_addon_count", "device_addon_pending_count", "device_addon_expires_at",
                      "traffic_reset_anchor_at", "traffic_reset_last_at")
    }
    if cycle.attempt.addon_snapshot_recorded:
        target_addons = cycle.payment.device_addon_target
        cycle.user.device_addon_count = target_addons
        cycle.user.device_addon_pending_count = None
        cycle.user.device_addon_expires_at = cycle.attempt.target_expires_at if target_addons else None
    push = await provisioning.prepare_remnawave_push(
        db, cycle.user, cycle.attempt.target_expires_at,
        traffic_limit_bytes=cycle.plan.traffic_limit_bytes, plan=cycle.plan,
        clear_non_permanent_overrides=True,
    )
    for field, value in overrides.items():
        setattr(cycle.user, field, value)
    from app.services.plan_sync import remnawave_plan_config_signature
    from app.services.subscription_provisioning import snapshot_user_entitlement

    user_snapshot = snapshot_user_entitlement(cycle.user)
    expected_panel_id = cycle.user.remnawave_numeric_id
    plan_snapshot = (cycle.plan.id, cycle.plan.name, cycle.plan.config_revision,
                     remnawave_plan_config_signature(cycle.plan))
    from app.services import panel_delivery

    snapshot = panel_delivery.serialize_push(push, require_panel_success=True)
    snapshot["no_local_apply"] = True
    intent = await panel_delivery.stage_panel_delivery(
        db, cycle.user, snapshot, entitlement=user_snapshot, payment=cycle.payment,
    )
    intent_id = intent.id
    # This marker is committed before the network call. A second worker may
    # neither dispatch again nor infer that an interrupted request failed.
    cycle.attempt.panel_dispatch_started = True
    await db.commit()

    factory = panel_delivery._session_factory_for(db)
    try:
        outcome = await panel_delivery.dispatch_panel_delivery(
            intent_id, session_factory=factory, wait=False,
        )
    except remnawave.RemnawaveUnavailable:
        return
    except remnawave.RemnawaveSquadNotFound as exc:
        if push.plan is not None:
            try:
                await provisioning._auto_disable_plan_for_squad_failure(push.plan, attempts=3)
            except Exception:
                logger.exception("Failed to disable plan %s after autopay squad failure", push.plan.id)
        await _refund_and_fail(db, cycle.user, cycle.attempt, cycle.payment, reason=str(exc))
        return
    except remnawave.RemnawaveError as exc:
        await _refund_and_fail(db, cycle.user, cycle.attempt, cycle.payment, reason=str(exc))
        return
    if outcome.status in ("busy", "reconciliation_required"):
        return
    if outcome.status != "completed":
        await _mark_reconciliation_required(db, cycle, f"panel delivery outcome {outcome.status}")
        return
    result = outcome.result

    cycle = await _lock_charged_cycle(db, attempt.id, attempt.user_id)
    if cycle is None:
        return
    if not _charged_entitlement_valid(cycle):
        await _mark_reconciliation_required(db, cycle, "charged payment changed during provisioning")
        return
    attempt_id, user_id = cycle.attempt.id, cycle.user.id
    try:
        await lock_purchase_terms(db, cycle.plan, cycle.period)
    except HTTPException as exc:
        if exc.status_code != 409:
            raise
        await db.rollback()
        current = await _lock_charged_cycle(db, attempt_id, user_id)
        if current is not None:
            await _mark_reconciliation_required(db, current, "plan changed or is being edited during panel delivery")
        return
    await db.refresh(cycle.plan)
    current_plan = (cycle.plan.id, cycle.plan.name, cycle.plan.config_revision,
                    remnawave_plan_config_signature(cycle.plan))
    if current_plan != plan_snapshot:
        await _mark_reconciliation_required(db, cycle, "plan changed during provisioning")
        return
    if await _superseded(db, cycle):
        await _mark_reconciliation_required(db, cycle, "subscription changed during panel delivery")
        return
    if snapshot_user_entitlement(cycle.user) != user_snapshot:
        await _mark_reconciliation_required(db, cycle, "user entitlement changed during provisioning")
        return
    if not _panel_result_matches_push(push, result, expected_panel_id):
        await _mark_reconciliation_required(db, cycle, "panel response does not confirm the paid entitlement")
        return

    from app.services import remnawave_profile_cleanup

    if not await remnawave_profile_cleanup.profile_identity_application_allowed(
        db, user=cycle.user, raw=result.rw_user,
    ):
        await _mark_reconciliation_required(
            db, cycle, "panel response identity conflicts with cleanup fence"
        )
        return
    provisioning.clear_renewal_overrides(cycle.user, cycle.plan, clear_non_permanent_overrides=True)
    traffic_reset.ensure_traffic_reset_anchor(cycle.user, cycle.plan)
    provisioning.apply_remnawave_push(cycle.user, push, result)
    if cycle.period is not None:
        _, hold_status = await grant_personal_time(
            db, cycle.user, cycle.period.duration_days * 86400, datetime.now(timezone.utc),
        )
        if hold_status is None:
            cycle.user.subscription_expires_at = cycle.attempt.target_expires_at
    _complete_charged_cycle(cycle)
    await db.commit()
    await _cancel_cycle_siblings(db, cycle.user.id, cycle.attempt.cycle_expires_at, exclude_id=cycle.attempt.id)


def _complete_charged_cycle(cycle: _ChargedCycle) -> None:
    now = datetime.now(timezone.utc)
    cycle.payment.status = "completed"
    cycle.payment.completed_at = now
    cycle.user.current_plan_name = cycle.plan.name
    if cycle.attempt.addon_snapshot_recorded:
        target = cycle.payment.device_addon_target
        cycle.user.device_addon_count = target
        cycle.user.device_addon_pending_count = None
        cycle.user.device_addon_expires_at = cycle.attempt.target_expires_at if target else None
    if cycle.period is not None:
        cycle.user.current_plan_period_id = cycle.period.id
    cycle.attempt.status = "succeeded"


async def _refund_and_fail_locked(db: AsyncSession, cycle: _ChargedCycle, reason: str) -> None:
    user, attempt = cycle.user, cycle.attempt
    if (
        not attempt.addon_snapshot_recorded and user.subscription_expires_at == attempt.cycle_expires_at
        and user.device_addon_expires_at is not None
        and user.device_addon_expires_at == attempt.target_expires_at
    ):
        user.device_addon_expires_at = attempt.cycle_expires_at
    refund_intents = await mutate_user_balance(db, cycle.user, delta=cycle.payment.amount)
    db.add(_refund_locked(cycle, reason, _REFUND_REASON_PROVISIONING_FAILURE))
    logger.error("Autopay provisioning permanently failed for user %s, refunded: %s", cycle.user.id, reason)
    await db.commit()
    await dispatch_panel_intents(db, refund_intents)


async def _refund_and_fail(db: AsyncSession, user: User, attempt: AutopayAttempt, payment: Payment, reason: str) -> None:
    cycle = await _lock_charged_cycle(db, attempt.id, user.id)
    if cycle is None:
        logger.warning(
            "Autopay refund for attempt %s skipped: the charge is no longer awaiting provisioning", attempt.id,
        )
        return
    if cycle.user is None or cycle.payment is None or cycle.payment.status != "pending":
        await _mark_reconciliation_required(db, cycle, "charged payment is missing for the refund")
        return
    await _refund_and_fail_locked(db, cycle, reason)


async def recover_stuck_attempts(db: AsyncSession) -> None:
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=_STUCK_SAFETY_WINDOW_MINUTES)
    high_water_id = await db.scalar(select(func.max(AutopayAttempt.id)))
    if high_water_id is None:
        return

    last_attempt_id = 0
    while last_attempt_id < high_water_id:
        attempt_ids = (await db.scalars(
            select(AutopayAttempt.id).where(
                AutopayAttempt.id > last_attempt_id,
                AutopayAttempt.id <= high_water_id,
                AutopayAttempt.status == "charging",
                AutopayAttempt.updated_at < cutoff,
            ).order_by(AutopayAttempt.id).limit(_BATCH_SIZE)
        )).all()
        if not attempt_ids:
            break
        last_attempt_id = attempt_ids[-1]
        await db.execute(
            update(AutopayAttempt).where(
                AutopayAttempt.id.in_(attempt_ids),
                AutopayAttempt.status == "charging",
                AutopayAttempt.updated_at < cutoff,
            ).values(status="pending")
        )
        await db.commit()

    last_attempt_id = 0
    while last_attempt_id < high_water_id:
        stuck_provisioning = (await db.execute(
            select(AutopayAttempt.id, AutopayAttempt.user_id).where(
                AutopayAttempt.id > last_attempt_id,
                AutopayAttempt.id <= high_water_id,
                AutopayAttempt.status == "charged_pending_provision",
                AutopayAttempt.updated_at < cutoff,
            ).order_by(AutopayAttempt.id).limit(_BATCH_SIZE)
        )).all()
        if not stuck_provisioning:
            break
        last_attempt_id = stuck_provisioning[-1].id
        for attempt_id, user_id in stuck_provisioning:
            try:
                await _recover_one_charged_pending_provision(db, attempt_id, user_id)
            except Exception:
                await db.rollback()
                logger.exception("Autopay recovery of attempt %s failed", attempt_id)


def _remote_confirms_autopay(cycle: _ChargedCycle, remote: dict) -> bool:
    if not isinstance(remote, dict) or cycle.plan is None or cycle.attempt.target_expires_at is None:
        return False
    if cycle.user.remnawave_numeric_id is not None:
        if remote.get("id") is not None and str(remote.get("id")) != str(cycle.user.remnawave_numeric_id):
            return False
    if "status" in remote and str(remote.get("status")).upper() != "ACTIVE":
        return False
    try:
        remote_expire = remnawave.parse_datetime(remote.get("expireAt"))
    except (TypeError, ValueError):
        return False
    if (remote_expire is None or remote_expire.tzinfo is None
            or abs(remote_expire - cycle.attempt.target_expires_at) >= timedelta(milliseconds=1)):
        # Fake legacy panels may use second precision; allow >= target only
        # when no sub-second data is present.
        if remote_expire is None or remote_expire.tzinfo is None:
            return False
        if remote_expire < cycle.attempt.target_expires_at:
            return False
    if "activeInternalSquads" in remote:
        expected_squads = list(cycle.plan.squad_ids or [])
        if cycle.user.is_banned or cycle.user.subscription_frozen_at is not None:
            expected_squads = []
        if set(remnawave.normalize_squad_uuids(remote.get("activeInternalSquads"))) != set(expected_squads):
            return False
    if "hwidDeviceLimit" in remote:
        from app.services.user.identity import compute_remnawave_fields
        old_count = cycle.user.device_addon_count
        old_pending = cycle.user.device_addon_pending_count
        old_expiry = cycle.user.device_addon_expires_at
        try:
            cycle.user.device_addon_count = cycle.payment.device_addon_target or 0
            cycle.user.device_addon_pending_count = None
            cycle.user.device_addon_expires_at = (
                cycle.attempt.target_expires_at if cycle.user.device_addon_count else None
            )
            expected_limit = compute_remnawave_fields(cycle.plan, cycle.user)["hwid_device_limit"]
        finally:
            cycle.user.device_addon_count = old_count
            cycle.user.device_addon_pending_count = old_pending
            cycle.user.device_addon_expires_at = old_expiry
        if remote.get("hwidDeviceLimit") != expected_limit:
            return False
    if "tag" in remote:
        expected_tag = "TRIAL" if cycle.plan.plan_type == "trial" else "PAID"
        if remote.get("tag") != expected_tag:
            return False
    return True


async def _confirm_autopay_completion(db, cycle: _ChargedCycle, attempt_id: int, user_id: int) -> None:
    from app.services.subscription_segments import grant_personal_time

    target = cycle.attempt.target_expires_at
    provisioning.clear_renewal_overrides(cycle.user, cycle.plan, clear_non_permanent_overrides=True)
    traffic_reset.ensure_traffic_reset_anchor(cycle.user, cycle.plan)
    if cycle.period is not None:
        _, hold_status = await grant_personal_time(
            db, cycle.user, cycle.period.duration_days * 86400, datetime.now(timezone.utc),
        )
        if hold_status is None:
            cycle.user.subscription_expires_at = target
    else:
        cycle.user.subscription_expires_at = target
    _complete_charged_cycle(cycle)
    if cycle.payment is not None:
        from app.models import SubscriptionProvisioning
        intent = await db.scalar(select(SubscriptionProvisioning).where(
            SubscriptionProvisioning.payment_id == cycle.payment.id
        ).with_for_update().execution_options(populate_existing=True))
        if intent is not None and intent.status != "completed":
            intent.status = "completed"
    await db.commit()
    await _cancel_cycle_siblings(db, user_id, cycle.attempt.cycle_expires_at, exclude_id=attempt_id)


async def _recover_one_charged_pending_provision(db: AsyncSession, attempt_id: int, user_id: int) -> None:
    cycle = await _lock_charged_cycle(db, attempt_id, user_id)
    if cycle is None:
        return
    if not _charged_entitlement_valid(cycle):
        await _mark_reconciliation_required(db, cycle, "charged payment entitlement is missing or invalid")
        return
    if cycle.attempt.addon_snapshot_recorded and not cycle.attempt.panel_dispatch_started:
        # A committed charge without a dispatch marker has not reached the
        # panel; finalize acquires the marker atomically before sending.
        attempt = cycle.attempt
        await db.commit()
        await finalize_provisioning(db, attempt)
        return
    if cycle.user.remnawave_numeric_id is None:
        await _mark_reconciliation_required(db, cycle, "user has no Remnawave profile to verify")
        return
    if not cycle.attempt.panel_dispatch_started and await _superseded(db, cycle):
        await _mark_reconciliation_required(db, cycle, "subscription changed before recovery")
        return
    if cycle.attempt.panel_dispatch_started and (
            cycle.user.is_banned or cycle.user.subscription_frozen_at is not None
            or cycle.user.subscription_state_locked
    ):
        await _mark_reconciliation_required(db, cycle, "account became restricted during panel delivery")
        return

    remnawave_id = cycle.user.remnawave_numeric_id
    was_dispatched = cycle.attempt.panel_dispatch_started
    await db.commit()
    try:
        remote = await remnawave.get_user_by_id(remnawave_id)
    except remnawave.RemnawaveError as exc:
        cycle = await _lock_charged_cycle(db, attempt_id, user_id)
        if cycle is not None:
            await _mark_reconciliation_required(db, cycle, f"Remnawave profile lookup failed: {exc}")
        return

    cycle = await _lock_charged_cycle(db, attempt_id, user_id)
    if cycle is None:
        return
    if not _charged_entitlement_valid(cycle):
        await _mark_reconciliation_required(db, cycle, "charged payment changed during recovery")
        return
    if await _superseded(db, cycle):
        await _mark_reconciliation_required(db, cycle, "subscription changed during recovery")
        return

    target = cycle.attempt.target_expires_at
    if was_dispatched:
        if _remote_confirms_autopay(cycle, remote):
            await _confirm_autopay_completion(db, cycle, attempt_id, user_id)
        else:
            # A dispatched request with an unknown outcome is never blindly
            # resent or refunded; it remains for operator reconciliation.
            await _mark_reconciliation_required(db, cycle, "interrupted panel delivery has an unknown outcome")
        return

    remote_expire = remnawave.parse_datetime(remote.get("expireAt")) if remote else None
    if remote_expire is not None and remote_expire >= target:
        await _confirm_autopay_completion(db, cycle, attempt_id, user_id)
        return

    if remote_expire is not None and remote_expire < cycle.attempt.cycle_expires_at + timedelta(minutes=1):
        attempt = cycle.attempt
        await db.commit()
        await finalize_provisioning(db, attempt)
        return

    await _mark_reconciliation_required(db, cycle, "Remnawave expiry matches neither the old nor the paid cycle")


def _has_later_due_attempt(candidate, newer, now: datetime, high_water_id: int):
    return exists(
        select(1).select_from(newer).where(
            newer.id <= high_water_id,
            newer.user_id == candidate.user_id,
            newer.cycle_expires_at == candidate.cycle_expires_at,
            newer.status == "pending",
            newer.scheduled_for <= now,
            or_(
                newer.scheduled_for > candidate.scheduled_for,
                and_(newer.scheduled_for == candidate.scheduled_for, newer.id > candidate.id),
            ),
        )
    )


async def _cancel_superseded_due_attempts(db: AsyncSession, now: datetime, high_water_id: int) -> None:
    newer = aliased(AutopayAttempt)
    await db.execute(
        update(AutopayAttempt).where(
            AutopayAttempt.id <= high_water_id,
            AutopayAttempt.status == "pending",
            AutopayAttempt.scheduled_for <= now,
            _has_later_due_attempt(AutopayAttempt, newer, now, high_water_id),
        ).values(status="cancelled").execution_options(synchronize_session=False)
    )
    await db.commit()


async def run_tick(db: AsyncSession) -> None:
    await recover_stuck_attempts(db)
    await renewal_period.assign_missing_renewal_periods(db)
    await _ensure_attempts_for_active_users(db, datetime.now(timezone.utc))

    now = datetime.now(timezone.utc)
    high_water_id = await db.scalar(
        select(func.max(AutopayAttempt.id)).where(
            AutopayAttempt.status == "pending", AutopayAttempt.scheduled_for <= now,
        )
    )
    if high_water_id is None:
        return
    await _cancel_superseded_due_attempts(db, now, high_water_id)

    candidate = aliased(AutopayAttempt)
    newer = aliased(AutopayAttempt)
    last_attempt_id = 0
    while last_attempt_id < high_water_id:
        due_attempts = (await db.execute(
            select(candidate.id, candidate.user_id, candidate.cycle_expires_at).where(
                candidate.id > last_attempt_id,
                candidate.id <= high_water_id,
                candidate.status == "pending",
                candidate.scheduled_for <= now,
                ~_has_later_due_attempt(candidate, newer, now, high_water_id),
            ).order_by(candidate.id).limit(_BATCH_SIZE)
        )).all()
        if not due_attempts:
            break
        last_attempt_id = due_attempts[-1].id

        for attempt_id, user_id, cycle_expires_at in due_attempts:
            attempt = await db.get(AutopayAttempt, attempt_id)
            if attempt is None or attempt.status != "pending":
                continue
            user = await db.get(User, user_id)
            if user is None or user.subscription_expires_at != cycle_expires_at:
                continue
            if not user.autopay_enabled:
                await cancel_pending_attempts(db, user.id)
                continue
            if user.subscription_status != "active" or user.is_banned:
                attempt.status = "cancelled"
                await db.commit()
                continue
            if await _rolling_guard_blocks(db, user_id, cycle_expires_at):
                continue
            membership_override = await _membership_for_charge(db, attempt, user, now)
            if membership_override is _DEFERRED:
                continue
            if not await _claim_attempt(db, attempt.id):
                continue
            await db.refresh(attempt)
            try:
                await charge_attempt(db, attempt, membership_override)
            except Exception:
                await db.rollback()
                logger.exception("autopay attempt %s crashed mid-charge", attempt_id)


async def _membership_for_charge(
    db: AsyncSession, attempt: AutopayAttempt, user: User, now: datetime
) -> bool | None | object:
    if user.telegram_id is None:
        return None
    attempt_id, user_id = attempt.id, user.id
    deadline = attempt.cycle_expires_at - _MEMBERSHIP_DEFERRAL_DEADLINE
    await db.commit()
    check = await community_discount.refresh_membership(user.telegram_id)
    if not check.configured:
        return None
    if check.verified:
        return check.is_member
    if now < deadline:
        logger.info(
            "Autopay attempt %s deferred: community membership could not be verified; "
            "from %s the charge uses the stored membership state",
            attempt_id, deadline.isoformat(),
        )
        return _DEFERRED
    stored = await community_discount.stored_membership(user_id)
    logger.info(
        "Autopay attempt %s proceeds with the stored community membership state (member=%s): "
        "Telegram check unavailable past the deferral deadline",
        attempt_id, stored,
    )
    return stored
