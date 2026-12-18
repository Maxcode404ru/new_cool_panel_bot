import asyncio
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import psutil
from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, AdminAuth
from app.models import (
    PAYMENT_SYSTEM_PROVIDERS,
    Payment,
    Plan,
    ReferralEarning,
    RemnawaveNode,
    RemnawaveSystemStats,
    SupportTicket,
    SupportTicketMessage,
    User,
)
from app.models.support_ticket import TICKET_CATEGORIES
from app.services.system_stats import installation_disk_usage

router = APIRouter(prefix="/admin", tags=["admin", "admin-stats"])


class AdminUserStats(BaseModel):
    total: int
    active: int
    trial: int
    inactive: int
    banned: int


class AdminEarningsStats(BaseModel):
    today: Decimal
    week: Decimal
    month: Decimal
    all_time: Decimal


class AdminSystemStats(BaseModel):
    cpu_percent: float
    memory_used_bytes: int
    memory_total_bytes: int
    uptime_seconds: int
    disk_used_bytes: int | None = Field(default=None, ge=0)
    disk_free_bytes: int | None = Field(default=None, ge=0)


class AdminWeeklyRevenue(BaseModel):
    week_start: str
    monday: str
    tuesday: str
    wednesday: str
    thursday: str
    friday: str
    saturday: str
    sunday: str


class AdminStatisticsOverview(BaseModel):
    online_now: int
    active_subscriptions: int
    ever_subscribed: int
    nodes_online: int
    nodes_total: int


class AdminSubscriptionsStatistics(BaseModel):
    active: int
    expired: int
    new_today: int
    new_week: int
    new_month: int


class AdminPlanStatistics(BaseModel):
    plan_id: int
    name_ru: str
    name_en: str
    is_trial: bool
    active_count: int
    new_today: int
    new_week: int
    new_month: int


class AdminTopReferral(BaseModel):
    user_id: int
    telegram_id: int
    username: str | None
    invited_count: int
    earnings_total: Decimal


class AdminAdCampaignsStatistics(BaseModel):
    items: list
    all_time_revenue: str


class AdminSupportCreatedStats(BaseModel):
    category: str
    today: int
    week: int
    month: int


class AdminSupportResponseTimeStats(BaseModel):
    category: str
    avg_response_seconds: float | None
    sample_count: int


class AdminSupportStatistics(BaseModel):
    open_count: int
    created: list[AdminSupportCreatedStats]
    response_time: list[AdminSupportResponseTimeStats]



@router.get("/stats/users", response_model=AdminUserStats, dependencies=[AdminAuth])
async def get_admin_user_stats(db: AsyncSession = DB):
    result = await db.execute(
        select(
            func.count().label("total"),
            func.count(case((User.subscription_status == "active", 1))).label("active"),
            func.count(case((User.trial_used.is_(True), 1))).label("trial"),
            func.count(
                case((User.subscription_status.in_(["inactive", "expired"]), 1))
            ).label("inactive"),
            func.count(case((User.is_banned.is_(True), 1))).label("banned"),
        )
    )
    row = result.one()
    return AdminUserStats(
        total=row.total, active=row.active, trial=row.trial,
        inactive=row.inactive, banned=row.banned,
    )


@router.get("/stats/earnings", response_model=AdminEarningsStats, dependencies=[AdminAuth])
async def get_admin_earnings_stats(db: AsyncSession = DB):
    now = datetime.now(_MSK)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = today_start - timedelta(days=now.weekday())
    month_start = today_start.replace(day=1)
    period_bounds = {
        "today": (today_start, today_start + timedelta(days=1)),
        "week": (week_start, week_start + timedelta(days=7)),
        "month": (month_start, (month_start + timedelta(days=32)).replace(day=1)),
    }

    base_filter = (Payment.status == "completed") & Payment.provider.in_(PAYMENT_SYSTEM_PROVIDERS)

    result = await db.execute(
        select(
            *[
                func.coalesce(
                    func.sum(case((
                        (Payment.completed_at >= start) & (Payment.completed_at < end),
                        Payment.amount,
                    ))),
                    0,
                ).label(period)
                for period, (start, end) in period_bounds.items()
            ],
            func.coalesce(func.sum(Payment.amount), 0).label("all_time"),
        ).where(base_filter)
    )
    row = result.one()
    cents = Decimal("0.01")
    return AdminEarningsStats(
        today=Decimal(row.today).quantize(cents),
        week=Decimal(row.week).quantize(cents),
        month=Decimal(row.month).quantize(cents),
        all_time=Decimal(row.all_time).quantize(cents),
    )


_MSK = timezone(timedelta(hours=3))
_WEEKDAY_FIELDS = (
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
)


@router.get("/stats/revenue/weekly", response_model=AdminWeeklyRevenue, dependencies=[AdminAuth])
async def get_admin_weekly_revenue(db: AsyncSession = DB):
    now_msk = datetime.now(_MSK)
    week_start_msk = (now_msk - timedelta(days=now_msk.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    day_bounds = [week_start_msk + timedelta(days=i) for i in range(8)]

    result = await db.execute(
        select(
            *[
                func.coalesce(
                    func.sum(
                        case(
                            (
                                (Payment.completed_at >= day_bounds[i])
                                & (Payment.completed_at < day_bounds[i + 1]),
                                Payment.amount,
                            )
                        )
                    ),
                    0,
                ).label(_WEEKDAY_FIELDS[i])
                for i in range(7)
            ]
        ).where(
            (Payment.status == "completed")
            & Payment.provider.in_(PAYMENT_SYSTEM_PROVIDERS)
        )
    )
    row = result.one()
    cents = Decimal("0.01")

    return AdminWeeklyRevenue(
        week_start=week_start_msk.date().isoformat(),
        **{field: str(Decimal(getattr(row, field)).quantize(cents)) for field in _WEEKDAY_FIELDS},
    )


@router.get("/stats/system", response_model=AdminSystemStats, dependencies=[AdminAuth])
async def get_admin_system_stats():
    loop = asyncio.get_running_loop()
    cpu_percent, mem, boot_time, disk = await loop.run_in_executor(
        None, lambda: (
            psutil.cpu_percent(interval=0.3), psutil.virtual_memory(),
            psutil.boot_time(), installation_disk_usage(),
        )
    )
    return AdminSystemStats(
        cpu_percent=cpu_percent,
        memory_used_bytes=mem.used,
        memory_total_bytes=mem.total,
        uptime_seconds=int(time.time() - boot_time),
        disk_used_bytes=disk[0],
        disk_free_bytes=disk[1],
    )


@router.get(
    "/stats/statistics/overview", response_model=AdminStatisticsOverview, dependencies=[AdminAuth]
)
async def get_admin_statistics_overview(db: AsyncSession = DB):
    system_stats = await db.get(RemnawaveSystemStats, 1)

    result = await db.execute(
        select(
            func.count(case((User.subscription_status == "active", 1))).label(
                "active_subscriptions"
            ),
            func.count(case((User.current_plan_name.is_not(None), 1))).label(
                "ever_subscribed"
            ),
        )
    )
    row = result.one()

    nodes_total = await db.scalar(select(func.count()).select_from(RemnawaveNode))

    return AdminStatisticsOverview(
        online_now=system_stats.online_now if system_stats else 0,
        active_subscriptions=row.active_subscriptions,
        ever_subscribed=row.ever_subscribed,
        nodes_online=system_stats.nodes_online if system_stats else 0,
        nodes_total=nodes_total or 0,
    )


@router.get(
    "/stats/statistics/subscriptions",
    response_model=AdminSubscriptionsStatistics,
    dependencies=[AdminAuth],
)
async def get_admin_statistics_subscriptions(db: AsyncSession = DB):
    now = datetime.now(timezone.utc)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = now - timedelta(days=7)
    month_start = now - timedelta(days=30)

    users_result = await db.execute(
        select(
            func.count(case((User.subscription_status == "active", 1))).label("active"),
            func.count(case((User.subscription_status == "expired", 1))).label("expired"),
        )
    )
    users_row = users_result.one()

    new_result = await db.execute(
        select(
            func.count(case((Payment.completed_at >= today_start, 1))).label("new_today"),
            func.count(case((Payment.completed_at >= week_start, 1))).label("new_week"),
            func.count(case((Payment.completed_at >= month_start, 1))).label("new_month"),
        ).where(Payment.status == "completed", Payment.payment_type == "subscription")
    )
    new_row = new_result.one()

    return AdminSubscriptionsStatistics(
        active=users_row.active,
        expired=users_row.expired,
        new_today=new_row.new_today,
        new_week=new_row.new_week,
        new_month=new_row.new_month,
    )


@router.get(
    "/stats/statistics/plans",
    response_model=list[AdminPlanStatistics],
    dependencies=[AdminAuth],
)
async def get_admin_statistics_plans(db: AsyncSession = DB):
    now = datetime.now(timezone.utc)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = now - timedelta(days=7)
    month_start = now - timedelta(days=30)

    plans_result = await db.execute(select(Plan).order_by(Plan.sort_order))
    plans = plans_result.scalars().all()

    active_result = await db.execute(
        select(User.current_plan_name, func.count())
        .where(User.current_plan_name.is_not(None))
        .group_by(User.current_plan_name)
    )
    active_counts = dict(active_result.all())

    new_result = await db.execute(
        select(
            Payment.plan_id,
            func.count(case((Payment.completed_at >= today_start, 1))).label("new_today"),
            func.count(case((Payment.completed_at >= week_start, 1))).label("new_week"),
            func.count(case((Payment.completed_at >= month_start, 1))).label("new_month"),
        )
        .where(Payment.status == "completed", Payment.plan_id.is_not(None))
        .group_by(Payment.plan_id)
    )
    new_by_plan = {row.plan_id: row for row in new_result.all()}

    items = []
    for plan in plans:
        new_row = new_by_plan.get(plan.id)
        items.append(
            AdminPlanStatistics(
                plan_id=plan.id,
                name_ru=plan.name_ru,
                name_en=plan.name_en,
                is_trial=plan.plan_type == "trial",
                active_count=active_counts.get(plan.name, 0),
                new_today=new_row.new_today if new_row else 0,
                new_week=new_row.new_week if new_row else 0,
                new_month=new_row.new_month if new_row else 0,
            )
        )
    return items


@router.get(
    "/stats/statistics/top-referrals",
    response_model=list[AdminTopReferral],
    dependencies=[AdminAuth],
)
async def get_admin_statistics_top_referrals(
    sort: str = Query("count", pattern="^(count|revenue)$"), db: AsyncSession = DB
):
    invited = (
        select(User.referred_by_id, func.count().label("invited_count"))
        .where(User.referred_by_id.is_not(None))
        .group_by(User.referred_by_id)
        .subquery()
    )
    earnings = (
        select(
            ReferralEarning.referrer_id,
            func.sum(ReferralEarning.amount).label("earnings_total"),
        )
        .group_by(ReferralEarning.referrer_id)
        .subquery()
    )

    order_column = invited.c.invited_count if sort == "count" else earnings.c.earnings_total

    result = await db.execute(
        select(
            User.id,
            User.telegram_id,
            User.username,
            func.coalesce(invited.c.invited_count, 0).label("invited_count"),
            func.coalesce(earnings.c.earnings_total, 0).label("earnings_total"),
        )
        .outerjoin(invited, invited.c.referred_by_id == User.id)
        .outerjoin(earnings, earnings.c.referrer_id == User.id)
        .where(invited.c.invited_count.is_not(None) | earnings.c.earnings_total.is_not(None))
        .order_by(order_column.desc().nullslast())
        .limit(5)
    )

    cents = Decimal("0.01")
    return [
        AdminTopReferral(
            user_id=row.id,
            telegram_id=row.telegram_id,
            username=row.username,
            invited_count=row.invited_count,
            earnings_total=Decimal(row.earnings_total).quantize(cents),
        )
        for row in result.all()
    ]


@router.get(
    "/stats/statistics/ad-campaigns",
    response_model=AdminAdCampaignsStatistics,
    dependencies=[AdminAuth],
)
async def get_admin_statistics_ad_campaigns():
    return AdminAdCampaignsStatistics(items=[], all_time_revenue="0.00")


@router.get(
    "/stats/statistics/support",
    response_model=AdminSupportStatistics,
    dependencies=[AdminAuth],
)
async def get_admin_statistics_support(db: AsyncSession = DB):
    now = datetime.now(timezone.utc)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = now - timedelta(days=7)
    month_start = now - timedelta(days=30)

    open_count = await db.scalar(
        select(func.count()).select_from(SupportTicket).where(SupportTicket.status == "open")
    )

    created_result = await db.execute(
        select(
            SupportTicket.category,
            func.count(case((SupportTicket.created_at >= today_start, 1))).label("today"),
            func.count(case((SupportTicket.created_at >= week_start, 1))).label("week"),
            func.count(case((SupportTicket.created_at >= month_start, 1))).label("month"),
        ).group_by(SupportTicket.category)
    )
    created_by_category = {row.category: row for row in created_result.all()}

    all_created_result = await db.execute(
        select(
            func.count(case((SupportTicket.created_at >= today_start, 1))).label("today"),
            func.count(case((SupportTicket.created_at >= week_start, 1))).label("week"),
            func.count(case((SupportTicket.created_at >= month_start, 1))).label("month"),
        )
    )
    all_created_row = all_created_result.one()

    created = [
        AdminSupportCreatedStats(
            category="all",
            today=all_created_row.today, week=all_created_row.week, month=all_created_row.month,
        )
    ]
    for category in TICKET_CATEGORIES:
        row = created_by_category.get(category)
        created.append(AdminSupportCreatedStats(
            category=category,
            today=row.today if row else 0, week=row.week if row else 0, month=row.month if row else 0,
        ))

    first_admin_reply = (
        select(
            SupportTicketMessage.ticket_id,
            func.min(SupportTicketMessage.created_at).label("first_admin_at"),
        )
        .where(SupportTicketMessage.sender_type == "admin")
        .group_by(SupportTicketMessage.ticket_id)
        .subquery()
    )
    response_seconds = func.extract("epoch", first_admin_reply.c.first_admin_at - SupportTicket.created_at)
    response_result = await db.execute(
        select(
            SupportTicket.category,
            func.sum(response_seconds).label("total_seconds"),
            func.count().label("sample_count"),
        )
        .join(first_admin_reply, first_admin_reply.c.ticket_id == SupportTicket.id)
        .group_by(SupportTicket.category)
    )
    response_by_category = {row.category: row for row in response_result.all()}

    def _response_stats(category: str, total_seconds, sample_count: int) -> AdminSupportResponseTimeStats:
        return AdminSupportResponseTimeStats(
            category=category,
            avg_response_seconds=float(total_seconds) / sample_count if sample_count else None,
            sample_count=sample_count,
        )

    all_samples = sum(row.sample_count for row in response_by_category.values())
    all_seconds = sum(float(row.total_seconds) for row in response_by_category.values())
    response_time = [_response_stats("all", all_seconds, all_samples)]
    for category in TICKET_CATEGORIES:
        row = response_by_category.get(category)
        response_time.append(_response_stats(category, row.total_seconds if row else 0, row.sample_count if row else 0))

    return AdminSupportStatistics(open_count=open_count or 0, created=created, response_time=response_time)
