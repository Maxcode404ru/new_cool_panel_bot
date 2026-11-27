from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.api.v1 import plans
from app.models import (
    Plan,
    PlanPeriod,
    Privilege,
    PrivilegePlanDiscount,
    TelegramCommunityDiscountSettings,
    TelegramCommunityMembership,
)

CHAT_ID = "-100123456789"


def _session(user) -> dict:
    return {"user_id": user.id, "telegram_id": user.telegram_id, "permissions": []}


async def _plan(db, name: str, period_days: tuple[int, ...] = (30,)) -> Plan:
    plan = Plan(
        name=name, short_name=name, price=Decimal("1000.00"), duration_days=period_days[0],
        plan_type="periodic", name_ru=name, name_en=name, device_limit_default=3,
    )
    db.add(plan)
    await db.flush()
    for days in period_days:
        db.add(PlanPeriod(plan_id=plan.id, duration_days=days, price=Decimal("1000.00")))
    await db.commit()
    await db.refresh(plan, ["periods"])
    return plan


async def _community_offer(db, plan_ids: list[int], percent: int = 3) -> None:
    db.add(TelegramCommunityDiscountSettings(
        id=1, enabled=True, chat_id=CHAT_ID, chat_title_override="Community",
        resolved_chat_title="Community", join_url_override="https://t.me/community",
        resolved_join_url="https://t.me/community", discount_percent=percent, plan_ids=plan_ids,
        benefits={"discount_enabled": True, "free_subscription": None},
    ))
    await db.commit()


async def _member(db, make_user, telegram_id: int, **overrides):
    user = await make_user(telegram_id=telegram_id, **overrides)
    db.add(TelegramCommunityMembership(
        user_id=user.id, chat_id=CHAT_ID, is_member=True, verified_at=datetime.now(timezone.utc),
    ))
    await db.commit()
    return user


def _promo(percent: int, *, plan_id: int | None = None, expires_in: timedelta | None = timedelta(days=1)) -> dict:
    return dict(
        active_discount_percent=percent, active_discount_plan_id=plan_id,
        active_discount_expires_at=datetime.now(timezone.utc) + expires_in if expires_in is not None else None,
        active_discount_promo_code=f"PROMO{percent}",
    )


async def _catalog(db, user=None) -> dict:
    session = _session(user) if user is not None else None
    return {item.name: item for item in await plans.get_plans(lang="ru", session=session, db=db)}


def _percents(item) -> tuple:
    return item.discount_percent, [period.discount_percent for period in item.periods]


async def test_best_promo_percent_replaces_smaller_community_percent(db, make_user):
    plan = await _plan(db, "PRO")
    await _community_offer(db, [plan.id])
    big = await _member(db, make_user, 933000001, **_promo(30))
    small = await _member(db, make_user, 933000002, **_promo(10))

    big_item = (await _catalog(db, big))["PRO"]
    small_item = (await _catalog(db, small))["PRO"]

    assert _percents(big_item) == (30, [30])
    assert (big_item.price, big_item.periods[0].price) == (Decimal("700"), Decimal("700"))
    assert _percents(small_item) == (10, [10])
    assert small_item.price == Decimal("900")


async def test_community_percent_applies_only_to_configured_plans(db, make_user):
    covered = await _plan(db, "COVERED")
    other = await _plan(db, "OTHER")
    await _community_offer(db, [covered.id])
    user = await _member(db, make_user, 933000011)

    catalog = await _catalog(db, user)

    assert _percents(catalog["COVERED"]) == (3, [3])
    assert catalog["COVERED"].price == Decimal("970")
    assert _percents(catalog["OTHER"]) == (None, [None])
    assert catalog["OTHER"].price == Decimal("1000.00")
    assert other.id != covered.id


async def test_expired_or_plan_restricted_promo_falls_back_to_next_source(db, make_user):
    covered = await _plan(db, "COVERED")
    restricted_to = await _plan(db, "TARGET")
    await _community_offer(db, [covered.id, restricted_to.id])
    expired = await _member(db, make_user, 933000021, **_promo(30, expires_in=timedelta(hours=-1)))
    restricted = await _member(db, make_user, 933000022, **_promo(30, plan_id=restricted_to.id))

    expired_catalog = await _catalog(db, expired)
    restricted_catalog = await _catalog(db, restricted)

    assert _percents(expired_catalog["COVERED"]) == (3, [3])
    assert _percents(restricted_catalog["COVERED"]) == (3, [3])
    assert _percents(restricted_catalog["TARGET"]) == (30, [30])


async def test_period_specific_privilege_discount_marks_only_that_period(db, make_user):
    plan = await _plan(db, "PRO", period_days=(30, 90))
    privilege = Privilege(name="Gold", is_default=False)
    db.add(privilege)
    await db.flush()
    long_period = next(period for period in plan.periods if period.duration_days == 90)
    db.add(PrivilegePlanDiscount(
        privilege_id=privilege.id, plan_id=plan.id, discount_percent=15, period_ids=[long_period.id],
    ))
    await db.commit()
    user = await make_user(telegram_id=933000031, privilege_id=privilege.id)

    item = (await _catalog(db, user))["PRO"]
    by_days = {period.duration_days: (period.discount_percent, period.price) for period in item.periods}

    assert (item.discount_percent, item.price) == (15, Decimal("850"))
    assert by_days == {30: (None, Decimal("1000.00")), 90: (15, Decimal("850"))}


async def test_anonymous_and_internal_catalog_has_no_discount_percent(db, client, internal_auth, make_user):
    plan = await _plan(db, "PRO")
    await _community_offer(db, [plan.id])
    await _member(db, make_user, 933000041, **_promo(30))

    [item] = await plans.get_plans(lang="ru", session=None, db=db)
    response = await client.get("/api/plans", headers=internal_auth)

    assert _percents(item) == (None, [None])
    assert item.price == Decimal("1000.00")
    [payload] = response.json()
    assert payload["discount_percent"] is None
    assert [period["discount_percent"] for period in payload["periods"]] == [None]


async def test_internal_personal_catalog_matches_cabinet_prices_language_and_visibility(
    db, client, internal_auth, cabinet_auth, make_user
):
    privilege = Privilege(name="Catalog member", is_default=False)
    other_privilege = Privilege(name="Other catalog member", is_default=False)
    db.add_all([privilege, other_privilege])
    await db.commit()
    public = await _plan(db, "PUBLIC")
    restricted = await _plan(db, "RESTRICTED")
    hidden = await _plan(db, "HIDDEN")
    archived = await _plan(db, "ARCHIVED")
    inactive = await _plan(db, "INACTIVE")
    public.name_ru, public.name_en = "Публичный", "Public"
    restricted.privilege_ids = [privilege.id]
    hidden.privilege_ids = [other_privilege.id]
    archived.is_archived = True
    inactive.is_active = False
    await db.commit()
    user = await make_user(
        telegram_id=933000051, privilege_id=privilege.id, language_code="en", **_promo(30)
    )

    internal = await client.get(
        "/api/plans", params={"telegram_id": user.telegram_id}, headers=internal_auth
    )
    cabinet = await client.get("/api/plans", headers=cabinet_auth(user))
    generic = await client.get("/api/plans", headers=internal_auth)

    assert internal.status_code == cabinet.status_code == generic.status_code == 200
    assert internal.json() == cabinet.json()
    catalog = {item["name"]: item for item in internal.json()}
    assert set(catalog) == {"PUBLIC", "RESTRICTED"}
    assert catalog["PUBLIC"]["display_name"] == "Public"
    for item in catalog.values():
        assert Decimal(item["price"]) == Decimal("700")
        assert item["discount_percent"] == 30
        assert Decimal(item["periods"][0]["price"]) == Decimal("700")
        assert item["periods"][0]["discount_percent"] == 30
        assert "white_lists_enabled" not in item
    [generic_plan] = generic.json()
    assert generic_plan["name"] == "PUBLIC"
    assert Decimal(generic_plan["price"]) == Decimal("1000")
    assert generic_plan["discount_percent"] is None


async def test_cabinet_cannot_select_another_catalog_user(client, cabinet_auth, make_user):
    user = await make_user(telegram_id=933000052)
    other = await make_user(telegram_id=933000053, **_promo(30))
    response = await client.get(
        "/api/plans", params={"telegram_id": other.telegram_id}, headers=cabinet_auth(user)
    )
    assert response.status_code == 403


@pytest.mark.parametrize("headers", [{}, {"X-Internal-Key": "wrong-key"}])
async def test_personal_catalog_requires_authentication(client, headers):
    response = await client.get("/api/plans", params={"telegram_id": 933000054}, headers=headers)
    assert response.status_code == 403


async def test_internal_personal_catalog_unknown_user(client, internal_auth):
    response = await client.get("/api/plans", params={"telegram_id": 933000055}, headers=internal_auth)
    assert response.status_code == 404


@pytest.mark.parametrize("telegram_id", [0, -1, "invalid"])
async def test_internal_personal_catalog_rejects_invalid_id(client, internal_auth, telegram_id):
    response = await client.get("/api/plans", params={"telegram_id": telegram_id}, headers=internal_auth)
    assert response.status_code == 422
