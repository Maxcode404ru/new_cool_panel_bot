import logging
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, AdminAuth
from app.api.v1.admin_user_common import (
    AdminUserCard,
    _build_admin_user_card,
    _load_admin_user_for_update,
    _remnawave_errors,
)
from app.models import Plan, PlanPeriod, User
from app.services import remnawave, remnawave_profiles, traffic_reset, user_service
from app.services.user_service import provision_remnawave

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["admin", "admin-users"])


class AdminSubscriptionLink(BaseModel):
    subscription_url: str


@router.post(
    "/users/{user_id}/subscription/regenerate-link",
    response_model=AdminSubscriptionLink,
    dependencies=[AdminAuth],
)
async def regenerate_admin_user_subscription_link(user_id: int, db: AsyncSession = DB):
    user = await _load_admin_user_for_update(db, user_id)
    if not user.remnawave_numeric_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="User has no Remnawave profile yet")
    numeric_id = user.remnawave_numeric_id
    await db.commit()
    with _remnawave_errors():
        rw_user = await remnawave.revoke_subscription(numeric_id)
    from app.services import remnawave_profile_cleanup
    from app.services.subscription_segments import lock_accounting

    await lock_accounting(db)
    fresh = await db.scalar(
        select(User).where(User.id == user_id).with_for_update()
        .execution_options(populate_existing=True)
    )
    if (
        fresh is None
        or fresh.merged_into_user_id is not None
        or fresh.remnawave_numeric_id != numeric_id
        or not isinstance(rw_user, dict)
        or remnawave_profile_cleanup.valid_profile_id(rw_user.get("id")) != numeric_id
        or await remnawave_profile_cleanup.profile_binding_blocked(
            db, numeric_id, user_id=fresh.id, current_numeric_id=fresh.remnawave_numeric_id
        )
    ):
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="account_changed_retry")
    remnawave_profiles.apply_profile_identity(fresh, rw_user)
    if rw_user.get("subscriptionUrl") is not None:
        fresh.subscription_url = rw_user.get("subscriptionUrl")
    await db.commit()
    await db.refresh(fresh)
    return AdminSubscriptionLink(subscription_url=fresh.subscription_url)


class AdminChangePlanRequest(BaseModel):
    plan_id: int


@router.post(
    "/users/{user_id}/subscription/change-plan", response_model=AdminUserCard, dependencies=[AdminAuth]
)
async def change_admin_user_plan(user_id: int, body: AdminChangePlanRequest, db: AsyncSession = DB):
    user = await _load_admin_user_for_update(db, user_id)
    plan = await db.get(Plan, body.plan_id)
    if not plan:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan not found")
    with _remnawave_errors(plan_unavailable=True):
        user = await user_service.change_user_plan(db, user, plan)
    return await _build_admin_user_card(db, user)


class AdminDaysRequest(BaseModel):
    days: int = Field(..., gt=0, le=3650)


@router.post(
    "/users/{user_id}/subscription/add-days", response_model=AdminUserCard, dependencies=[AdminAuth]
)
async def add_admin_user_days(user_id: int, body: AdminDaysRequest, db: AsyncSession = DB):
    user = await _load_admin_user_for_update(db, user_id)
    with _remnawave_errors(plan_unavailable=True):
        user = await user_service.add_subscription_days(db, user, body.days)
    return await _build_admin_user_card(db, user)


@router.post(
    "/users/{user_id}/subscription/deduct-days", response_model=AdminUserCard, dependencies=[AdminAuth]
)
async def deduct_admin_user_days(user_id: int, body: AdminDaysRequest, db: AsyncSession = DB):
    user = await _load_admin_user_for_update(db, user_id)
    with _remnawave_errors(plan_unavailable=True):
        user = await user_service.deduct_subscription_days(db, user, body.days)
    return await _build_admin_user_card(db, user)


@router.post(
    "/users/{user_id}/subscription/disable", response_model=AdminUserCard, dependencies=[AdminAuth]
)
async def disable_admin_user_subscription(user_id: int, db: AsyncSession = DB):
    user = await _load_admin_user_for_update(db, user_id)
    with _remnawave_errors(plan_unavailable=True):
        user = await user_service.remove_user_plan(db, user)
    return await _build_admin_user_card(db, user)


@router.post(
    "/users/{user_id}/subscription/activate-account", response_model=AdminUserCard, dependencies=[AdminAuth]
)
async def activate_admin_user_account(user_id: int, db: AsyncSession = DB):
    user = await _load_admin_user_for_update(db, user_id)
    if user.remnawave_numeric_id:
        return await _build_admin_user_card(db, user)

    expire_at = user.subscription_expires_at or datetime.now(timezone.utc)
    with _remnawave_errors():
        user = await provision_remnawave(
            db, user, expire_at=expire_at, traffic_limit_bytes=None, plan=None,
            preserve_local_status=True, require_panel_success=True,
        )
    return await _build_admin_user_card(db, user)


class AdminSubscriptionCreateRequest(BaseModel):
    plan_id: int
    period_id: int


async def _load_plan_period_for_admin(db: AsyncSession, plan_id: int, period_id: int) -> tuple[Plan, PlanPeriod]:
    plan = await db.get(Plan, plan_id)
    if not plan:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan not found")
    if plan.plan_type != "periodic":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only periodic plans have periods")
    period_result = await db.execute(
        select(PlanPeriod).where(PlanPeriod.id == period_id, PlanPeriod.plan_id == plan_id)
    )
    period = period_result.scalar_one_or_none()
    if not period:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan period not found")
    return plan, period


@router.post(
    "/users/{user_id}/subscription/create", response_model=AdminUserCard, dependencies=[AdminAuth]
)
async def create_admin_user_subscription(user_id: int, body: AdminSubscriptionCreateRequest, db: AsyncSession = DB):
    user = await _load_admin_user_for_update(db, user_id)
    plan, period = await _load_plan_period_for_admin(db, body.plan_id, body.period_id)

    from app.services.subscription_segments import grant_personal_time, lock_accounting
    from app.services.subscription_state import build_restore_baseline
    await lock_accounting(db)
    baseline = await build_restore_baseline(db, user)
    now = datetime.now(timezone.utc)
    old_expiry = user.subscription_expires_at if (
        user.subscription_status == "active" and user.subscription_expires_at is not None
        and user.subscription_expires_at > now
    ) else None
    old_active = old_expiry is not None
    new_expires = (old_expiry or now) + timedelta(days=period.duration_days)
    await grant_personal_time(db, user, period.duration_days * 86400, now)
    if user.subscription_frozen_at is None:
        user.subscription_expires_at = new_expires
    user.current_plan_period_id = period.id
    if user.current_plan_name != plan.name or not old_active:
        traffic_reset.ensure_traffic_reset_anchor(user, plan, now, restart=True)

    with _remnawave_errors():
        user = await provision_remnawave(
            db, user, expire_at=new_expires, traffic_limit_bytes=plan.traffic_limit_bytes,
            plan=plan, clear_non_permanent_overrides=True, baseline=baseline,
            require_panel_success=True,
        )

    logger.info(
        "Admin manually granted subscription: user=%s plan=%s period_days=%s (no Payment created)",
        user.telegram_id, plan.name, period.duration_days,
    )
    return await _build_admin_user_card(db, user)


# ─── Personal traffic/device limit overrides ────────────────────────────────

class AdminTrafficLimitOverrideRequest(BaseModel):
    mode: Literal["add", "deduct", "set"]
    value_bytes: int = Field(..., ge=0, le=1_125_899_906_842_624)
    permanent: bool = False


class AdminDeviceLimitOverrideRequest(BaseModel):
    mode: Literal["add", "deduct", "set"]
    value: int = Field(..., ge=0, le=10_000)
    permanent: bool = False


@router.patch(
    "/users/{user_id}/subscription/traffic-limit", response_model=AdminUserCard, dependencies=[AdminAuth]
)
async def set_admin_user_traffic_limit(user_id: int, body: AdminTrafficLimitOverrideRequest, db: AsyncSession = DB):
    user = await _load_admin_user_for_update(db, user_id)
    plan = await user_service.get_current_plan(db, user)
    if not plan:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="User has no active plan to override")

    base_value = (
        user.traffic_limit_override_bytes
        if user.traffic_limit_override_bytes is not None
        else (plan.traffic_limit_bytes or 0)
    )
    if body.mode == "set":
        new_value = body.value_bytes
    elif body.mode == "add":
        new_value = base_value + body.value_bytes
    else:
        new_value = max(0, base_value - body.value_bytes)

    from app.services.subscription_state import build_restore_baseline
    baseline = await build_restore_baseline(db, user)
    user.traffic_limit_override_bytes = new_value
    user.traffic_limit_override_permanent = body.permanent
    user.traffic_limit_override_source = "admin"
    with _remnawave_errors():
        user = await provision_remnawave(
            db, user, expire_at=user.subscription_expires_at or datetime.now(timezone.utc),
            traffic_limit_bytes=plan.traffic_limit_bytes, plan=plan, baseline=baseline,
            require_panel_success=True,
        )
    return await _build_admin_user_card(db, user)


@router.patch(
    "/users/{user_id}/subscription/device-limit", response_model=AdminUserCard, dependencies=[AdminAuth]
)
async def set_admin_user_device_limit(user_id: int, body: AdminDeviceLimitOverrideRequest, db: AsyncSession = DB):
    user = await _load_admin_user_for_update(db, user_id)
    plan = await user_service.get_current_plan(db, user)
    if not plan:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="User has no active plan to override")

    base_value = user.device_limit_override if user.device_limit_override is not None else plan.device_limit_default
    if body.mode == "set":
        new_value = body.value
    elif body.mode == "add":
        new_value = base_value + body.value
    else:
        new_value = max(0, base_value - body.value)

    from app.services.subscription_state import build_restore_baseline
    baseline = await build_restore_baseline(db, user)
    user.device_limit_override = new_value
    user.device_limit_override_permanent = False
    user.device_limit_override_source = "admin"
    with _remnawave_errors():
        user = await provision_remnawave(
            db, user, expire_at=user.subscription_expires_at or datetime.now(timezone.utc),
            traffic_limit_bytes=plan.traffic_limit_bytes, plan=plan, baseline=baseline,
            require_panel_success=True,
        )
    return await _build_admin_user_card(db, user)
