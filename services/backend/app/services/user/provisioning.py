from dataclasses import dataclass
import asyncio
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
import logging

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import DBAPIError

from app.database import AsyncSessionFactory
from app.models import AutopayAttempt, Payment, Plan, User
from app.services import device_addon, notify, remnawave, remnawave_profiles, traffic_reset
from app.services.user.accounts import get_preferred_email
from app.services.user.identity import (
    build_remnawave_username,
    compute_effective_traffic_limit_bytes,
    compute_remnawave_fields,
    fallback_identity_email,
)
from app.services.user.pricing import price_device_addon_increase
from app.services.plan_purchase_lock import lock_purchase_terms

logger = logging.getLogger(__name__)


async def _auto_disable_plan_for_squad_failure(plan: Plan, *, attempts: int = 1) -> None:
    for attempt in range(attempts):
        try:
            async with AsyncSessionFactory() as side_db:
                await side_db.scalar(select(Plan.id).where(Plan.id == plan.id).with_for_update(nowait=True))
                result = await side_db.execute(
                    update(Plan).where(Plan.id == plan.id, Plan.is_active.is_(True),
                                       Plan.config_revision == plan.config_revision,
                                       Plan.squad_ids == list(plan.squad_ids or [])).values(is_active=False)
                )
                await side_db.commit()
                if not result.rowcount:
                    logger.info("Plan %s changed or was disabled before squad failure handling", plan.id)
                    return
                break
        except DBAPIError as exc:
            cause = exc.orig
            code = getattr(cause, "sqlstate", None) or getattr(getattr(cause, "__cause__", None), "sqlstate", None)
            if code != "55P03":
                raise
            if attempt + 1 == attempts:
                logger.error("Plan %s could not be auto-disabled while locked; manual retry is required", plan.id)
                return
            await asyncio.sleep(0.05 * (attempt + 1))

    logger.error(
        "Plan '%s' (id=%s) auto-disabled for sale — Remnawave confirmed one of its "
        "squad_ids no longer exists (errorCode A018)", plan.name, plan.id,
    )
    try:
        await notify.notify_plan_auto_disabled(plan.name, plan.squad_ids or [])
    except Exception as exc:
        logger.error("Failed to send plan-auto-disabled notification: %s", exc)


@dataclass
class RemnawavePush:
    username: str
    telegram_id: int | None
    email: str | None
    expire_at: datetime
    traffic_limit_bytes: int | None
    fields: dict
    plan: Plan | None
    short_uuid: str | None
    status: str
    vless_uuid: str | None = None
    trojan_password: str | None = None
    ss_password: str | None = None
    created_at: datetime | None = None


@dataclass
class RemnawavePushResult:
    rw_user: dict | None
    created: bool = False


RENEWAL_OVERRIDE_FIELDS = (
    "traffic_limit_override_bytes",
    "traffic_limit_override_permanent",
    "traffic_limit_override_source",
    "device_limit_override",
    "device_limit_override_permanent",
    "device_limit_override_source",
    "planless_migration_pending",
    "subscription_state_locked",
)


def clear_renewal_overrides(
    user: User,
    plan: Plan | None,
    clear_non_permanent_overrides: bool = False,
    clear_admin_device_override: bool = False,
) -> None:
    if clear_non_permanent_overrides:
        planless_migration_activation = bool(
            plan is not None
            and (
                user.planless_migration_pending
                or (
                    user.current_plan_name is None
                    and user.subscription_expires_at is not None
                    and user.subscription_status in ("active", "expired")
                )
            )
        )
        if planless_migration_activation:
            if user.traffic_limit_override_source in (None, "migration"):
                user.traffic_limit_override_bytes = None
                user.traffic_limit_override_permanent = False
                user.traffic_limit_override_source = None
            if user.device_limit_override_source in (None, "migration"):
                user.device_limit_override = None
                user.device_limit_override_permanent = False
                user.device_limit_override_source = None
            user.planless_migration_pending = False
        if user.traffic_limit_override_bytes is not None and not user.traffic_limit_override_permanent:
            user.traffic_limit_override_bytes = None
            user.traffic_limit_override_source = None
        if user.device_limit_override_source == "admin":
            user.device_limit_override = None
            user.device_limit_override_permanent = False
            user.device_limit_override_source = None
        elif (
            user.device_limit_override is not None
            and not user.device_limit_override_permanent
            and user.device_limit_override_source != "migration"
        ):
            user.device_limit_override = None
            user.device_limit_override_source = None
        user.subscription_state_locked = False

    if clear_admin_device_override and user.device_limit_override_source != "migration":
        user.device_limit_override = None
        user.device_limit_override_permanent = False
        user.device_limit_override_source = None


async def prepare_remnawave_push(
    db: AsyncSession,
    user: User,
    expire_at: datetime,
    traffic_limit_bytes: int | None = None,
    plan: Plan | None = None,
    clear_non_permanent_overrides: bool = False,
    short_uuid: str | None = None,
    clear_admin_device_override: bool = False,
) -> RemnawavePush:
    profile_snapshot = user.remnawave_profile_snapshot if isinstance(user.remnawave_profile_snapshot, dict) else {}
    rw_username = build_remnawave_username(user)
    rw_telegram_id = user.telegram_id
    rw_email: str | None = None
    if rw_telegram_id is None:
        rw_email, _ = await get_preferred_email(db, user)
        if rw_email is None:
            rw_email = fallback_identity_email(user)
            logger.info(
                "Remnawave push for user %s has no verified contact; using the fallback identity email",
                user.id,
            )

    clear_renewal_overrides(
        user, plan,
        clear_non_permanent_overrides=clear_non_permanent_overrides,
        clear_admin_device_override=clear_admin_device_override,
    )

    rw_fields = compute_remnawave_fields(plan, user) if plan else {}
    if plan is not None:
        traffic_reset.ensure_traffic_reset_anchor(user, plan)
    if plan is not None and user.remnawave_description != rw_fields["description"]:
        user.remnawave_description_synced = False
    effective_traffic_limit_bytes = traffic_limit_bytes
    if plan is not None:
        effective_traffic_limit_bytes = compute_effective_traffic_limit_bytes(plan, user)

    return RemnawavePush(
        username=rw_username,
        telegram_id=rw_telegram_id,
        email=rw_email,
        expire_at=expire_at,
        traffic_limit_bytes=effective_traffic_limit_bytes,
        fields=rw_fields,
        plan=plan,
        short_uuid=short_uuid or user.remnawave_short_uuid or profile_snapshot.get("short_uuid"),
        status="DISABLED" if user.is_banned or user.subscription_frozen_at is not None else "ACTIVE",
        vless_uuid=profile_snapshot.get("vless_uuid"),
        trojan_password=profile_snapshot.get("trojan_password"),
        ss_password=profile_snapshot.get("ss_password"),
        created_at=remnawave_profiles._parse_datetime(profile_snapshot.get("created_at")),
    )


async def _find_owned_collision(
    push: RemnawavePush, exc: remnawave.RemnawaveError,
) -> dict | None:
    raw = None
    if isinstance(exc, remnawave.RemnawaveUsernameTaken):
        raw = await remnawave.find_user_by_username(push.username)
        if raw is None and push.short_uuid:
            raw = await remnawave.find_user_by_short_uuid(push.short_uuid)
    elif isinstance(exc, remnawave.RemnawaveSubscriptionUuidTaken):
        if push.short_uuid:
            raw = await remnawave.find_user_by_short_uuid(push.short_uuid)
        if raw is None:
            raw = await remnawave.find_user_by_username(push.username)
    if raw is None:
        return None
    emails = {push.email.strip().lower()} if isinstance(push.email, str) and push.email.strip() else set()
    if not remnawave_profiles.profile_matches_contact(
        raw, telegram_id=push.telegram_id, emails=emails, username=push.username,
    ):
        logger.warning("Remnawave profile collision is not owned by the requested user profile")
        return None
    return raw


async def _create_remnawave_profile(push: RemnawavePush, *, require_panel_success: bool = False) -> RemnawavePushResult:
    try:
        create_kwargs = dict(
            telegram_id=push.telegram_id,
            email=push.email,
            username=push.username,
            expire_at=push.expire_at,
            traffic_limit_bytes=push.traffic_limit_bytes,
            short_uuid=push.short_uuid,
            **push.fields,
        )
        if push.status != "ACTIVE":
            create_kwargs["status"] = push.status
        if push.vless_uuid is not None:
            create_kwargs["vless_uuid"] = push.vless_uuid
        if push.trojan_password is not None:
            create_kwargs["trojan_password"] = push.trojan_password
        if push.ss_password is not None:
            create_kwargs["ss_password"] = push.ss_password
        if push.created_at is not None:
            create_kwargs["created_at"] = push.created_at
        rw_user = await remnawave.create_user(**create_kwargs)
    except (remnawave.RemnawaveUsernameTaken, remnawave.RemnawaveSubscriptionUuidTaken) as exc:
        existing = await _find_owned_collision(push, exc)
        if existing is None or existing.get("id") is None:
            raise
        logger.warning(
            "Remnawave profile collision for %s; adopting existing profile id=%s",
            push.username, existing.get("id"),
        )
        update_kwargs = dict(
            remnawave_id=existing["id"],
            expire_at=push.expire_at,
            email=push.email,
            traffic_limit_bytes=push.traffic_limit_bytes,
            status=push.status,
            **push.fields,
        )
        if push.plan is not None and push.traffic_limit_bytes is None:
            update_kwargs["clear_traffic_limit"] = True
        rw_user = await remnawave.update_user(**update_kwargs)
        return RemnawavePushResult(rw_user=rw_user, created=True)
    except remnawave.RemnawaveSquadNotFound:
        if push.plan is not None:
            await _auto_disable_plan_for_squad_failure(push.plan)
        raise
    return RemnawavePushResult(rw_user=rw_user, created=True)


async def send_remnawave_push(user: User, push: RemnawavePush, *, require_panel_success: bool = False) -> RemnawavePushResult:
    if not user.remnawave_numeric_id:
        return await _create_remnawave_profile(push, require_panel_success=require_panel_success)
    try:
        rw_user = await remnawave.update_user(
            remnawave_id=user.remnawave_numeric_id,
            expire_at=push.expire_at,
            email=push.email,
            traffic_limit_bytes=push.traffic_limit_bytes,
            **(
                {"clear_traffic_limit": True}
                if push.plan is not None and push.traffic_limit_bytes is None
                else {}
            ),
            status=push.status,
            **push.fields,
        )
    except remnawave.RemnawaveNotFound:
        logger.warning(
            "Remnawave profile for user %s (id=%s) not found — re-provisioning from scratch",
            user.telegram_id, user.remnawave_numeric_id,
        )
        return await _create_remnawave_profile(push, require_panel_success=require_panel_success)
    except remnawave.RemnawaveSquadNotFound:
        logger.warning("Remnawave squad unavailable while renewing user %s (plan=%s)",
                       user.telegram_id, push.plan.name if push.plan else None)
        if push.plan is not None:
            await _auto_disable_plan_for_squad_failure(push.plan)
        if require_panel_success:
            raise
        return RemnawavePushResult(rw_user=None)
    return RemnawavePushResult(rw_user=rw_user)


def apply_remnawave_push(user: User, push: RemnawavePush, result: RemnawavePushResult) -> None:
    if result.rw_user is None:
        user.subscription_status = "active"
        user.subscription_expires_at = push.expire_at
        if push.plan is not None:
            user.current_plan_name = push.plan.name
        return

    if result.created:
        user.remnawave_username = result.rw_user["username"]
    if push.plan is not None:
        user.current_plan_name = push.plan.name

    _apply_remnawave_data(user, result.rw_user)
    if push.plan is not None:
        user.plan_config_revision = push.plan.config_revision
        user.remnawave_description = push.fields["description"]
        user.remnawave_description_synced = True


async def provision_remnawave(
    db: AsyncSession,
    user: User,
    expire_at: datetime,
    traffic_limit_bytes: int | None = None,
    plan: Plan | None = None,
    clear_non_permanent_overrides: bool = False,
    preserve_local_status: bool = False,
    short_uuid: str | None = None,
    clear_admin_device_override: bool = False,
    require_panel_success: bool = False,
    baseline: dict | None = None,
    panel_payment: Payment | None = None,
    ambiguous_is_error: bool = False,
) -> User:
    """Stage and deliver a subscription state outside the caller's transaction.

    The desired Remnawave payload and the caller's local changes commit as a
    durable intent; network I/O runs under a per-user advisory lock in a fresh
    session. A delayed completion is only applied when no newer local snapshot
    superseded it.
    """
    from app.services import panel_delivery
    from app.services.subscription_provisioning import snapshot_user_entitlement

    previous_status = user.subscription_status
    push = await prepare_remnawave_push(
        db, user, expire_at,
        traffic_limit_bytes=traffic_limit_bytes,
        plan=plan,
        clear_non_permanent_overrides=clear_non_permanent_overrides,
        short_uuid=short_uuid,
        clear_admin_device_override=clear_admin_device_override,
    )
    snapshot = panel_delivery.serialize_push(
        push, require_panel_success=require_panel_success,
    )
    if preserve_local_status:
        snapshot["preserve_local_status"] = True
    if plan is not None:
        # The local paid entitlement reflects the new plan immediately; a
        # definitive panel rejection restores the baseline captured by the
        # caller, while an ambiguous delivery remains fenced for reconciliation.
        user.current_plan_name = plan.name
    if panel_payment is not None:
        await db.flush()
        if isinstance(baseline, dict) and baseline.get("_restore_on_failure"):
            baseline = dict(baseline)
            payment_state = dict(baseline.get("_payment") or {"was_new": True})
            payment_state["id"] = panel_payment.id
            baseline["_payment"] = payment_state
    entitlement = snapshot_user_entitlement(user)
    intent = await panel_delivery.stage_panel_delivery(
        db, user, snapshot, entitlement=entitlement, baseline=baseline, payment=panel_payment,
    )
    intent_id = intent.id
    factory = panel_delivery._session_factory_for(db)
    await db.commit()

    async def _ambiguous(message: str, *, cause: Exception | None = None) -> User:
        await db.refresh(user)
        logger.error(
            "Subscription delivery %s for user %s requires reconciliation: %s",
            intent_id, user.id, message,
        )
        if ambiguous_is_error:
            raise remnawave.RemnawaveUnavailable(
                "subscription delivery requires reconciliation"
            ) from cause
        # Returning success prevents synchronous clients from retrying and
        # charging/granting twice after the local transaction committed.
        return user

    try:
        outcome = await panel_delivery.dispatch_panel_delivery(
            intent_id, session_factory=factory, wait=False,
        )
    except remnawave.RemnawaveError as exc:
        if not isinstance(exc, remnawave.RemnawaveUnavailable):
            raise
        return await _ambiguous("ambiguous panel outcome", cause=exc)
    except Exception as exc:
        logger.exception(
            "Subscription delivery %s for user %s failed ambiguously and requires reconciliation",
            intent_id, user.id,
        )
        if ambiguous_is_error:
            await db.refresh(user)
            raise remnawave.RemnawaveUnavailable(
                "subscription delivery requires reconciliation"
            ) from exc
        await db.refresh(user)
        return user
    await db.refresh(user)
    if outcome.status in ("completed", "busy", "reconciliation_required"):
        if outcome.status == "busy":
            # Another dispatcher holds the per-user fence and will deliver the
            # latest snapshot (including this one) before releasing it.
            return user
        if outcome.status == "reconciliation_required":
            return await _ambiguous("reconciliation required")
        if preserve_local_status and user.remnawave_numeric_id is not None:
            user.subscription_status = previous_status
            await db.commit()
        return user
    raise remnawave.RemnawaveUnavailable(f"subscription delivery did not complete: {outcome.status}")

async def users_with_unconfirmed_autopay_term(db: AsyncSession, user_ids: list[int]) -> set[int]:
    if not user_ids:
        return set()
    rows = await db.scalars(
        select(AutopayAttempt.user_id).where(
            AutopayAttempt.user_id.in_(user_ids), AutopayAttempt.status == "charged_pending_provision",
        )
    )
    return set(rows.all())


def apply_remnawave_data_keeping_term(user: User, rw_user: dict) -> None:
    expires_at, status = user.subscription_expires_at, user.subscription_status
    _apply_remnawave_data(user, rw_user)
    user.subscription_expires_at, user.subscription_status = expires_at, status


async def _reload_user_after_rollback(
    db: AsyncSession, user_id: int, fallback: User,
) -> User:
    try:
        await db.rollback()
    except Exception:  # noqa: BLE001
        pass
    try:
        reloaded = await db.scalar(
            select(User).where(User.id == user_id).execution_options(populate_existing=True)
        )
    except Exception:  # noqa: BLE001
        reloaded = None
    if reloaded is not None:
        return reloaded
    try:
        await db.refresh(fallback)
    except Exception:  # noqa: BLE001
        pass
    return fallback


async def sync_user_from_remnawave(db: AsyncSession, user: User) -> User:
    from app.services import remnawave_profile_cleanup

    numeric_id = remnawave_profile_cleanup.valid_profile_id(user.remnawave_numeric_id)
    if numeric_id is None or user.merged_into_user_id is not None:
        return user
    user_id = user.id
    try:
        rw_user = await remnawave.get_user_by_id(numeric_id)
        from app.services.subscription_segments import lock_accounting

        await lock_accounting(db)
        fresh = await db.scalar(
            select(User).where(User.id == user_id).with_for_update()
            .execution_options(populate_existing=True)
        )
        if fresh is None or fresh.merged_into_user_id is not None:
            return await _reload_user_after_rollback(db, user_id, fresh or user)
        remote_id = remnawave_profile_cleanup.valid_profile_id(
            rw_user.get("id") if isinstance(rw_user, dict) else None
        )
        if remote_id is None or remote_id != numeric_id or fresh.remnawave_numeric_id != numeric_id:
            return await _reload_user_after_rollback(db, user_id, fresh)
        if not await remnawave_profile_cleanup.profile_identity_application_allowed(
            db, user=fresh, raw=rw_user,
        ):
            return await _reload_user_after_rollback(db, user_id, fresh)
        if await users_with_unconfirmed_autopay_term(db, [fresh.id]):
            apply_remnawave_data_keeping_term(fresh, rw_user)
        else:
            _apply_remnawave_data(fresh, rw_user)
        await db.commit()
        await db.refresh(fresh)
        return fresh
    except Exception as exc:
        logger.error("Failed to sync user %s from Remnawave: %s", user.telegram_id, exc)
        return await _reload_user_after_rollback(db, user_id, user)


async def apply_device_addon(
    db: AsyncSession, user: User, plan: Plan, quantity: int,
) -> tuple[bool, str, Decimal]:
    from app.services.subscription_segments import lock_accounting
    from app.services.subscription_state import build_restore_baseline, dispatch_panel_intents, mutate_user_balance
    await lock_accounting(db)
    price, error_code = price_device_addon_increase(plan, user, quantity)
    if error_code:
        return False, error_code, price
    if price < 0:
        return False, "device_addon_unavailable", Decimal("0")

    now = datetime.now(timezone.utc)
    base_limit = user.device_limit_override if user.device_limit_override is not None else plan.device_limit_default
    active_addon = device_addon.active_addon_count(user, now)

    if user.balance < price:
        return False, "insufficient_balance", price

    await lock_purchase_terms(db, plan, None)
    plan_snapshot = SimpleNamespace(id=plan.id, name=plan.name, config_revision=plan.config_revision,
                                    squad_ids=list(plan.squad_ids or []))
    devices_before = base_limit + active_addon
    baseline = await build_restore_baseline(db, user)
    baseline["_payment"] = {"was_new": True}
    balance_intents = await mutate_user_balance(db, user, delta=-price)
    user.device_addon_count = active_addon + quantity
    user.device_addon_expires_at = user.subscription_expires_at
    user.device_addon_pending_count = None

    payment = Payment(
        user_id=user.id,
        plan_id=plan.id,
        amount=price,
        currency="RUB",
        provider="balance",
        status="completed",
        payment_type="device_addon",
        payment_method="balance",
        completed_at=now,
        confirmation_method="balance",
    )
    db.add(payment)

    try:
        user = await provision_remnawave(
            db=db, user=user, expire_at=user.subscription_expires_at, plan=plan,
            require_panel_success=True, baseline=baseline, panel_payment=payment,
        )
    except remnawave.RemnawaveSquadNotFound:
        await db.rollback()
        await _auto_disable_plan_for_squad_failure(plan_snapshot, attempts=3)
        raise

    await dispatch_panel_intents(db, balance_intents)
    await db.commit()
    name = f"{user.first_name or ''} {user.last_name or ''}".strip() or "Пользователь"
    try:
        await notify.notify_device_addon_purchase(
            name=name,
            username=user.username,
            telegram_id=user.telegram_id,
            devices_before=devices_before,
            devices_bought=quantity,
            devices_total=devices_before + quantity,
            spent=price,
            balance_after=user.balance,
            addon_expires_at=user.device_addon_expires_at,
        )
    except Exception as exc:
        logger.error("Failed to send device-addon notification for user %s: %s", user.telegram_id, exc)

    return True, "ok", price


def _apply_remnawave_data(user: User, rw_user: dict) -> None:
    remnawave_profiles.apply_profile_identity(user, rw_user)
    planless_profile = user.current_plan_name is None and user.subscription_expires_at is None
    if planless_profile and user.subscription_status == "disabled":
        user.subscription_status = "inactive"
    if (not planless_profile and not user.subscription_state_locked
            and user.subscription_segments_accounted_at is None):
        raw_status = rw_user.get("status", "INACTIVE")
        expire_raw = rw_user.get("expireAt")
        expires_at = remnawave.parse_datetime(expire_raw) if expire_raw else None
        if expires_at is not None and expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if user.is_banned and raw_status and raw_status.upper() == "DISABLED":
            effective_expiry = expires_at if expires_at is not None else user.subscription_expires_at
            user.subscription_status = (
                "active"
                if effective_expiry is not None and effective_expiry > datetime.now(timezone.utc)
                else "expired"
            )
        else:
            user.subscription_status = raw_status.lower() if raw_status else "inactive"
        if expires_at is not None:
            user.subscription_expires_at = expires_at
    if not planless_profile:
        user.traffic_limit_bytes = remnawave.normalize_panel_traffic_limit(rw_user.get("trafficLimitBytes"))
    used = rw_user.get("userTraffic", {}).get("usedTrafficBytes", 0)
    if used is not None:
        user.traffic_used_bytes = used
