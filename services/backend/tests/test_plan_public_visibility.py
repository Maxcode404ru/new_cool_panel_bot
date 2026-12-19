from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.models import Plan, PlanPeriod, Privilege


@pytest.fixture(autouse=True)
def _no_maintenance(monkeypatch):
    async def _inactive(*args, **kwargs):
        return False

    monkeypatch.setattr("app.middleware.maintenance.is_maintenance_active", _inactive)


async def _plan(db, name: str, **overrides) -> Plan:
    values = dict(
        name=name,
        short_name=name,
        price=Decimal("299.00"),
        duration_days=30,
        plan_type="periodic",
        name_ru=name,
        name_en=name,
        device_limit_default=3,
    )
    values.update(overrides)
    plan = Plan(**values)
    db.add(plan)
    await db.flush()
    db.add(PlanPeriod(plan_id=plan.id, duration_days=30, price=values["price"]))
    await db.commit()
    await db.refresh(plan)
    return plan


async def test_plan_catalog_exposes_is_public_and_keeps_privilege_filtering(
    db, client, internal_auth, cabinet_auth, make_user
):
    privilege = Privilege(name="Catalog member", is_default=False)
    db.add(privilege)
    await db.commit()
    await _plan(db, "PUBLIC")
    await _plan(db, "RESTRICTED", privilege_ids=[privilege.id])
    member = await make_user(telegram_id=934000001, privilege_id=privilege.id)

    internal = await client.get("/api/plans", headers=internal_auth)
    cabinet = await client.get("/api/plans", headers=cabinet_auth(member))

    assert internal.status_code == cabinet.status_code == 200
    assert [(item["name"], item["is_public"]) for item in internal.json()] == [("PUBLIC", True)]
    assert {(item["name"], item["is_public"]) for item in cabinet.json()} == {
        ("PUBLIC", True),
        ("RESTRICTED", False),
    }
    assert all("privilege_ids" not in item for item in cabinet.json())


async def test_archived_plan_catalog_is_scoped_to_its_owner_and_grace(
    db, client, internal_auth, cabinet_auth, make_user
):
    now = datetime.now(timezone.utc)
    await _plan(db, "LEGACY", is_archived=True)
    await _plan(db, "CURRENT")
    owner = await make_user(
        telegram_id=934000002,
        current_plan_name="LEGACY",
        subscription_status="expired",
        subscription_expires_at=now - timedelta(days=29),
    )
    other = await make_user(
        telegram_id=934000003,
        current_plan_name="CURRENT",
        subscription_status="active",
        subscription_expires_at=now + timedelta(days=30),
    )

    internal = await client.get("/api/plans", headers=internal_auth)
    owner_cabinet = await client.get("/api/plans", headers=cabinet_auth(owner))
    other_cabinet = await client.get("/api/plans", headers=cabinet_auth(other))

    assert [item["name"] for item in internal.json()] == ["CURRENT"]
    assert {item["name"] for item in owner_cabinet.json()} == {"CURRENT", "LEGACY"}
    assert [item["name"] for item in other_cabinet.json()] == ["CURRENT"]
    assert next(item for item in owner_cabinet.json() if item["name"] == "LEGACY")["is_public"] is False


async def test_archived_plan_internal_bot_catalog_is_scoped_to_owner(
    db, client, internal_auth, make_user
):
    now = datetime.now(timezone.utc)
    await _plan(db, "LEGACY", is_archived=True)
    await _plan(db, "CURRENT")
    owner = await make_user(
        telegram_id=934000008,
        current_plan_name="LEGACY",
        subscription_status="expired",
        subscription_expires_at=now - timedelta(days=10),
    )
    other = await make_user(
        telegram_id=934000009,
        current_plan_name="CURRENT",
        subscription_status="active",
        subscription_expires_at=now + timedelta(days=30),
    )

    owner_response = await client.get(
        "/api/plans", params={"telegram_id": owner.telegram_id}, headers=internal_auth
    )
    other_response = await client.get(
        "/api/plans", params={"telegram_id": other.telegram_id}, headers=internal_auth
    )

    assert {item["name"] for item in owner_response.json()} == {"CURRENT", "LEGACY"}
    assert [item["name"] for item in other_response.json()] == ["CURRENT"]


async def test_archived_plan_catalog_hides_at_exactly_30_days(
    db, client, cabinet_auth, make_user
):
    await _plan(db, "LEGACY", is_archived=True)
    owner = await make_user(
        telegram_id=934000004,
        current_plan_name="LEGACY",
        subscription_status="expired",
        subscription_expires_at=datetime.now(timezone.utc) - timedelta(days=30),
    )

    response = await client.get("/api/plans", headers=cabinet_auth(owner))

    assert [item["name"] for item in response.json()] == []


async def test_archived_privilege_plan_catalog_requires_the_owner_privilege(
    db, client, internal_auth, cabinet_auth, make_user
):
    now = datetime.now(timezone.utc)
    vip = Privilege(name="Catalog VIP", is_default=False)
    basic = Privilege(name="Catalog Basic", is_default=False)
    db.add_all([vip, basic])
    await db.commit()
    await db.refresh(vip)
    await db.refresh(basic)
    await _plan(db, "VIP-LEGACY", is_archived=True, privilege_ids=[vip.id])
    await _plan(db, "CURRENT")
    eligible_owner = await make_user(
        telegram_id=934000005,
        privilege_id=vip.id,
        current_plan_name="VIP-LEGACY",
        subscription_status="expired",
        subscription_expires_at=now - timedelta(days=5),
    )
    ineligible_owner = await make_user(
        telegram_id=934000006,
        privilege_id=basic.id,
        current_plan_name="VIP-LEGACY",
        subscription_status="expired",
        subscription_expires_at=now - timedelta(days=5),
    )
    privileged_other = await make_user(
        telegram_id=934000007,
        privilege_id=vip.id,
        current_plan_name="CURRENT",
        subscription_status="active",
        subscription_expires_at=now + timedelta(days=30),
    )

    internal = await client.get("/api/plans", headers=internal_auth)
    eligible = await client.get("/api/plans", headers=cabinet_auth(eligible_owner))
    ineligible = await client.get("/api/plans", headers=cabinet_auth(ineligible_owner))
    other = await client.get("/api/plans", headers=cabinet_auth(privileged_other))

    assert [item["name"] for item in internal.json()] == ["CURRENT"]
    assert {item["name"] for item in eligible.json()} == {"CURRENT", "VIP-LEGACY"}
    assert [item["name"] for item in ineligible.json()] == ["CURRENT"]
    assert [item["name"] for item in other.json()] == ["CURRENT"]
