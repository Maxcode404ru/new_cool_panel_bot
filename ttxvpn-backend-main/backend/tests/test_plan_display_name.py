from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.api.v1 import plans
from app.api.v1.admin_plans import AdminPlanUpdate, update_admin_plan
from app.models import Plan, PlanPeriod
from app.services import user_service


@pytest.fixture(autouse=True)
def _no_maintenance(monkeypatch):
    async def _inactive(*args, **kwargs):
        return False

    monkeypatch.setattr("app.middleware.maintenance.is_maintenance_active", _inactive)


def _session(user) -> dict:
    return {"user_id": user.id, "telegram_id": user.telegram_id, "permissions": []}


async def _plan(db, name: str, **overrides) -> Plan:
    values = dict(
        name=name, short_name=name, price=Decimal("299.00"), duration_days=30,
        plan_type="periodic", name_ru=name, name_en=name, device_limit_default=3,
    )
    values.update(overrides)
    plan = Plan(**values)
    db.add(plan)
    await db.flush()
    db.add(PlanPeriod(plan_id=plan.id, duration_days=30, price=values["price"]))
    await db.commit()
    await db.refresh(plan)
    return plan


async def _subscriber(make_user, telegram_id: int, plan_name: str | None, **overrides):
    values = dict(
        telegram_id=telegram_id, current_plan_name=plan_name, subscription_status="active",
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=10),
    )
    values.update(overrides)
    return await make_user(**values)


# ─── GET /api/plans display_name ────────────────────────────────────────────

async def test_catalog_display_name_follows_language_and_fallback_order(db):
    await _plan(db, "STANDARD", name_ru="PLUS", name_en="PLUS EN")
    await _plan(db, "RU_ONLY", name_ru="Только RU", name_en=" ")
    await _plan(db, "EN_ONLY", name_ru="", name_en="English only")
    await _plan(db, "LEGACY", name_ru="", name_en="")

    ru = {item.name: item.display_name for item in await plans.get_plans(lang="ru", session=None, db=db)}
    en = {item.name: item.display_name for item in await plans.get_plans(lang="en", session=None, db=db)}
    default = {item.name: item.display_name for item in await plans.get_plans(lang=None, session=None, db=db)}

    assert ru == {"STANDARD": "PLUS", "RU_ONLY": "Только RU", "EN_ONLY": "English only", "LEGACY": "LEGACY"}
    assert en == {"STANDARD": "PLUS EN", "RU_ONLY": "Только RU", "EN_ONLY": "English only", "LEGACY": "LEGACY"}
    assert default == ru


async def test_catalog_display_name_uses_account_language_and_keeps_identity(db, make_user):
    plan = await _plan(db, "STANDARD", name_ru="PLUS", name_en="PLUS EN")
    user = await make_user(telegram_id=931000001, language_code="en")

    [item] = await plans.get_plans(lang=None, session=_session(user), db=db)
    [explicit] = await plans.get_plans(lang="ru", session=_session(user), db=db)

    assert item.display_name == "PLUS EN"
    assert explicit.display_name == "PLUS"
    assert (item.id, item.name, item.short_name, item.price) == (plan.id, "STANDARD", "STANDARD", Decimal("299.00"))


async def test_catalog_display_name_reflects_admin_rename_on_next_read(db):
    plan = await _plan(db, "STANDARD", name_ru="PLUS", name_en="PLUS EN")

    await update_admin_plan(plan.id, AdminPlanUpdate(name_ru="PLUS NEW", name_en="PLUS NEW EN"), db=db)

    [ru] = await plans.get_plans(lang="ru", session=None, db=db)
    [en] = await plans.get_plans(lang="en", session=None, db=db)
    assert (ru.name, ru.display_name) == ("PLUS NEW EN", "PLUS NEW")
    assert (en.name, en.display_name) == ("PLUS NEW EN", "PLUS NEW EN")
    assert (await db.get(Plan, plan.id)).name == "PLUS NEW EN"


async def test_catalog_display_name_respects_privilege_visibility(db, client, internal_auth, cabinet_auth, make_user):
    await _plan(db, "PUBLIC", name_ru="Публичный")
    await _plan(db, "HIDDEN", name_ru="Скрытый", privilege_ids=[999])
    user = await make_user(telegram_id=931000002)

    internal = await client.get("/api/plans?lang=ru", headers=internal_auth)
    cabinet = await client.get("/api/plans?lang=ru", headers=cabinet_auth(user))

    assert internal.status_code == cabinet.status_code == 200
    assert [(p["name"], p["display_name"]) for p in internal.json()] == [("PUBLIC", "Публичный")]
    assert [(p["name"], p["display_name"]) for p in cabinet.json()] == [("PUBLIC", "Публичный")]


# ─── current_plan_display_name ──────────────────────────────────────────────

async def test_cabinet_profile_and_subscription_expose_current_plan_display_name(
    db, client, cabinet_auth, make_user
):
    await _plan(db, "STANDARD", name_ru="PLUS", name_en="PLUS EN")
    user = await _subscriber(make_user, 931000010, "STANDARD", language_code="en")
    headers = cabinet_auth(user)

    me_default = (await client.get("/api/me", headers=headers)).json()
    me_ru = (await client.get("/api/me?lang=ru", headers=headers)).json()
    sub_default = (await client.get("/api/me/subscription", headers=headers)).json()
    sub_ru = (await client.get("/api/me/subscription?lang=ru", headers=headers)).json()
    invalid = await client.get("/api/me?lang=de", headers=headers)

    assert (me_default["current_plan_name"], me_default["current_plan_display_name"]) == ("STANDARD", "PLUS EN")
    assert me_ru["current_plan_display_name"] == "PLUS"
    assert (sub_default["current_plan_name"], sub_default["current_plan_display_name"]) == ("STANDARD", "PLUS EN")
    assert sub_ru["current_plan_display_name"] == "PLUS"
    assert invalid.status_code == 422


async def test_rename_of_assigned_archived_plan_updates_label_and_key_without_touching_subscription(
    db, client, cabinet_auth, internal_auth, make_user
):
    plan = await _plan(db, "STANDARD", name_ru="PLUS", name_en="PLUS EN", is_active=False, is_archived=True)
    expires_at = datetime.now(timezone.utc) + timedelta(days=10)
    user = await _subscriber(
        make_user, 931000011, "STANDARD", subscription_expires_at=expires_at, language_code="ru",
        device_addon_count=1, device_addon_expires_at=expires_at,
    )

    await update_admin_plan(plan.id, AdminPlanUpdate(name_ru="PLUS NEW"), db=db)

    me = (await client.get("/api/me", headers=cabinet_auth(user))).json()
    bot = (await client.get(f"/api/users/{user.telegram_id}", headers=internal_auth)).json()
    await db.refresh(user)

    assert me["current_plan_display_name"] == bot["current_plan_display_name"] == "PLUS NEW"
    assert me["current_plan_name"] == bot["current_plan_name"] == "PLUS EN"
    assert user.current_plan_name == "PLUS EN"
    assert user.subscription_expires_at == expires_at
    assert user.device_addon_count == 1
    assert (await user_service.get_current_plan(db, user)).id == plan.id


async def test_bot_user_display_name_uses_persisted_language(db, client, internal_auth, make_user):
    await _plan(db, "STANDARD", name_ru="PLUS", name_en="PLUS EN")
    en_user = await _subscriber(make_user, 931000012, "STANDARD", language_code="en")
    ru_user = await _subscriber(make_user, 931000013, "STANDARD", language_code="ru")

    en = await client.get(f"/api/users/{en_user.telegram_id}", headers=internal_auth)
    ru = await client.get(f"/api/users/{ru_user.telegram_id}", headers=internal_auth)
    registered = await client.post(
        "/api/users", headers=internal_auth, json={"telegram_id": en_user.telegram_id},
    )

    assert en.json()["current_plan_display_name"] == "PLUS EN"
    assert ru.json()["current_plan_display_name"] == "PLUS"
    assert registered.status_code == 200
    assert registered.json()["current_plan_display_name"] == "PLUS EN"


async def test_current_plan_display_name_is_null_without_resolvable_plan(db, client, cabinet_auth, internal_auth, make_user):
    no_plan = await make_user(telegram_id=931000020)
    missing = await _subscriber(make_user, 931000021, "DELETED")

    for user, stored in ((no_plan, None), (missing, "DELETED")):
        me = (await client.get("/api/me", headers=cabinet_auth(user))).json()
        sub = (await client.get("/api/me/subscription", headers=cabinet_auth(user))).json()
        bot = (await client.get(f"/api/users/{user.telegram_id}", headers=internal_auth)).json()
        assert me["current_plan_display_name"] is None
        assert sub["current_plan_display_name"] is None
        assert bot["current_plan_display_name"] is None
        assert me["current_plan_name"] == sub["current_plan_name"] == bot["current_plan_name"] == stored
