import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, delete, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Plan, RemnawaveUserIp, SubscriptionAbuseAlert, User
from app.services import notify, remnawave, telegram_auth, user_service

logger = logging.getLogger(__name__)

PAGE_SIZE = 500
OPEN = "open"
RESOLVED = "resolved"


async def _ip_counts(db: AsyncSession, since: datetime) -> dict[int, int]:
    rows = await db.execute(
        select(
            RemnawaveUserIp.remnawave_user_id,
            func.count(func.distinct(RemnawaveUserIp.ip)),
        )
        .where(RemnawaveUserIp.last_seen >= since)
        .group_by(RemnawaveUserIp.remnawave_user_id)
    )
    return {remnawave_user_id: count for remnawave_user_id, count in rows.all()}


async def _open_alerts(db: AsyncSession) -> dict[int, SubscriptionAbuseAlert]:
    rows = (await db.scalars(
        select(SubscriptionAbuseAlert).where(SubscriptionAbuseAlert.status == OPEN)
    )).all()
    return {alert.user_id: alert for alert in rows}


async def check_subscription_abuse(
    db: AsyncSession, now: datetime | None = None, *, notify_users: bool = True
) -> tuple[int, int, int]:
    now = now or datetime.now(timezone.utc)
    since = now - timedelta(minutes=settings.abuse_ip_window_minutes)
    counts = await _ip_counts(db, since)
    open_alerts = await _open_alerts(db)
    plan_cache: dict[str, Plan | None] = {}
    created: list[tuple[SubscriptionAbuseAlert, User, Plan | None]] = []
    pending_notifications: list[tuple[SubscriptionAbuseAlert, User, Plan | None]] = []
    resolved = 0
    visited_user_ids: set[int] = set()
    last_id = 0

    while True:
        users = (await db.scalars(
            select(User)
            .where(
                User.id > last_id,
                User.subscription_status == "active",
                User.current_plan_name.isnot(None),
                User.subscription_expires_at > now,
                User.remnawave_numeric_id.isnot(None),
                User.is_banned.is_(False),
                User.merged_into_user_id.is_(None),
            )
            .order_by(User.id)
            .limit(PAGE_SIZE)
        )).all()
        if not users:
            break
        last_id = users[-1].id
        await db.commit()

        for user in users:
            visited_user_ids.add(user.id)
            plan_name = user.current_plan_name
            if plan_name not in plan_cache:
                plan_cache[plan_name] = await db.scalar(
                    select(Plan).where(Plan.name == plan_name).order_by(Plan.id).limit(1)
                )
                await db.commit()
            plan = plan_cache[plan_name]
            device_limit = (
                user_service.compute_remnawave_fields(plan, user)["hwid_device_limit"]
                if plan is not None
                else (user.device_limit_override or 0)
            )
            ip_count = counts.get(user.remnawave_numeric_id, 0)
            alert = open_alerts.get(user.id)

            if ip_count > device_limit:
                if alert is None:
                    alert = SubscriptionAbuseAlert(
                        user_id=user.id,
                        detected_at=now,
                        ip_count=ip_count,
                        device_limit=device_limit,
                        status=OPEN,
                    )
                    db.add(alert)
                    await db.flush()
                    open_alerts[user.id] = alert
                    created.append((alert, user, plan))
                    pending_notifications.append((alert, user, plan))
                else:
                    alert.ip_count = ip_count
                    alert.device_limit = device_limit
                    if alert.notified_at is None:
                        pending_notifications.append((alert, user, plan))
                await db.commit()
            elif alert is not None:
                alert.status = RESOLVED
                alert.resolved_at = now
                open_alerts.pop(user.id, None)
                await db.commit()
                resolved += 1

    for user_id, alert in list(open_alerts.items()):
        if user_id in visited_user_ids:
            continue
        alert.status = RESOLVED
        alert.resolved_at = now
        open_alerts.pop(user_id, None)
        resolved += 1
    if resolved:
        await db.commit()

    notified = 0
    if notify_users:
        for alert, user, _plan in pending_notifications:
            if alert.notified_at is not None:
                continue
            try:
                delivered = await notify.notify_subscription_abuse(
                    alert_id=alert.id,
                    name=f"{user.first_name or ''} {user.last_name or ''}".strip() or "Пользователь",
                    username=user.username,
                    telegram_id=user.telegram_id,
                    plan_name=user.current_plan_name,
                    ip_count=alert.ip_count,
                    device_limit=alert.device_limit,
                )
            except Exception as exc:
                logger.warning("Subscription-abuse notification failed for user %s: %s", user.id, exc)
                continue
            if delivered:
                alert.notified_at = now
                await db.commit()
                notified += 1

    return len(created), resolved, notified


async def apply_alert_action(
    db: AsyncSession,
    alert_id: int,
    action: str,
    *,
    duration_days: int | None = None,
    actor_telegram_id: int | None = None,
    actor_is_owner: bool | None = None,
) -> SubscriptionAbuseAlert:
    alert = await db.scalar(
        select(SubscriptionAbuseAlert)
        .where(SubscriptionAbuseAlert.id == alert_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if alert is None:
        raise LookupError("abuse_alert_not_found")
    if alert.status != OPEN:
        raise ValueError("abuse_alert_not_open")
    user = await db.scalar(
        select(User)
        .where(User.id == alert.user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if user is None:
        alert.status = RESOLVED
        alert.action = "user_missing"
        alert.resolved_at = datetime.now(timezone.utc)
        await db.commit()
        await db.refresh(alert)
        return alert

    now = datetime.now(timezone.utc)
    if action == "dismiss":
        alert.status = "dismissed"
        alert.action = "dismiss"
        alert.action_by_telegram_id = actor_telegram_id
        alert.resolved_at = now
        await db.commit()
        await db.refresh(alert)
        logger.info(
            "Subscription abuse alert %s dismissed: user=%s actor=%s",
            alert.id, alert.user_id, actor_telegram_id,
        )
        return alert
    if action == "ban":
        until = None
        action_label = "ban"
        result_status = "blocked"
    elif action == "ban_period":
        if duration_days is None or duration_days < 1 or duration_days > 3650:
            raise ValueError("invalid_ban_duration")
        until = now + timedelta(days=duration_days)
        action_label = f"ban_{duration_days}d"
        result_status = "blocked_until"
    elif action == "reissue":
        if not user.remnawave_numeric_id:
            raise ValueError("remnawave_profile_missing")
        action_label = "reissue"
        result_status = "reissued"
    else:
        raise ValueError("unsupported_abuse_action")

    user_id = user.id
    remnawave_id = user.remnawave_numeric_id
    alert_id = alert.id
    await db.commit()

    if action in ("ban", "ban_period"):
        fresh = await db.get(User, user_id, populate_existing=True)
        if fresh is None:
            raise LookupError("target_user_not_found")
        if actor_is_owner is None:
            actor_is_owner = bool(
                actor_telegram_id is not None
                and telegram_auth.is_admin_telegram_id(actor_telegram_id)
            )
        await user_service.ban_user(
            db,
            fresh,
            reason="subscription_abuse",
            until=until,
            banned_by_user_id=None,
            actor_is_owner=actor_is_owner,
        )
    else:
        from app.services import remnawave_profile_cleanup, remnawave_profiles
        from app.services.subscription_segments import lock_accounting

        rw_user = await remnawave.revoke_subscription(remnawave_id)
        await lock_accounting(db)
        fresh = await db.scalar(
            select(User).where(User.id == user_id).with_for_update()
            .execution_options(populate_existing=True)
        )
        if (
            fresh is not None
            and fresh.merged_into_user_id is None
            and fresh.remnawave_numeric_id == remnawave_id
            and isinstance(rw_user, dict)
            and remnawave_profile_cleanup.valid_profile_id(rw_user.get("id")) == remnawave_id
            and not await remnawave_profile_cleanup.profile_binding_blocked(
                db, remnawave_id, user_id=fresh.id, current_numeric_id=fresh.remnawave_numeric_id
            )
        ):
            previous_url = fresh.subscription_url
            remnawave_profiles.apply_profile_identity(fresh, rw_user)
            if not fresh.subscription_url:
                fresh.subscription_url = previous_url
        await db.execute(
            delete(RemnawaveUserIp).where(RemnawaveUserIp.remnawave_user_id == remnawave_id)
        )
        await db.commit()

    await db.execute(
        update(SubscriptionAbuseAlert)
        .where(
            SubscriptionAbuseAlert.id == alert_id,
            SubscriptionAbuseAlert.status == OPEN,
        )
        .values(
            status=result_status,
            action=action_label,
            action_by_telegram_id=actor_telegram_id,
            resolved_at=now,
        )
    )
    await db.commit()
    result = await db.get(SubscriptionAbuseAlert, alert_id, populate_existing=True)
    if result is None:
        raise LookupError("abuse_alert_not_found")
    logger.info(
        "Subscription abuse alert %s resolved: user=%s action=%s actor=%s",
        result.id, result.user_id, result.action, actor_telegram_id,
    )
    return result


async def list_alerts(
    db: AsyncSession,
    *,
    status_filter: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[tuple[SubscriptionAbuseAlert, User]], int]:
    conditions = []
    if status_filter:
        conditions.append(SubscriptionAbuseAlert.status == status_filter)
    total = await db.scalar(
        select(func.count()).select_from(SubscriptionAbuseAlert).where(*conditions)
    ) or 0
    rows = (await db.execute(
        select(SubscriptionAbuseAlert, User)
        .join(User, User.id == SubscriptionAbuseAlert.user_id)
        .where(*conditions)
        .order_by(SubscriptionAbuseAlert.detected_at.desc(), SubscriptionAbuseAlert.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )).all()
    return [(alert, user) for alert, user in rows], int(total)
