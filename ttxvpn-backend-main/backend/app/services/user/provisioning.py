from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
import logging

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionFactory
from app.models import AutopayAttempt, Payment, Plan, User
from app.services import device_addon, notify, remnawave, traffic_reset
from app.services.user.accounts import get_preferred_email
from app.services.user.identity import (
    build_remnawave_username,
    compute_effective_traffic_limit_bytes,
    compute_remnawave_fields,
    fallback_identity_email,
)
from app.services.user.pricing import price_device_addon_increase

logger = logging.getLogger(__name__)


async def _auto_disable_plan_for_squad_failure(plan: Plan) -> None:
    async with AsyncSessionFactory() as side_db:
        await side_db.execute(
            update(Plan).where(Plan.id == plan.id, Plan.is_active.is_(True)).values(is_active=False)
        )
        await side_db.commit()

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
        short_uuid=short_uuid or user.remnawave_short_uuid,
        status="DISABLED" if user.is_banned else "ACTIVE",
    )


async def _create_remnawave_profile(push: RemnawavePush) -> RemnawavePushResult:
    try:
        rw_user = await remnawave.create_user(
            telegram_id=push.telegram_id,
            email=push.email,
            username=push.username,
            expire_at=push.expire_at,
            traffic_limit_bytes=push.traffic_limit_bytes,
            short_uuid=push.short_uuid,
            **push.fields,
        )
    except remnawave.RemnawaveSquadNotFound:
        if push.plan is not None:
            await _auto_disable_plan_for_squad_failure(push.plan)
        raise
    return RemnawavePushResult(rw_user=rw_user, created=True)


async def send_remnawave_push(user: User, push: RemnawavePush) -> RemnawavePushResult:
    if not user.remnawave_numeric_id:
        return await _create_remnawave_profile(push)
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
        return await _create_remnawave_profile(push)
    except remnawave.RemnawaveSquadNotFound:
        logger.warning(
            "Remnawave squad unavailable while renewing user %s (plan=%s) — "
            "applying local subscription state only, panel sync will retry",
            user.telegram_id, push.plan.name if push.plan else None,
        )
        if push.plan is not None:
            await _auto_disable_plan_for_squad_failure(push.plan)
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
) -> User:
    previous_status = user.subscription_status
    push = await prepare_remnawave_push(
        db, user, expire_at,
        traffic_limit_bytes=traffic_limit_bytes,
        plan=plan,
        clear_non_permanent_overrides=clear_non_permanent_overrides,
        short_uuid=short_uuid,
        clear_admin_device_override=clear_admin_device_override,
    )
    result = await send_remnawave_push(user, push)
    apply_remnawave_push(user, push, result)
    if result.rw_user is not None and preserve_local_status:
        user.subscription_status = previous_status
    await db.commit()
    await db.refresh(user)
    return user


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


async def sync_user_from_remnawave(db: AsyncSession, user: User) -> User:
    if not user.remnawave_numeric_id:
        return user
    try:
        rw_user = await remnawave.get_user_by_id(user.remnawave_numeric_id)
        if await users_with_unconfirmed_autopay_term(db, [user.id]):
            apply_remnawave_data_keeping_term(user, rw_user)
        else:
            _apply_remnawave_data(user, rw_user)
        await db.commit()
        await db.refresh(user)
    except Exception as exc:
        logger.error("Failed to sync user %s from Remnawave: %s", user.telegram_id, exc)
    return user


async def apply_device_addon(
    db: AsyncSession, user: User, plan: Plan, quantity: int,
) -> tuple[bool, str, Decimal]:
    price, error_code = price_device_addon_increase(plan, user, quantity)
    if error_code:
        return False, error_code, price

    now = datetime.now(timezone.utc)
    base_limit = user.device_limit_override if user.device_limit_override is not None else plan.device_limit_default
    active_addon = device_addon.active_addon_count(user, now)

    if user.balance < price:
        return False, "insufficient_balance", price

    devices_before = base_limit + active_addon
    user.balance = user.balance - price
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

    user = await provision_remnawave(db=db, user=user, expire_at=user.subscription_expires_at, plan=plan)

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
    if rw_user.get("id") is not None:
        user.remnawave_numeric_id = rw_user["id"]
    if rw_user.get("shortUuid") is not None:
        user.remnawave_short_uuid = rw_user["shortUuid"]
    user.subscription_url = rw_user.get("subscriptionUrl")
    if not user.subscription_state_locked:
        raw_status = rw_user.get("status", "INACTIVE")
        user.subscription_status = raw_status.lower() if raw_status else "inactive"
        expire_raw = rw_user.get("expireAt")
        if expire_raw:
            user.subscription_expires_at = remnawave.parse_datetime(expire_raw)
    user.traffic_limit_bytes = remnawave.normalize_panel_traffic_limit(rw_user.get("trafficLimitBytes"))
    used = rw_user.get("userTraffic", {}).get("usedTrafficBytes", 0)
    if used is not None:
        user.traffic_used_bytes = used
