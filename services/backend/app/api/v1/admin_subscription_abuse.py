from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, AdminAuth, resolve_session_user
from app.models import SubscriptionAbuseAlert, User
from app.services import remnawave, subscription_abuse, telegram_auth, user_service

router = APIRouter(prefix="/admin", tags=["admin", "subscription-abuse"])

ALERT_STATUSES = ("open", "blocked", "blocked_until", "reissued", "dismissed", "resolved")


class AdminAbuseAlertItem(BaseModel):
    id: int
    user_id: int
    telegram_id: int | None
    username: str | None
    display_name: str
    current_plan_name: str | None
    ip_count: int
    device_limit: int
    status: str
    detected_at: datetime
    notified_at: datetime | None
    action: str | None
    resolved_at: datetime | None


class AdminAbuseAlertList(BaseModel):
    items: list[AdminAbuseAlertItem]
    total: int
    page: int
    page_size: int


class AdminAbuseActionRequest(BaseModel):
    action: Literal["ban", "ban_period", "reissue", "dismiss"]
    duration_days: int | None = Field(default=None, ge=1, le=3650)


def _item(alert: SubscriptionAbuseAlert, user: User) -> AdminAbuseAlertItem:
    return AdminAbuseAlertItem(
        id=alert.id,
        user_id=user.id,
        telegram_id=user.telegram_id,
        username=user.username,
        display_name=f"{user.first_name or ''} {user.last_name or ''}".strip() or "Пользователь",
        current_plan_name=user.current_plan_name,
        ip_count=alert.ip_count,
        device_limit=alert.device_limit,
        status=alert.status,
        detected_at=alert.detected_at,
        notified_at=alert.notified_at,
        action=alert.action,
        resolved_at=alert.resolved_at,
    )


@router.get(
    "/subscription-abuse",
    response_model=AdminAbuseAlertList,
    dependencies=[AdminAuth],
)
async def list_subscription_abuse_alerts(
    status_filter: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = DB,
):
    if status_filter is not None and status_filter not in ALERT_STATUSES:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="invalid_abuse_status")
    rows, total = await subscription_abuse.list_alerts(
        db, status_filter=status_filter, page=page, page_size=page_size
    )
    return AdminAbuseAlertList(
        items=[_item(alert, user) for alert, user in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/subscription-abuse/{alert_id}/action",
    response_model=AdminAbuseAlertItem,
    dependencies=[AdminAuth],
)
async def act_on_subscription_abuse(
    alert_id: int,
    body: AdminAbuseActionRequest,
    session: dict = AdminAuth,
    db: AsyncSession = DB,
):
    if body.action == "ban_period" and body.duration_days is None:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="invalid_ban_duration")
    actor = await resolve_session_user(db, session)
    if actor is None or actor.telegram_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="admin_access_required")
    try:
        alert = await subscription_abuse.apply_alert_action(
            db,
            alert_id,
            body.action,
            duration_days=body.duration_days,
            actor_telegram_id=actor.telegram_id,
            actor_is_owner=(
                actor.telegram_id is not None
                and telegram_auth.is_admin_telegram_id(actor.telegram_id)
            ),
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except user_service.CannotBanOwner as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="cannot_ban_owner") from exc
    except user_service.CannotModifyEmployee as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="admin_permission_required") from exc
    except ValueError as exc:
        code = str(exc)
        http_status = status.HTTP_409_CONFLICT if code == "abuse_alert_not_open" else status.HTTP_422_UNPROCESSABLE_CONTENT
        raise HTTPException(status_code=http_status, detail=code) from exc
    except remnawave.RemnawaveNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="remnawave_profile_missing") from exc
    except remnawave.RemnawaveError as exc:
        raise HTTPException(
            status_code=remnawave.unavailable_http_status(exc), detail="remnawave_unavailable"
        ) from exc
    user = await db.get(User, alert.user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="target_user_not_found")
    return _item(alert, user)
