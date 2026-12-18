from datetime import datetime, timedelta, timezone

from app.api.v1.admin_settings import (
    AdminMaintenanceSettingsUpdate,
    update_admin_maintenance_settings,
)
from app.api.v1.maintenance import get_maintenance_status
from app.models import AdminMaintenanceSettings
from app.services.health import health
from app.services.maintenance import get_public_maintenance_status


async def test_manual_maintenance_status_expires_and_localizes_message(db, make_user):
    user = await make_user(telegram_id=801003)
    output = await update_admin_maintenance_settings(
        AdminMaintenanceSettingsUpdate(
            mode="manual",
            enabled=True,
            message_ru="Скоро вернёмся",
            message_en="Back soon",
            ends_at=datetime.now(timezone.utc) + timedelta(hours=1),
        ),
        db=db,
        session={"user_id": user.id},
    )
    assert output.mode == "manual"
    public = await get_maintenance_status(db=db, lang="ru")
    assert public.active is True
    assert public.message == "Скоро вернёмся"

    row = await db.get(AdminMaintenanceSettings, 1)
    row.ends_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    await db.commit()
    await db.refresh(row)
    assert (await get_public_maintenance_status(db)).active is False


async def test_automatic_maintenance_follows_remnawave_availability(db, make_user, monkeypatch):
    user = await make_user(telegram_id=801012)
    await update_admin_maintenance_settings(
        AdminMaintenanceSettingsUpdate(mode="automatic", enabled=True),
        db=db,
        session={"user_id": user.id},
    )

    monkeypatch.setattr(health, "remnawave_online", False)
    assert (await get_public_maintenance_status(db)).active is True

    monkeypatch.setattr(health, "remnawave_online", True)
    assert (await get_public_maintenance_status(db)).active is False
