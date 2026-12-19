from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.models import (
    Campaign,
    CampaignAttribution,
    Plan,
    PlanPeriod,
    Privilege,
    PrivilegePlanDiscount,
    TelegramCommunityDiscountSettings,
    User,
)
from app.api.v1 import plans as plans_api

COMMUNITY_CHAT_ID = "-100123450001"


async def _plan(db, name: str, prices: tuple[tuple[int, Decimal], ...] = ((30, Decimal("1000.00")),), *,
                addon_price: Decimal | None = None, privilege_ids: list[int] | None = None) -> tuple[Plan, list[PlanPeriod]]:
    plan = Plan(
        name=name,
        short_name=name,
        price=prices[0][1],
        duration_days=prices[0][0],
        plan_type="periodic",
        name_ru=name,
        name_en=name,
        device_limit_default=3,
        device_limit_max=10,
        device_addon_price_per_30_days=addon_price,
        privilege_ids=privilege_ids or [],
    )
    db.add(plan)
    await db.flush()
    periods = [PlanPeriod(plan_id=plan.id, duration_days=days, price=price) for days, price in prices]
    db.add_all(periods)
    await db.commit()
    for period in periods:
        await db.refresh(period)
    return plan, periods


async def _quote(client, user: User, plan: Plan, period: PlanPeriod, cabinet_auth, *, quantity: int = 0):
    return await client.post(
        "/api/me/subscription/quote",
        json={"plan_id": plan.id, "period_id": period.id, "device_addon_quantity": quantity},
        headers=cabinet_auth(user),
    )


async def _community_offer(db, plan_ids: list[int], percent: int) -> None:
    db.add(TelegramCommunityDiscountSettings(
        id=1,
        enabled=True,
        chat_id=COMMUNITY_CHAT_ID,
        chat_title_override="Community",
        resolved_chat_title="Community",
        join_url_override="https://t.me/community",
        resolved_join_url="https://t.me/community",
        discount_percent=percent,
        plan_ids=plan_ids,
        benefits={"discount_enabled": True, "free_subscription": None},
    ))
    await db.commit()


async def _campaign_discount(db, user: User, percent: int) -> None:
    campaign = Campaign(name="Checkout", label=f"quote-{user.id}", bonuses=[{"type": "discount", "percent": percent}])
    db.add(campaign)
    await db.flush()
    db.add(CampaignAttribution(
        user_id=user.id,
        campaign_id=campaign.id,
        registration_method="telegram",
        bonus_snapshot=campaign.bonuses,
    ))
    await db.commit()


async def test_quote_has_zero_discount_details_without_discount(client, db, make_user, cabinet_auth):
    plan, (period,) = await _plan(db, "PUBLIC")
    user = await make_user(telegram_id=940000001)

    response = await _quote(client, user, plan, period, cabinet_auth)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["discount_percent"] is None
    assert Decimal(payload["discount_amount"]) == Decimal("0.00")
    assert Decimal(payload["plan_price"]) == Decimal("1000.00")
    assert Decimal(payload["total"]) == Decimal("1000.00")


@pytest.mark.parametrize("source", ["promo", "privilege", "community", "campaign"])
async def test_quote_reports_each_discount_source(client, db, make_user, cabinet_auth, monkeypatch, source):
    from app.services.user import checkout

    plan, (period,) = await _plan(db, f"SOURCE-{source}")
    user = await make_user(telegram_id=940000010 + ["promo", "privilege", "community", "campaign"].index(source))

    if source == "promo":
        user.active_discount_percent = 17
        user.active_discount_expires_at = datetime.now(timezone.utc) + timedelta(days=1)
        user.active_discount_promo_code = "SAVE17"
        await db.commit()
    elif source == "privilege":
        privilege = Privilege(name="Quote privilege", is_default=False)
        db.add(privilege)
        await db.flush()
        user.privilege_id = privilege.id
        db.add(PrivilegePlanDiscount(
            privilege_id=privilege.id, plan_id=plan.id, discount_percent=17, period_ids=[]
        ))
        await db.commit()
    elif source == "community":
        await _community_offer(db, [plan.id], 17)
        async def _member(*args, **kwargs):
            return True
        monkeypatch.setattr(checkout, "refresh_membership_for_pricing", _member)
    else:
        await _campaign_discount(db, user, 17)

    response = await _quote(client, user, plan, period, cabinet_auth)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["discount_percent"] == 17
    assert Decimal(payload["discount_amount"]) == Decimal("170.00")
    assert Decimal(payload["plan_price"]) == Decimal("830")


async def test_quote_uses_max_discount_and_supports_privilege_only_plan(
    client, db, make_user, cabinet_auth, monkeypatch
):
    from app.services.user import checkout

    privilege = Privilege(name="Hidden catalog privilege", is_default=False)
    db.add(privilege)
    await db.flush()
    plan, (period,) = await _plan(db, "PRIVILEGE-ONLY", privilege_ids=[privilege.id])
    user = await make_user(
        telegram_id=940000020,
        privilege_id=privilege.id,
        active_discount_percent=10,
        active_discount_expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        active_discount_promo_code="SAVE10",
    )
    db.add(PrivilegePlanDiscount(
        privilege_id=privilege.id, plan_id=plan.id, discount_percent=20, period_ids=[]
    ))
    await _community_offer(db, [plan.id], 25)
    await _campaign_discount(db, user, 30)

    async def _member(*args, **kwargs):
        return True
    monkeypatch.setattr(checkout, "refresh_membership_for_pricing", _member)

    anonymous_catalog = await plans_api.get_plans(lang="ru", session=None, db=db)
    assert all(item.name != plan.name for item in anonymous_catalog)
    response = await _quote(client, user, plan, period, cabinet_auth)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["discount_percent"] == 30
    assert Decimal(payload["discount_amount"]) == Decimal("300.00")
    assert Decimal(payload["plan_price"]) == Decimal("700")


async def test_quote_respects_period_and_plan_restricted_discounts(client, db, make_user, cabinet_auth):
    privilege = Privilege(name="Long period", is_default=False)
    db.add(privilege)
    await db.flush()
    plan, periods = await _plan(
        db, "PERIOD-RESTRICTED", ((30, Decimal("1000.00")), (90, Decimal("2500.00")))
    )
    other_plan, _ = await _plan(db, "PROMO-OTHER-PLAN")
    long_period = next(period for period in periods if period.duration_days == 90)
    user = await make_user(
        telegram_id=940000030,
        privilege_id=privilege.id,
        active_discount_percent=35,
        active_discount_plan_id=other_plan.id,
        active_discount_expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        active_discount_promo_code="OTHER-PLAN",
    )
    db.add(PrivilegePlanDiscount(
        privilege_id=privilege.id,
        plan_id=plan.id,
        discount_percent=15,
        period_ids=[long_period.id],
    ))
    await db.commit()

    short_quote = await _quote(client, user, plan, periods[0], cabinet_auth)
    long_quote = await _quote(client, user, plan, long_period, cabinet_auth)

    assert short_quote.status_code == long_quote.status_code == 200
    assert short_quote.json()["discount_percent"] is None
    assert Decimal(short_quote.json()["discount_amount"]) == Decimal("0.00")
    assert long_quote.json()["discount_percent"] == 15
    assert Decimal(long_quote.json()["discount_amount"]) == Decimal("375.00")


@pytest.mark.parametrize("promo_state", ["expired", "wrong_plan"])
async def test_expired_or_wrong_plan_promo_falls_back_to_community_discount(
    client, db, make_user, cabinet_auth, monkeypatch, promo_state
):
    from app.services.user import checkout

    plan, (period,) = await _plan(db, "FALLBACK")
    other_plan, _ = await _plan(db, "FALLBACK-OTHER")
    user = await make_user(
        telegram_id=940000040,
        active_discount_percent=40,
        active_discount_plan_id=other_plan.id if promo_state == "wrong_plan" else None,
        active_discount_expires_at=(
            datetime.now(timezone.utc) - timedelta(seconds=1)
            if promo_state == "expired"
            else datetime.now(timezone.utc) + timedelta(days=1)
        ),
        active_discount_promo_code=promo_state.upper(),
    )
    await _community_offer(db, [plan.id], 12)

    async def _member(*args, **kwargs):
        return True
    monkeypatch.setattr(checkout, "refresh_membership_for_pricing", _member)

    response = await _quote(client, user, plan, period, cabinet_auth)

    assert response.status_code == 200, response.text
    assert response.json()["discount_percent"] == 12
    assert Decimal(response.json()["discount_amount"]) == Decimal("120.00")
    assert Decimal(response.json()["plan_price"]) == Decimal("880")


@pytest.mark.parametrize("mode", ["renewal", "switch"])
async def test_quote_discount_amount_excludes_addons_and_preserves_total(
    client, db, make_user, cabinet_auth, mode
):
    old_plan, _ = await _plan(db, "OLD-PLAN", addon_price=Decimal("30.00"))
    plan, (period,) = await _plan(db, "TARGET-PLAN", addon_price=Decimal("60.00"))
    expires_at = datetime.now(timezone.utc) + timedelta(days=10, hours=1)
    user = await make_user(
        telegram_id=940000050 if mode == "renewal" else 940000051,
        subscription_status="active",
        current_plan_name=plan.name if mode == "renewal" else old_plan.name,
        subscription_expires_at=expires_at,
        device_addon_count=1,
        device_addon_expires_at=expires_at,
        active_discount_percent=10,
        active_discount_expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        active_discount_promo_code="SAVE10",
    )

    response = await _quote(client, user, plan, period, cabinet_auth, quantity=1)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["mode"] == mode
    assert payload["discount_percent"] == 10
    assert Decimal(payload["discount_amount"]) == Decimal("100.00")
    assert Decimal(payload["plan_price"]) == Decimal("900")
    assert Decimal(payload["explicit_addon_price"]) == Decimal("60")
    if mode == "renewal":
        assert Decimal(payload["auto_renew_addon_price"]) == Decimal("60")
        assert Decimal(payload["switch_addon_surcharge"]) == Decimal("0")
        assert Decimal(payload["total"]) == Decimal("1020")
    else:
        assert Decimal(payload["auto_renew_addon_price"]) == Decimal("0")
        assert Decimal(payload["switch_addon_surcharge"]) == Decimal("11")
        assert Decimal(payload["total"]) == Decimal("971")
