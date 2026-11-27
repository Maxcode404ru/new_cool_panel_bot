import math
from datetime import datetime, timezone
from decimal import ROUND_CEILING, Decimal

from app.models import User


def device_addon_day_price(price_per_device_per_30_days: Decimal) -> Decimal:
    return (price_per_device_per_30_days / Decimal(30)).quantize(Decimal("0.01"), rounding=ROUND_CEILING)


def calculate_addon_price(price_per_device_per_30_days: Decimal, remaining_days: int) -> Decimal:
    if remaining_days <= 0:
        return Decimal("0")
    return device_addon_day_price(price_per_device_per_30_days) * remaining_days


def active_addon_count(user: User, now: datetime | None = None) -> int:
    expires_at = user.device_addon_expires_at
    if expires_at is None or expires_at <= (now or datetime.now(timezone.utc)):
        return 0
    return user.device_addon_count


def remaining_days(now, expires_at) -> int:
    delta = expires_at - now
    return max(math.ceil(delta.total_seconds() / 86400), 0)
