import pytest
from fastapi import HTTPException

from app.api.v1 import me_subscription as me
from app.models import DeviceAlias
from app.services import remnawave


async def test_delete_device_treats_remnawave_a204_as_idempotent_success(db, make_user, monkeypatch):
    user = await make_user(telegram_id=402256970, remnawave_numeric_id=12345)
    db.add(DeviceAlias(user_id=user.id, hwid="545860FDC388B29E", alias="phone"))
    await db.commit()

    async def already_absent(*_args, **_kwargs):
        raise remnawave.RemnawaveDeviceNotFound("404/A204")

    async def resolve_user(*_args, **_kwargs):
        return user

    monkeypatch.setattr(me, "_get_session_user", resolve_user)
    monkeypatch.setattr(me.remnawave, "delete_user_hwid_device", already_absent)

    response = await me.delete_me_device("545860FDC388B29E", {}, db)

    assert response.status_code == 204
    assert response.headers["x-device-status"] == "already_absent"
    assert await db.scalar(
        DeviceAlias.__table__.select().where(DeviceAlias.user_id == user.id)
    ) is None


async def test_delete_device_keeps_gateway_error_for_unknown_remnawave_failure(db, make_user, monkeypatch):
    user = await make_user(telegram_id=402256971, remnawave_numeric_id=12346)

    async def failed_delete(*_args, **_kwargs):
        raise remnawave.RemnawaveError("500 provider failure")

    async def resolve_user(*_args, **_kwargs):
        return user

    monkeypatch.setattr(me, "_get_session_user", resolve_user)
    monkeypatch.setattr(me.remnawave, "delete_user_hwid_device", failed_delete)

    with pytest.raises(HTTPException) as exc_info:
        await me.delete_me_device("64594410E41BC5F0", {}, db)

    assert exc_info.value.status_code == 502
