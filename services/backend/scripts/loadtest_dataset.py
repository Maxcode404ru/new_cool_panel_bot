from __future__ import annotations

import argparse
import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import and_, delete, func, select, text

SYNTHETIC_TELEGRAM_ID_BASE = 7_000_000_000
SYNTHETIC_REMNAWAVE_ID_BASE = 900_000
USERNAME_PREFIX = "loadtest_"
INSERT_CHUNK = 1_000
MAX_SYNTHETIC_USERS = 100_000


def _guard(database_url: str) -> None:
    if os.environ.get("ALLOW_LOADTEST_SEED") != "1":
        raise SystemExit(
            "Refusing to run: set ALLOW_LOADTEST_SEED=1 to confirm this is a disposable database."
        )
    name = database_url.rsplit("/", 1)[-1].split("?", 1)[0].lower()
    if "test" not in name and "dev" not in name:
        raise SystemExit(
            f"Refusing to use database {name!r}: the name must contain 'test' or 'dev'. "
            "Point DATABASE_URL at an isolated disposable database."
        )


def _managed_user_condition(User):
    return and_(
        User.telegram_id >= SYNTHETIC_TELEGRAM_ID_BASE,
        User.telegram_id < SYNTHETIC_TELEGRAM_ID_BASE + MAX_SYNTHETIC_USERS,
        User.username.startswith(USERNAME_PREFIX, autoescape=True),
    )


async def _delete_synthetic_rows(db) -> int:
    from app.models import AutopayAttempt, Payment, ReferralCode, User

    users = select(User.id).where(_managed_user_condition(User))
    count = int(await db.scalar(select(func.count()).select_from(User).where(_managed_user_condition(User))) or 0)

    await db.execute(delete(AutopayAttempt).where(AutopayAttempt.user_id.in_(users)))
    await db.execute(delete(Payment).where(Payment.user_id.in_(users)))
    await db.execute(delete(ReferralCode).where(ReferralCode.user_id.in_(users)))
    await db.execute(delete(User).where(_managed_user_condition(User)))
    await db.commit()
    return count


async def _ensure_reference_rows(db):
    from app.models import Plan, PlanPeriod, Privilege

    privilege = await db.scalar(
        select(Privilege).where(Privilege.is_default.is_(True)).order_by(Privilege.id).limit(1)
    )
    if privilege is None:
        privilege = Privilege(name="LOADTEST_DEFAULT", is_default=True, sort_order=0)
        db.add(privilege)
        await db.flush()

    plan = await db.scalar(select(Plan).where(Plan.name == "loadtest_benchmark_plan").limit(1))
    if plan is None:
        plan = Plan(
            name="loadtest_benchmark_plan",
            short_name="loadtest",
            price=Decimal("100.00"),
            duration_days=30,
            plan_type="periodic",
            name_ru="Нагрузочный тариф",
            name_en="Load-test plan",
            device_limit_default=3,
            is_active=True,
            is_archived=False,
        )
        db.add(plan)
        await db.flush()

    period = await db.scalar(
        select(PlanPeriod).where(PlanPeriod.plan_id == plan.id, PlanPeriod.duration_days == 30).limit(1)
    )
    if period is None:
        period = PlanPeriod(plan_id=plan.id, duration_days=30, price=Decimal("100.00"))
        db.add(period)
        await db.flush()

    await db.commit()
    return int(privilege.id), int(plan.id), int(period.id), plan.name


async def seed_data(users: int, *, replace: bool = True) -> dict[str, int]:
    from app.database import AsyncSessionFactory
    from app.models import AutopayAttempt, Payment, User

    if users <= 0:
        raise ValueError("users must be greater than zero")

    now = datetime.now(timezone.utc).replace(microsecond=0)
    counts = {"deleted_users": 0, "users": 0, "payments": 0, "autopay_attempts": 0}
    async with AsyncSessionFactory() as db:
        if replace:
            counts["deleted_users"] = await _delete_synthetic_rows(db)
        privilege_id, _plan_id, period_id, plan_name = await _ensure_reference_rows(db)

        collision = await db.scalar(
            select(func.count()).select_from(User).where(
                User.telegram_id >= SYNTHETIC_TELEGRAM_ID_BASE,
                User.telegram_id < SYNTHETIC_TELEGRAM_ID_BASE + users,
            )
        )
        if collision:
            raise RuntimeError("synthetic IDs already exist; rerun with replace enabled")

        for start in range(0, users, INSERT_CHUNK):
            end = min(start + INSERT_CHUNK, users)
            user_rows = []
            for index in range(start, end):
                active = index % 10 < 6
                status = "active" if active else ("expired" if index % 10 < 8 else "inactive")
                expiry = now + timedelta(days=30 + (index % 60)) if active else now - timedelta(days=1 + index % 90)
                user_rows.append({
                    "telegram_id": SYNTHETIC_TELEGRAM_ID_BASE + index,
                    "username": f"{USERNAME_PREFIX}{index:06d}",
                    "first_name": "Load",
                    "referral_code": f"LT{index:028X}",
                    "privilege_id": privilege_id,
                    "current_plan_name": plan_name,
                    "current_plan_period_id": period_id if active else None,
                    "subscription_status": status,
                    "subscription_expires_at": expiry,
                    "autopay_enabled": True,
                    "trial_used": index % 4 == 0,
                    "is_banned": False,
                    "balance": Decimal(index % 50_000) / Decimal(100),
                    "remnawave_numeric_id": SYNTHETIC_REMNAWAVE_ID_BASE + index,
                    "traffic_used_bytes": (index % 500) * 1024**3,
                    "created_at": now - timedelta(minutes=index % 400_000),
                    "updated_at": now,
                })
            await db.execute(User.__table__.insert(), user_rows)
            await db.commit()
            counts["users"] += len(user_rows)
            print(f"  users {counts['users']}/{users}", end="\r", flush=True)
        print()

        last_id = 0
        while True:
            user_page = (await db.execute(
                select(User.id, User.telegram_id, User.subscription_status, User.subscription_expires_at)
                .where(
                    User.telegram_id >= SYNTHETIC_TELEGRAM_ID_BASE,
                    User.telegram_id < SYNTHETIC_TELEGRAM_ID_BASE + users,
                    User.id > last_id,
                )
                .order_by(User.id)
                .limit(INSERT_CHUNK)
            )).all()
            if not user_page:
                break
            last_id = int(user_page[-1].id)
            payment_rows = []
            autopay_rows = []
            for user_id, telegram_id, status, expires_at in user_page:
                index = int(telegram_id) - SYNTHETIC_TELEGRAM_ID_BASE
                payment_status = (
                    "pending" if index % 20 < 18 else ("completed" if index % 20 == 18 else "failed")
                )
                due = payment_status == "pending" and index % 20 == 0
                payment_rows.append({
                    "user_id": int(user_id),
                    "amount": Decimal(100 + index % 9_900) / Decimal(100),
                    "currency": "RUB",
                    "provider": ("heleket", "platega", "moxin", "2328pay")[index % 4],
                    "status": payment_status,
                    "payment_type": "topup",
                    "created_at": now - timedelta(hours=1),
                    "updated_at": now,
                    "completed_at": now - timedelta(minutes=30) if payment_status == "completed" else None,
                    "last_checked_at": now - timedelta(days=2) if due else now,
                    "check_count": 1,
                })
                if status == "active" and expires_at is not None:
                    autopay_rows.append({
                        "user_id": int(user_id),
                        "cycle_expires_at": expires_at,
                        "attempt_no": 1,
                        "scheduled_for": expires_at - timedelta(hours=72),
                        "status": "pending",
                        "created_at": now,
                        "updated_at": now,
                    })

            await db.execute(Payment.__table__.insert(), payment_rows)
            if autopay_rows:
                await db.execute(AutopayAttempt.__table__.insert(), autopay_rows)
            await db.commit()
            counts["payments"] += len(payment_rows)
            counts["autopay_attempts"] += len(autopay_rows)

        for table in ("users", "payments", "autopay_attempts"):
            await db.execute(text(f"ANALYZE {table}"))
        await db.commit()

    print(
        "seed complete: "
        f"users={counts['users']}, payments={counts['payments']}, "
        f"autopay_attempts={counts['autopay_attempts']}"
    )
    return counts


async def purge_data() -> int:
    from app.database import AsyncSessionFactory

    async with AsyncSessionFactory() as db:
        count = await _delete_synthetic_rows(db)
    return count


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Seed or purge synthetic rows in an isolated development/test database."
    )
    parser.add_argument("--users", type=int, choices=(1_000, 10_000, 100_000), default=10_000)
    parser.add_argument("--purge", action="store_true")
    args = parser.parse_args()

    from app.config import settings

    _guard(settings.database_url)
    if args.purge:
        removed = asyncio.run(purge_data())
        print(f"purged {removed} synthetic users and related rows")
    else:
        asyncio.run(seed_data(args.users, replace=True))


if __name__ == "__main__":
    sys.exit(main())
