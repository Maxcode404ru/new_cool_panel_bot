import calendar
from datetime import datetime, timezone

from app.models import Plan, User

BILLING_CYCLE_MONTHLY = "billing_cycle_monthly"
GLOBAL_MONTHLY = "global_monthly"


def _month_start(year: int, month: int) -> datetime:
    return datetime(year, month, 1, tzinfo=timezone.utc)


def _shift_month(year: int, month: int, delta: int) -> tuple[int, int]:
    index = year * 12 + (month - 1) + delta
    return index // 12, index % 12 + 1


def _anchor_in_month(anchor: datetime, year: int, month: int) -> datetime:
    day = min(anchor.day, calendar.monthrange(year, month)[1])
    return anchor.replace(year=year, month=month, day=day)


def scheduled_reset_at_or_before(anchor: datetime, now: datetime) -> datetime | None:
    if anchor > now:
        return None
    year, month = now.year, now.month
    candidate = _anchor_in_month(anchor, year, month)
    while candidate > now:
        year, month = _shift_month(year, month, -1)
        candidate = _anchor_in_month(anchor, year, month)
    return candidate if candidate > anchor else None


def next_reset_at(anchor: datetime, now: datetime) -> datetime | None:
    if anchor > now:
        year, month = _shift_month(anchor.year, anchor.month, 1)
        return _anchor_in_month(anchor, year, month)
    year, month = now.year, now.month
    candidate = _anchor_in_month(anchor, year, month)
    while candidate <= now:
        year, month = _shift_month(year, month, 1)
        candidate = _anchor_in_month(anchor, year, month)
    return candidate


def _next_global_month(now: datetime) -> datetime:
    year, month = _shift_month(now.year, now.month, 1) if now.day > 1 or now.time() > datetime.min.time() else (now.year, now.month)
    candidate = _month_start(year, month)
    if candidate <= now:
        year, month = _shift_month(year, month, 1)
        candidate = _month_start(year, month)
    return candidate


def next_traffic_reset_at(user: User, plan: Plan | None, now: datetime | None = None) -> datetime | None:
    now = now or datetime.now(timezone.utc)
    if plan is None or plan.traffic_reset_mode not in (BILLING_CYCLE_MONTHLY, GLOBAL_MONTHLY):
        return None
    if plan.traffic_reset_mode == GLOBAL_MONTHLY:
        return _next_global_month(now)
    if user.traffic_reset_anchor_at is None:
        return None
    return next_reset_at(user.traffic_reset_anchor_at, now)


def due_billing_reset_at(user: User, now: datetime | None = None) -> datetime | None:
    now = now or datetime.now(timezone.utc)
    if user.traffic_reset_anchor_at is None:
        return None
    due = scheduled_reset_at_or_before(user.traffic_reset_anchor_at, now)
    if due is None:
        return None
    if user.traffic_reset_last_at is not None and user.traffic_reset_last_at >= due:
        return None
    return due


def ensure_traffic_reset_anchor(
    user: User, plan: Plan | None, now: datetime | None = None, *, restart: bool = False
) -> None:
    if plan is None or plan.traffic_reset_mode not in (BILLING_CYCLE_MONTHLY, GLOBAL_MONTHLY):
        return
    if restart or user.traffic_reset_anchor_at is None:
        user.traffic_reset_anchor_at = now or datetime.now(timezone.utc)
        user.traffic_reset_last_at = None


def clear_traffic_reset_anchor(user: User) -> None:
    user.traffic_reset_anchor_at = None
    user.traffic_reset_last_at = None
