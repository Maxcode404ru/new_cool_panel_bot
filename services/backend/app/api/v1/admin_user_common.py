import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal

from fastapi import HTTPException, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Payment, Plan, User
from app.services import remnawave, traffic_reset, user_service

logger = logging.getLogger(__name__)


# ─── User card ───────────────────────────────────────────────────────────────

class AdminUserCard(BaseModel):
    id: int
    telegram_id: int | None
    openid_display_name: str | None
    openid_email: str | None
    username: str | None
    first_name: str | None
    last_name: str | None
    created_at: datetime
    last_activity_at: datetime | None
    is_banned: bool
    ban_reason: str | None
    ban_until: datetime | None
    bot_blocked: bool
    trial_used: bool
    balance: Decimal
    total_spent: Decimal
    subscription_status: str
    current_plan_name: str | None
    subscription_expires_at: datetime | None
    subscription_frozen_at: datetime | None = None
    subscription_frozen_seconds: int | None = None
    traffic_limit_bytes: int | None
    traffic_used_bytes: int
    traffic_reset_mode: str | None = None
    traffic_reset_at: datetime | None = None
    device_limit: int | None
    devices_connected: int
    subscription_url: str | None
    privilege_id: int
    campaign_id: int | None


async def _load_admin_user_or_404(db: AsyncSession, user_id: int) -> User:
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user


async def _load_admin_user_for_update(db: AsyncSession, user_id: int) -> User:
    from app.services.subscription_segments import lock_accounting
    await lock_accounting(db)
    result = await db.execute(
        select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True)
    )
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user


def _effective_device_limit(plan: Plan | None, user: User) -> int | None:
    if plan is None:
        return user.device_limit_override
    return user_service.compute_remnawave_fields(plan, user)["hwid_device_limit"]


async def _build_admin_user_card(db: AsyncSession, user: User) -> AdminUserCard:
    plan = await user_service.get_current_plan(db, user)
    openid_display_name, openid_email = (
        await user_service.get_preferred_openid_identities(db, [user.id])
    ).get(user.id, (None, None))

    total_spent = await db.scalar(
        select(func.coalesce(func.sum(Payment.amount), 0)).where(
            Payment.user_id == user.id,
            Payment.payment_type.in_(("subscription", "gift")),
            Payment.status == "completed",
        )
    )

    devices_connected = 0
    if user.remnawave_numeric_id:
        await db.commit()
        try:
            devices = await remnawave.get_user_hwid_devices(user.remnawave_numeric_id)
            devices_connected = len(devices)
        except remnawave.RemnawaveError as exc:
            logger.warning("Failed to fetch device count for user %s: %s", user.telegram_id, exc)

    return AdminUserCard(
        id=user.id,
        telegram_id=user.telegram_id,
        openid_display_name=openid_display_name,
        openid_email=openid_email,
        username=user.username,
        first_name=user.first_name,
        last_name=user.last_name,
        created_at=user.created_at,
        last_activity_at=user.last_activity_at,
        is_banned=user.is_banned,
        ban_reason=user.ban_reason,
        ban_until=user.ban_until,
        bot_blocked=user.telegram_id is not None and user.bot_blocked_at is not None,
        trial_used=user.trial_used,
        balance=user.balance,
        total_spent=Decimal(total_spent).quantize(Decimal("0.01")),
        subscription_status=user.subscription_status,
        current_plan_name=user.current_plan_name,
        subscription_expires_at=user.subscription_expires_at,
        subscription_frozen_at=user.subscription_frozen_at,
        subscription_frozen_seconds=user.subscription_frozen_seconds,
        traffic_limit_bytes=user.traffic_limit_bytes,
        traffic_used_bytes=user.traffic_used_bytes,
        traffic_reset_mode=plan.traffic_reset_mode if plan is not None else None,
        traffic_reset_at=traffic_reset.next_traffic_reset_at(user, plan),
        device_limit=_effective_device_limit(plan, user),
        devices_connected=devices_connected,
        subscription_url=user.subscription_url,
        privilege_id=user.privilege_id,
        campaign_id=user.campaign_id,
    )


# ─── Remnawave errors ────────────────────────────────────────────────────────

@contextmanager
def _remnawave_errors(*, plan_unavailable: bool = False) -> Iterator[None]:
    try:
        yield
    except remnawave.RemnawaveError as exc:
        if plan_unavailable and isinstance(exc, remnawave.RemnawaveSquadNotFound):
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="plan_unavailable") from exc
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Remnawave unavailable") from exc
