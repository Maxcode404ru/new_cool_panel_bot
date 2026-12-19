import logging
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Plan, SubscriptionExpiryNotification, User
from app.services import user_notify
from app.services.plan_labels import localized_plan_name, resolve_language

logger = logging.getLogger(__name__)

REMINDER_THRESHOLDS_DAYS = (5, 3, 1)
_REMINDER_WINDOW = timedelta(days=max(REMINDER_THRESHOLDS_DAYS))


def reminder_threshold_days(expires_at: datetime, now: datetime) -> int | None:
    if expires_at <= now:
        return None
    remaining = expires_at - now
    for threshold in sorted(REMINDER_THRESHOLDS_DAYS):
        if remaining <= timedelta(days=threshold):
            return threshold
    return None


def _expiry_key(user_id: int, threshold_days: int, expires_on: date) -> tuple[int, int, date]:
    return user_id, threshold_days, expires_on


async def send_due_subscription_expiry_notifications(
    db: AsyncSession,
    now: datetime | None = None,
) -> int:
    now = now or datetime.now(timezone.utc)
    users = list(
        (
            await db.scalars(
                select(User)
                .where(
                    User.subscription_status == "active",
                    User.subscription_expires_at.isnot(None),
                    User.subscription_expires_at > now,
                    User.subscription_expires_at <= now + _REMINDER_WINDOW,
                    User.current_plan_name.isnot(None),
                    User.telegram_id.isnot(None),
                    User.is_banned.is_(False),
                )
                .order_by(User.id)
            )
        ).all()
    )
    if not users:
        await db.commit()
        return 0

    plan_names = {user.current_plan_name for user in users if user.current_plan_name}
    plans_by_name: dict[str, Plan] = {}
    if plan_names:
        plans = (
            await db.scalars(
                select(Plan).where(Plan.name.in_(plan_names)).order_by(Plan.id)
            )
        ).all()
        for plan in plans:
            plans_by_name.setdefault(plan.name, plan)

    user_ids = [user.id for user in users]
    delivered_keys = set(
        (
            await db.execute(
                select(
                    SubscriptionExpiryNotification.user_id,
                    SubscriptionExpiryNotification.threshold_days,
                    SubscriptionExpiryNotification.expires_on,
                ).where(SubscriptionExpiryNotification.user_id.in_(user_ids))
            )
        ).all()
    )
    await db.commit()

    sent = 0
    for user in users:
        expires_at = user.subscription_expires_at
        threshold_days = reminder_threshold_days(expires_at, now)
        if threshold_days is None:
            continue
        key = _expiry_key(user.id, threshold_days, expires_at.date())
        if key in delivered_keys:
            continue

        plan = plans_by_name.get(user.current_plan_name or "")
        plan_name = (
            localized_plan_name(plan, resolve_language(None, user))
            if plan is not None
            else user.current_plan_name
        )
        delivered = await user_notify.notify_subscription_expiring(
            user, plan_name, expires_at, threshold_days,
        )
        if not delivered:
            logger.warning(
                "Subscription expiry reminder delivery failed: user=%s threshold_days=%s",
                user.id, threshold_days,
            )
            continue

        result = await db.execute(
            pg_insert(SubscriptionExpiryNotification)
            .values(
                user_id=user.id,
                threshold_days=threshold_days,
                expires_on=expires_at.date(),
            )
            .on_conflict_do_nothing(constraint="uq_subscription_expiry_notification")
        )
        await db.commit()
        if not result.rowcount:
            logger.info(
                "Subscription expiry reminder was already recorded: user=%s threshold_days=%s",
                user.id, threshold_days,
            )
            continue
        delivered_keys.add(key)
        sent += 1

    return sent
