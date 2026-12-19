from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.api.v1 import admin_stats
from app.config import settings
from app.models import PAYMENT_SYSTEM_PROVIDERS, Payment


def _freeze_time(monkeypatch, value):
    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return value.astimezone(tz)

    monkeypatch.setattr(admin_stats, "datetime", FrozenDatetime)


def _parse(value):
    return datetime.fromisoformat(value)


@pytest.mark.parametrize(
    "now,day,week,month,next_day,next_week,next_month",
    [
        (
            "2026-10-15T21:30:00+00:00",
            "2026-10-16", "2026-10-12", "2026-10-01",
            "2026-10-17", "2026-10-19", "2026-11-01",
        ),
        (
            "2026-10-18T20:59:59+00:00",
            "2026-10-18", "2026-10-12", "2026-10-01",
            "2026-10-19", "2026-10-19", "2026-11-01",
        ),
        (
            "2026-10-18T21:00:00+00:00",
            "2026-10-19", "2026-10-19", "2026-10-01",
            "2026-10-20", "2026-10-26", "2026-11-01",
        ),
        (
            "2026-12-31T21:00:00+00:00",
            "2027-01-01", "2026-12-28", "2027-01-01",
            "2027-01-02", "2027-01-04", "2027-02-01",
        ),
        (
            "2028-02-29T20:59:59+00:00",
            "2028-02-29", "2028-02-28", "2028-02-01",
            "2028-03-01", "2028-03-06", "2028-03-01",
        ),
        (
            "2026-04-30T20:59:59+00:00",
            "2026-04-30", "2026-04-27", "2026-04-01",
            "2026-05-01", "2026-05-04", "2026-05-01",
        ),
    ],
)
async def test_earnings_use_moscow_calendar_bounds(
    db, monkeypatch, now, day, week, month, next_day, next_week, next_month
):
    _freeze_time(monkeypatch, _parse(now))
    bounds = {
        name: (_parse(start + "T00:00:00+03:00"), _parse(end + "T00:00:00+03:00"))
        for name, start, end in (
            ("today", day, next_day),
            ("week", week, next_week),
            ("month", month, next_month),
        )
    }
    instants = sorted({
        boundary + offset
        for pair in bounds.values()
        for boundary in pair
        for offset in (timedelta(microseconds=-1), timedelta(), timedelta(microseconds=1))
    })
    amounts = []
    for index, instant in enumerate(instants, start=1):
        amount = Decimal(index) + Decimal("0.07")
        amounts.append((instant, amount))
        db.add(Payment(
            provider="platega", payment_type="balance_topup", status="completed",
            amount=amount, completed_at=instant.astimezone(timezone.utc),
            created_at=_parse("2020-01-01T00:00:00+00:00"),
        ))
    await db.commit()

    result = await admin_stats.get_admin_earnings_stats(db=db)

    for name, (start, end) in bounds.items():
        assert getattr(result, name) == sum(amount for instant, amount in amounts if start <= instant < end)
    assert result.all_time == sum(amount for _, amount in amounts)

    weekly = await admin_stats.get_admin_weekly_revenue(db=db)
    assert weekly.week_start == week
    assert sum(Decimal(getattr(weekly, field)) for field in admin_stats._WEEKDAY_FIELDS) == result.week


async def test_earnings_count_external_money_once_and_preserve_all_time(db, monkeypatch):
    now = _parse("2026-10-15T12:00:00+00:00")
    _freeze_time(monkeypatch, now)
    for provider in PAYMENT_SYSTEM_PROVIDERS:
        for payment_type in ("balance_topup", "subscription"):
            db.add(Payment(
                provider=provider, payment_type=payment_type, status="completed",
                amount=Decimal("10.25"), completed_at=now,
            ))
    for provider in ("balance", "autopay", "promo", "admin", "referral", "unknown"):
        db.add(Payment(
            provider=provider, payment_type="balance_topup", status="completed",
            amount=Decimal("1000.00"), completed_at=now,
        ))
    for status in ("pending", "failed", "cancelled"):
        db.add(Payment(
            provider="platega", payment_type="balance_topup", status=status,
            amount=Decimal("1000.00"), completed_at=now,
        ))
    db.add(Payment(
        provider="heleket", payment_type="balance_topup", status="completed",
        amount=Decimal("5.50"), completed_at=_parse("2025-01-01T00:00:00+00:00"),
    ))
    await db.commit()

    result = await admin_stats.get_admin_earnings_stats(db=db)
    expected_recent = Decimal("10.25") * 2 * len(PAYMENT_SYSTEM_PROVIDERS)
    assert result.today == result.week == result.month == expected_recent
    assert result.all_time == expected_recent + Decimal("5.50")


async def test_earnings_empty_and_admin_auth(client, make_user, cabinet_auth, monkeypatch):
    admin = await make_user(telegram_id=801020)
    ordinary = await make_user()
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))

    assert (await client.get("/api/admin/stats/earnings")).status_code == 401
    assert (await client.get(
        "/api/admin/stats/earnings", headers=cabinet_auth(ordinary)
    )).status_code == 403
    response = await client.get("/api/admin/stats/earnings", headers=cabinet_auth(admin))
    assert response.status_code == 200
    assert response.json() == {"today": "0.00", "week": "0.00", "month": "0.00", "all_time": "0.00"}
