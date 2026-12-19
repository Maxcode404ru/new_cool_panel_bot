from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import ROUND_CEILING, ROUND_DOWN, Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Plan, PlanPeriod, User
from app.services import device_addon
from app.services.user.privileges import resolve_privilege_discount_percent
from app.services import community_discount
from app.services import campaigns
from app.services.plan_retention import PLAN_RETENTION
from app.services.renewal_period import current_plan


def _promo_discount_percent(user: User, plan_id: int) -> int:
    now = datetime.now(timezone.utc)
    if (
        not user.active_discount_percent
        or (user.active_discount_expires_at is not None and user.active_discount_expires_at <= now)
        or (user.active_discount_plan_id is not None and user.active_discount_plan_id != plan_id)
    ):
        return 0
    return user.active_discount_percent


@dataclass(frozen=True)
class DiscountedPrice:
    price: Decimal
    discount_code: str | None
    discount_percent: int | None


async def resolve_discounted_price(
    db: AsyncSession,
    user: User,
    plan_id: int,
    base_price: Decimal,
    period_id: int | None = None,
    community_membership_override: bool | None = None,
) -> DiscountedPrice:
    promo_pct = _promo_discount_percent(user, plan_id)
    privilege_pct = await resolve_privilege_discount_percent(db, user, plan_id, period_id)
    community_pct = await community_discount.discount_percent(
        db, user.id, user.telegram_id, plan_id, community_membership_override
    )
    campaign_pct = await campaigns.discount_percent(db, user.id, plan_id)
    best_pct = max(promo_pct, privilege_pct, community_pct, campaign_pct)

    if best_pct <= 0:
        return DiscountedPrice(base_price, None, None)

    factor = Decimal(100 - best_pct) / Decimal(100)
    discounted = (base_price * factor).quantize(Decimal("1"), rounding=ROUND_CEILING)
    if promo_pct == best_pct:
        discount_code = user.active_discount_promo_code
    elif community_pct == best_pct:
        discount_code = community_discount.COMMUNITY_DISCOUNT_PAYMENT_CODE
    elif campaign_pct == best_pct:
        discount_code = campaigns.CAMPAIGN_DISCOUNT_PAYMENT_CODE
    else:
        discount_code = None
    return DiscountedPrice(discounted, discount_code, best_pct)


async def compute_discounted_price(
    db: AsyncSession,
    user: User,
    plan_id: int,
    base_price: Decimal,
    period_id: int | None = None,
    community_membership_override: bool | None = None,
) -> tuple[Decimal, str | None]:
    result = await resolve_discounted_price(
        db, user, plan_id, base_price, period_id, community_membership_override
    )
    return result.price, result.discount_code


def compute_plan_switch_days(
    old_plan: Plan, remaining_days: int, new_price: Decimal, new_duration_days: int
) -> int:
    if remaining_days <= 0 or not old_plan.duration_days or not new_duration_days:
        return 0
    old_price_per_day = (old_plan.price / Decimal(old_plan.duration_days)).quantize(
        Decimal("0.01"), rounding=ROUND_CEILING
    )
    new_price_per_day = (new_price / Decimal(new_duration_days)).quantize(Decimal("0.01"), rounding=ROUND_CEILING)
    if new_price_per_day <= 0:
        return 0
    remaining_value = old_price_per_day * remaining_days
    return int((remaining_value / new_price_per_day).to_integral_value(rounding=ROUND_DOWN))


def price_device_addon_increase(plan: Plan, user: User, quantity: int) -> tuple[Decimal, str | None]:
    if plan.plan_type != "periodic" or plan.device_addon_price_per_30_days is None:
        return Decimal("0"), "device_addon_unavailable"

    now = datetime.now(timezone.utc)
    if user.subscription_status != "active" or not user.subscription_expires_at:
        return Decimal("0"), "no_active_subscription"

    days_left = device_addon.remaining_days(now, user.subscription_expires_at)
    if days_left <= 0:
        return Decimal("0"), "no_active_subscription"

    base_limit = user.device_limit_override if user.device_limit_override is not None else plan.device_limit_default
    active_addon = device_addon.active_addon_count(user, now)
    if plan.device_limit_max is not None and base_limit + active_addon + quantity > plan.device_limit_max:
        return Decimal("0"), "device_limit_max_exceeded"

    price = device_addon.calculate_addon_price(plan.device_addon_price_per_30_days, days_left) * quantity
    return price, None


def price_bundled_device_addon(plan: Plan, period: PlanPeriod, quantity: int) -> tuple[Decimal, str | None]:
    if quantity <= 0:
        return Decimal("0"), None
    if plan.plan_type != "periodic" or plan.device_addon_price_per_30_days is None:
        return Decimal("0"), "device_addon_unavailable"
    if plan.device_limit_max is not None and plan.device_limit_default + quantity > plan.device_limit_max:
        return Decimal("0"), "device_limit_max_exceeded"
    price = device_addon.calculate_addon_price(plan.device_addon_price_per_30_days, period.duration_days) * quantity
    return price, None


def resolve_renewal_device_addon_target(user: User, plan: Plan) -> int:
    now = datetime.now(timezone.utc)
    current = device_addon.active_addon_count(user, now)
    target = user.device_addon_pending_count if user.device_addon_pending_count is not None else current
    if plan.device_limit_max is not None:
        target = min(target, max(plan.device_limit_max - plan.device_limit_default, 0))
    return max(target, 0)


def schedule_device_addon_decrease(user: User, target_count: int) -> tuple[bool, str]:
    now = datetime.now(timezone.utc)
    current = device_addon.active_addon_count(user, now)
    if target_count < 0 or target_count > current:
        return False, "not_a_decrease"
    user.device_addon_pending_count = None if target_count == current else target_count
    return True, "ok"


@dataclass
class PurchaseQuote:
    mode: str
    plan_price: Decimal
    explicit_addon_price: Decimal
    auto_renew_addon_price: Decimal
    switch_addon_surcharge: Decimal
    total: Decimal
    converted_days: int
    resulting_device_addon_count: int
    discount_code: str | None
    discount_percent: int | None
    error_code: str | None


async def quote_subscription_purchase(
    db: AsyncSession,
    user: User,
    plan: Plan,
    period: PlanPeriod,
    explicit_quantity: int,
    community_membership_override: bool | None = None,
) -> PurchaseQuote:
    discount = await resolve_discounted_price(
        db, user, plan.id, period.price, period.id, community_membership_override
    )
    plan_price = discount.price
    explicit_addon_price, error_code = price_bundled_device_addon(plan, period, explicit_quantity)

    now = datetime.now(timezone.utc)
    is_active_now = (
        user.subscription_status == "active"
        and user.subscription_expires_at is not None
        and user.subscription_expires_at > now
    )
    if user.current_plan_name and is_active_now and user.current_plan_name != plan.name:
        mode = "switch"
    elif user.current_plan_name and is_active_now and user.current_plan_name == plan.name:
        mode = "renewal"
    else:
        mode = "fresh"

    auto_renew_addon_price = Decimal("0")
    switch_addon_surcharge = Decimal("0")
    converted_days = 0
    resulting_device_addon_count = explicit_quantity

    if mode == "renewal":
        target = resolve_renewal_device_addon_target(user, plan)
        if target:
            auto_renew_addon_price = device_addon.calculate_addon_price(
                plan.device_addon_price_per_30_days, period.duration_days
            ) * target
        resulting_device_addon_count = target + explicit_quantity
        if (
            not error_code
            and plan.device_limit_max is not None
            and plan.device_limit_default + resulting_device_addon_count > plan.device_limit_max
        ):
            error_code = "device_limit_max_exceeded"
    elif mode == "switch":
        old_plan = await current_plan(db, user)
        remaining_days = (user.subscription_expires_at - now).days
        converted_days = (
            compute_plan_switch_days(old_plan, remaining_days, period.price, period.duration_days)
            if old_plan
            else 0
        )

        carried = device_addon.active_addon_count(user, now)
        if carried and plan.device_addon_price_per_30_days is not None:
            if old_plan is not None and old_plan.device_addon_price_per_30_days is not None:
                price_diff = plan.device_addon_price_per_30_days - old_plan.device_addon_price_per_30_days
                if price_diff > 0:
                    diff_day_price = device_addon.device_addon_day_price(price_diff)
                    remaining = device_addon.remaining_days(now, user.subscription_expires_at)
                    switch_addon_surcharge = diff_day_price * remaining * carried
        resulting_device_addon_count = carried + explicit_quantity
        if (
            not error_code
            and explicit_quantity > 0
            and plan.device_limit_max is not None
            and plan.device_limit_default + resulting_device_addon_count > plan.device_limit_max
        ):
            error_code = "device_limit_max_exceeded"

    total = plan_price + explicit_addon_price + auto_renew_addon_price + switch_addon_surcharge
    return PurchaseQuote(
        mode=mode,
        plan_price=plan_price,
        explicit_addon_price=explicit_addon_price,
        auto_renew_addon_price=auto_renew_addon_price,
        switch_addon_surcharge=switch_addon_surcharge,
        total=total,
        converted_days=converted_days,
        resulting_device_addon_count=resulting_device_addon_count,
        discount_code=discount.discount_code,
        discount_percent=discount.discount_percent,
        error_code=error_code,
    )


def plan_visible_to_user(plan: Plan, user: User | None) -> bool:
    if not plan.privilege_ids:
        return True
    return user is not None and user.privilege_id in plan.privilege_ids


def plan_purchasable_by_user(plan: Plan, user: User, now: datetime) -> bool:
    if not plan.is_active:
        return False
    if not plan.is_archived:
        return True
    if user.current_plan_name != plan.name:
        return False
    if user.subscription_status == "active" and (
        user.subscription_expires_at is None or user.subscription_expires_at > now
    ):
        return True
    return (
        user.subscription_expires_at is not None
        and now - user.subscription_expires_at < PLAN_RETENTION
    )
