import pytest
from sqlalchemy import select

from app.models import Plan, User
from app.services import telegram_auth


async def _create_plan(client, headers, name_ru: str, name_en: str = ""):
    return await client.post(
        "/api/admin/plans",
        headers=headers,
        json={"plan_type": "periodic", "name_ru": name_ru, "name_en": name_en},
    )


async def _admin(client, make_user, cabinet_auth, monkeypatch):
    admin = await make_user(telegram_id=920710201)
    monkeypatch.setattr(telegram_auth, "is_admin_telegram_id", lambda value: value == admin.telegram_id)
    return cabinet_auth(admin)


@pytest.mark.asyncio
async def test_admin_plan_creation_derives_the_key_from_the_english_name(
    client, db, make_user, cabinet_auth, monkeypatch,
):
    headers = await _admin(client, make_user, cabinet_auth, monkeypatch)

    first = await _create_plan(client, headers, name_ru="Суточный", name_en="Daily")
    assert first.status_code == 201, first.text
    second = await _create_plan(client, headers, name_ru="Ночной", name_en="Nightly")
    assert second.status_code == 201, second.text

    keys = {
        row.id: row.name for row in (await db.scalars(select(Plan).order_by(Plan.id))).all()
    }
    assert [keys[first.json()["id"]], keys[second.json()["id"]]] == ["Daily", "Nightly"]


@pytest.mark.asyncio
async def test_admin_plan_creation_falls_back_to_the_russian_name(
    client, db, make_user, cabinet_auth, monkeypatch,
):
    headers = await _admin(client, make_user, cabinet_auth, monkeypatch)

    created = await _create_plan(client, headers, name_ru="Суточный", name_en="   ")
    assert created.status_code == 201, created.text

    plan = await db.scalar(select(Plan).where(Plan.id == created.json()["id"]))
    assert plan.name == "Суточный"


@pytest.mark.asyncio
async def test_admin_plan_creation_rejects_names_without_a_derivable_key(
    client, make_user, cabinet_auth, monkeypatch,
):
    headers = await _admin(client, make_user, cabinet_auth, monkeypatch)

    rejected = await _create_plan(client, headers, name_ru="   ", name_en="")
    assert rejected.status_code == 422
    assert rejected.json() == {"detail": "invalid_plan_name"}


@pytest.mark.asyncio
async def test_admin_plan_creation_rejects_a_duplicate_name(
    client, make_user, cabinet_auth, monkeypatch,
):
    headers = await _admin(client, make_user, cabinet_auth, monkeypatch)

    first = await _create_plan(client, headers, name_ru="Alpha", name_en="Alpha")
    assert first.status_code == 201, first.text

    duplicate = await _create_plan(client, headers, name_ru="Альфа", name_en="Alpha")
    assert duplicate.status_code == 409
    assert duplicate.json() == {"detail": "duplicate_plan_name"}

    different = await _create_plan(client, headers, name_ru="Beta", name_en="Beta")
    assert different.status_code == 201, different.text


@pytest.mark.asyncio
async def test_admin_plan_rename_updates_the_key_and_rebinds_subscribers(
    client, db, make_user, cabinet_auth, monkeypatch,
):
    headers = await _admin(client, make_user, cabinet_auth, monkeypatch)
    created = await _create_plan(client, headers, name_ru="Суточный", name_en="Daily")
    plan_id = created.json()["id"]
    subscriber = await make_user(
        telegram_id=920710202, current_plan_name="Daily", subscription_status="active",
    )
    outsider = await make_user(telegram_id=920710203, current_plan_name="Monthly")

    renamed = await client.patch(
        f"/api/admin/plans/{plan_id}", headers=headers, json={"name_en": "Nightly"},
    )
    assert renamed.status_code == 200, renamed.text

    plan = await db.scalar(select(Plan).where(Plan.id == plan_id))
    await db.refresh(subscriber)
    await db.refresh(outsider)
    assert plan.name == "Nightly"
    assert subscriber.current_plan_name == "Nightly"
    assert outsider.current_plan_name == "Monthly"


@pytest.mark.asyncio
async def test_admin_plan_rename_falls_back_to_the_russian_name_when_cleared(
    client, db, make_user, cabinet_auth, monkeypatch,
):
    headers = await _admin(client, make_user, cabinet_auth, monkeypatch)
    created = await _create_plan(client, headers, name_ru="Суточный", name_en="Daily")
    plan_id = created.json()["id"]
    subscriber = await make_user(telegram_id=920710204, current_plan_name="Daily")

    renamed = await client.patch(
        f"/api/admin/plans/{plan_id}", headers=headers, json={"name_en": ""},
    )
    assert renamed.status_code == 200, renamed.text

    plan = await db.scalar(select(Plan).where(Plan.id == plan_id))
    await db.refresh(subscriber)
    assert plan.name == "Суточный"
    assert subscriber.current_plan_name == "Суточный"


@pytest.mark.asyncio
async def test_admin_plan_rename_keeps_the_english_key_when_only_russian_changes(
    client, db, make_user, cabinet_auth, monkeypatch,
):
    headers = await _admin(client, make_user, cabinet_auth, monkeypatch)
    created = await _create_plan(client, headers, name_ru="Суточный", name_en="Daily")
    plan_id = created.json()["id"]
    subscriber = await make_user(telegram_id=920710205, current_plan_name="Daily")

    patched = await client.patch(
        f"/api/admin/plans/{plan_id}", headers=headers, json={"name_ru": "Суточный PRO"},
    )
    assert patched.status_code == 200, patched.text

    plan = await db.scalar(select(Plan).where(Plan.id == plan_id))
    await db.refresh(subscriber)
    assert plan.name == "Daily"
    assert subscriber.current_plan_name == "Daily"


@pytest.mark.asyncio
async def test_admin_plan_rename_rejects_a_key_taken_by_another_plan(
    client, db, make_user, cabinet_auth, monkeypatch,
):
    headers = await _admin(client, make_user, cabinet_auth, monkeypatch)
    first = await _create_plan(client, headers, name_ru="Первый", name_en="Daily")
    second = await _create_plan(client, headers, name_ru="Второй", name_en="Nightly")

    collision = await client.patch(
        f"/api/admin/plans/{second.json()['id']}", headers=headers, json={"name_en": "Daily"},
    )
    assert collision.status_code == 409
    assert collision.json() == {"detail": "duplicate_plan_name"}

    plan = await db.scalar(select(Plan).where(Plan.id == second.json()["id"]))
    assert plan.name == "Nightly"


@pytest.mark.asyncio
async def test_admin_plan_update_rejects_explicit_null_names(
    client, make_user, cabinet_auth, monkeypatch,
):
    headers = await _admin(client, make_user, cabinet_auth, monkeypatch)
    created = await _create_plan(client, headers, name_ru="Суточный", name_en="Daily")

    rejected = await client.patch(
        f"/api/admin/plans/{created.json()['id']}", headers=headers, json={"name_ru": None},
    )
    assert rejected.status_code == 422
    assert rejected.json() == {"detail": "invalid_plan_name"}
