import math
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import Integer, case, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Campaign, CampaignAttribution, PAYMENT_SYSTEM_PROVIDERS, Payment, User
from app.services.payment_method_labels import payment_method_display_name

_EXTERNAL_PAYMENT_TYPES = ("balance", "subscription", "gift")


def _money(value: Decimal | int | None) -> str:
    return str(Decimal(value or 0).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _parse_date(value: str | None, name: str) -> date:
    if not value:
        raise ValueError(f"{name}_required")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"invalid_{name}") from exc


def _resolution(duration_seconds: float, range_name: str) -> tuple[int, str]:
    if range_name == "today":
        return 3600, "hour"
    if range_name in {"week", "month"}:
        return 86400, "day"
    for seconds, name in ((3600, "hour"), (86400, "day"), (604800, "week"), (2592000, "month")):
        if math.ceil(duration_seconds / seconds) <= 200:
            return seconds, name
    seconds = max(1, math.ceil(duration_seconds / 200))
    return seconds, f"{seconds}s"


def _bucket_expression(column, from_at: datetime, bucket_seconds: int):
    return cast(func.floor(func.extract("epoch", column - from_at) / bucket_seconds), Integer)


async def campaign_statistics(
    db: AsyncSession,
    campaign_id: int,
    *,
    range_name: str,
    start_date_text: str | None,
    end_date_text: str | None,
    time_zone_name: str,
) -> dict:
    campaign = await db.get(Campaign, campaign_id)
    if campaign is None:
        raise LookupError("campaign_not_found")
    try:
        zone = ZoneInfo(time_zone_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("invalid_time_zone") from exc

    now = datetime.now(timezone.utc)
    if range_name == "today":
        from_at, to_at = now - timedelta(hours=24), now
    elif range_name == "week":
        from_at, to_at = now - timedelta(days=7), now
    elif range_name == "month":
        from_at, to_at = now - timedelta(days=30), now
    elif range_name == "all":
        if start_date_text is not None or end_date_text is not None:
            raise ValueError("date_bounds_only_allowed_for_custom_range")
        from_at, to_at = campaign.created_at, now
    elif range_name == "custom":
        start_date = _parse_date(start_date_text, "start_date")
        end_date = _parse_date(end_date_text, "end_date")
        if start_date > end_date:
            raise ValueError("invalid_date_range")
        local_today = now.astimezone(zone).date()
        campaign_local_date = campaign.created_at.astimezone(zone).date()
        if start_date < campaign_local_date:
            raise ValueError("start_date_before_campaign")
        if end_date > local_today:
            raise ValueError("end_date_after_today")
        from_at = datetime.combine(start_date, time.min, tzinfo=zone).astimezone(timezone.utc)
        to_at = datetime.combine(end_date + timedelta(days=1), time.min, tzinfo=zone).astimezone(timezone.utc)
    else:
        raise ValueError("invalid_range")

    if range_name == "custom" and from_at < campaign.created_at:
        from_at = campaign.created_at
    if to_at <= from_at:
        to_at = from_at + timedelta(seconds=1)
    duration_seconds = (to_at - from_at).total_seconds()
    bucket_seconds, resolution = _resolution(duration_seconds, range_name)
    point_count = max(1, math.ceil(duration_seconds / bucket_seconds))
    if point_count > 200:
        bucket_seconds = math.ceil(duration_seconds / 200)
        resolution = f"{bucket_seconds}s"
        point_count = math.ceil(duration_seconds / bucket_seconds)

    attribution_filter = (
        CampaignAttribution.campaign_id == campaign.id,
        User.id == CampaignAttribution.user_id,
        User.merged_into_user_id.is_(None),
    )
    registration_count = int(
        await db.scalar(
            select(func.count())
            .select_from(CampaignAttribution)
            .join(User, User.id == CampaignAttribution.user_id)
            .where(*attribution_filter)
        )
        or 0
    )

    payments_filter = (
        Payment.user_id == CampaignAttribution.user_id,
        Payment.status == "completed",
        Payment.provider.in_(PAYMENT_SYSTEM_PROVIDERS),
        Payment.payment_type.in_(_EXTERNAL_PAYMENT_TYPES),
    )
    payment_totals = await db.execute(
        select(
            func.coalesce(func.sum(Payment.amount), 0),
            func.count(Payment.id),
        )
        .select_from(CampaignAttribution)
        .join(User, User.id == CampaignAttribution.user_id)
        .join(Payment, Payment.user_id == User.id)
        .where(CampaignAttribution.campaign_id == campaign.id, User.merged_into_user_id.is_(None), *payments_filter)
    )
    revenue, external_payment_count = payment_totals.one()
    revenue = Decimal(revenue or 0)
    external_payment_count = int(external_payment_count or 0)
    plan_payers_count = int(
        await db.scalar(
            select(func.count(func.distinct(Payment.user_id)))
            .select_from(CampaignAttribution)
            .join(User, User.id == CampaignAttribution.user_id)
            .join(Payment, Payment.user_id == User.id)
            .where(
                CampaignAttribution.campaign_id == campaign.id,
                User.merged_into_user_id.is_(None),
                Payment.status == "completed",
                Payment.payment_type == "subscription",
                Payment.amount > 0,
                Payment.provider.in_((*PAYMENT_SYSTEM_PROVIDERS, "balance")),
            )
        )
        or 0
    )
    conversion_percent = (
        (Decimal(plan_payers_count) * Decimal(100) / Decimal(registration_count)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if registration_count
        else Decimal("0.00")
    )
    average_check = (
        (revenue / Decimal(external_payment_count)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if external_payment_count
        else Decimal("0.00")
    )

    methods_result = await db.execute(
        select(CampaignAttribution.registration_method, func.count())
        .select_from(CampaignAttribution)
        .join(User, User.id == CampaignAttribution.user_id)
        .where(*attribution_filter)
        .group_by(CampaignAttribution.registration_method)
        .order_by(func.count().desc(), CampaignAttribution.registration_method.asc().nulls_last())
    )
    registration_methods = [
        {"registration_method": method, "registration_count": int(count)}
        for method, count in methods_result.all()
    ]

    methods_payment_result = await db.execute(
        select(
            Payment.provider,
            Payment.payment_method,
            func.count(Payment.id),
            func.coalesce(func.sum(Payment.amount), 0),
        )
        .select_from(CampaignAttribution)
        .join(User, User.id == CampaignAttribution.user_id)
        .join(Payment, Payment.user_id == User.id)
        .where(CampaignAttribution.campaign_id == campaign.id, User.merged_into_user_id.is_(None), *payments_filter)
        .group_by(Payment.provider, Payment.payment_method)
        .order_by(func.count(Payment.id).desc(), func.coalesce(func.sum(Payment.amount), 0).desc())
        .limit(10)
    )
    payment_methods = [
        {
            "payment_provider": provider,
            "payment_method": method,
            "payment_method_display": (
                payment_method_display_name(provider, method)
                if provider in PAYMENT_SYSTEM_PROVIDERS
                else None
            ),
            "payment_count": int(count),
            "revenue_rub": _money(amount),
        }
        for provider, method, count, amount in methods_payment_result.all()
    ]

    registrations_bucket = _bucket_expression(CampaignAttribution.created_at, from_at, bucket_seconds)
    registrations_result = await db.execute(
        select(registrations_bucket.label("bucket"), func.count())
        .select_from(CampaignAttribution)
        .join(User, User.id == CampaignAttribution.user_id)
        .where(
            CampaignAttribution.campaign_id == campaign.id,
            User.merged_into_user_id.is_(None),
            CampaignAttribution.created_at >= from_at,
            CampaignAttribution.created_at < to_at,
        )
        .group_by(registrations_bucket)
    )
    registration_buckets = {int(bucket): int(count) for bucket, count in registrations_result.all()}

    topups_bucket = _bucket_expression(Payment.completed_at, from_at, bucket_seconds)
    topups_result = await db.execute(
        select(topups_bucket.label("bucket"), func.coalesce(func.sum(Payment.amount), 0))
        .select_from(CampaignAttribution)
        .join(User, User.id == CampaignAttribution.user_id)
        .join(Payment, Payment.user_id == User.id)
        .where(
            CampaignAttribution.campaign_id == campaign.id,
            User.merged_into_user_id.is_(None),
            Payment.status == "completed",
            Payment.provider.in_(PAYMENT_SYSTEM_PROVIDERS),
            Payment.payment_type == "balance",
            Payment.completed_at >= from_at,
            Payment.completed_at < to_at,
        )
        .group_by(topups_bucket)
    )
    topup_buckets = {int(bucket): Decimal(amount or 0) for bucket, amount in topups_result.all()}
    points = [
        {
            "bucket_start_at": (from_at + timedelta(seconds=bucket_seconds * index)).isoformat(),
            "registration_count": registration_buckets.get(index, 0),
            "balance_topups_rub": _money(topup_buckets.get(index, Decimal("0.00"))),
        }
        for index in range(point_count)
    ]

    return {
        "campaign": {
            "id": campaign.id,
            "name": campaign.name,
            "label": campaign.label,
            "bonus_types": [bonus.get("type") for bonus in campaign.bonuses or []],
        },
        "registration_count": registration_count,
        "revenue_rub": _money(revenue),
        "plan_payers_count": plan_payers_count,
        "conversion_percent": str(conversion_percent),
        "average_check_rub": str(average_check),
        "external_payment_count": external_payment_count,
        "registration_methods": registration_methods,
        "top_payment_methods": payment_methods,
        "chart": {
            "range": range_name,
            "time_zone": time_zone_name,
            "from_at": from_at.isoformat(),
            "to_at": to_at.isoformat(),
            "resolution": resolution,
            "points": points,
        },
    }


async def campaign_users(
    db: AsyncSession, campaign_id: int, *, page: int, page_size: int
) -> dict:
    campaign = await db.get(Campaign, campaign_id)
    if campaign is None:
        raise LookupError("campaign_not_found")
    if page < 1:
        raise ValueError("invalid_page")
    if page_size < 1 or page_size > 100:
        raise ValueError("invalid_page_size")

    external_topups = (
        select(Payment.user_id.label("user_id"), func.sum(Payment.amount).label("total_topups"))
        .where(
            Payment.status == "completed",
            Payment.provider.in_(PAYMENT_SYSTEM_PROVIDERS),
            Payment.payment_type == "balance",
        )
        .group_by(Payment.user_id)
        .subquery("campaign_user_topups")
    )
    filters = (
        CampaignAttribution.campaign_id == campaign.id,
        User.merged_into_user_id.is_(None),
    )
    total = int(
        await db.scalar(
            select(func.count())
            .select_from(CampaignAttribution)
            .join(User, User.id == CampaignAttribution.user_id)
            .where(*filters)
        )
        or 0
    )
    rows = (
        await db.execute(
            select(CampaignAttribution, User, external_topups.c.total_topups)
            .join(User, User.id == CampaignAttribution.user_id)
            .outerjoin(external_topups, external_topups.c.user_id == User.id)
            .where(*filters)
            .order_by(
                case((external_topups.c.total_topups > 0, 0), else_=1),
                external_topups.c.total_topups.desc().nulls_last(),
                CampaignAttribution.created_at.desc(),
                User.id.desc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    from app.services.user.accounts import get_preferred_openid_identities

    openid_names = await get_preferred_openid_identities(db, [user.id for _, user, _ in rows])
    items = []
    for attribution, user, amount in rows:
        name = " ".join(part for part in (user.first_name, user.last_name) if part).strip()
        if not name and user.username:
            name = f"@{user.username.lstrip('@')}"
        if not name:
            openid_name, openid_email = openid_names.get(user.id, (None, None))
            name = (
                openid_name
                or openid_email
                or (str(user.telegram_id) if user.telegram_id is not None else f"user-{user.id}")
            )
        topups = Decimal(amount or 0)
        items.append({
            "user_id": user.id,
            "display_name": name,
            "registration_method": attribution.registration_method,
            "registered_at": attribution.created_at.isoformat(),
            "total_topups_rub": _money(topups),
            "status": "balance_topped_up" if topups > 0 else "registered",
        })
    return {
        "items": items,
        "page": page,
        "page_size": page_size,
        "total": total,
        "total_pages": math.ceil(total / page_size) if total else 0,
    }
