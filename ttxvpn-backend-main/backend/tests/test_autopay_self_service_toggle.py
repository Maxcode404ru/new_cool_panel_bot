from app.api.v1.me import CabinetSettingsUpdate, get_me, update_me_settings


def _session(user) -> dict:
    return {"user_id": user.id, "telegram_id": user.telegram_id, "permissions": []}


async def test_autopay_defaults_to_enabled(make_user):
    user = await make_user()
    assert user.autopay_enabled is True


async def test_get_me_exposes_autopay_state(db, make_user):
    user = await make_user()
    profile = await get_me(session=_session(user), db=db)
    assert profile.autopay_enabled is True


async def test_settings_patch_can_disable_autopay(db, make_user):
    user = await make_user()

    out = await update_me_settings(
        CabinetSettingsUpdate(notifications_muted=False, autopay_enabled=False),
        session=_session(user), db=db,
    )
    assert out.autopay_enabled is False

    await db.refresh(user)
    assert user.autopay_enabled is False


async def test_settings_patch_omitting_autopay_leaves_it_unchanged(db, make_user):
    user = await make_user()
    assert user.autopay_enabled is True

    out = await update_me_settings(
        CabinetSettingsUpdate(notifications_muted=True), session=_session(user), db=db,
    )
    assert out.autopay_enabled is True
    assert out.notifications_muted is True
