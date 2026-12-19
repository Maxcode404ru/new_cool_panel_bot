from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app.models import Plan, User
from app.models.remnawave_sync_stage import RemnawavePanelUserStage, RemnawaveSyncRun
from app.services import remnawave
from app.services.user import moderation, provisioning
from app.tasks import remnawave_sync


def _patch_calls(monkeypatch) -> list[dict]:
    calls: list[dict] = []

    async def _update_user(**kwargs):
        calls.append(kwargs)
        return {"id": kwargs["remnawave_id"], "status": kwargs.get("status", "ACTIVE")}

    monkeypatch.setattr(remnawave, "update_user", _update_user)
    return calls


async def _stage_panel_users(db, users: list[dict]):
    run_id = uuid4()
    db.add(RemnawaveSyncRun(id=run_id))
    await db.flush()
    db.add_all([
        RemnawavePanelUserStage(
            run_id=run_id,
            remnawave_user_id=user["id"],
            payload=user,
        )
        for user in users
    ])
    await db.commit()
    return run_id


async def test_ban_disables_the_panel_profile(db, make_user, monkeypatch):
    calls = _patch_calls(monkeypatch)
    monkeypatch.setattr(moderation.remnawave, "update_user", remnawave.update_user)
    user = await make_user(telegram_id=800100001, remnawave_numeric_id=4242)

    await moderation.ban_user(db, user, reason="abuse")

    assert calls == [{"remnawave_id": 4242, "status": "DISABLED", "active_internal_squads": []}]
    assert user.is_banned is True


async def test_unban_re_enables_the_panel_profile(db, make_user, monkeypatch):
    calls = _patch_calls(monkeypatch)
    monkeypatch.setattr(moderation.remnawave, "update_user", remnawave.update_user)
    user = await make_user(
        telegram_id=800100002, remnawave_numeric_id=4243, is_banned=True,
        subscription_status="active",
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=30),
    )

    await moderation.unban_user(db, user)

    assert calls == [{"remnawave_id": 4243, "status": "ACTIVE", "active_internal_squads": None}]
    assert user.is_banned is False


async def test_unban_keeps_planless_default_profile_disabled(db, make_user, monkeypatch):
    calls = _patch_calls(monkeypatch)
    monkeypatch.setattr(moderation.remnawave, "update_user", remnawave.update_user)
    user = await make_user(telegram_id=800100013, remnawave_numeric_id=4246, is_banned=True)

    await moderation.unban_user(db, user)

    assert calls == [{"remnawave_id": 4246, "status": "DISABLED", "active_internal_squads": None}]
    assert user.is_banned is False


async def test_unban_restores_the_current_plan_squads(db, make_user, monkeypatch):
    calls = _patch_calls(monkeypatch)
    monkeypatch.setattr(moderation.remnawave, "update_user", remnawave.update_user)
    db.add(Plan(
        name="squads", short_name="squads", price=300, duration_days=30, plan_type="periodic",
        name_ru="Squads", name_en="Squads", device_limit_default=3, squad_ids=["sq-a", "sq-b"],
    ))
    await db.commit()
    user = await make_user(
        telegram_id=800100012, remnawave_numeric_id=4245, is_banned=True, current_plan_name="squads",
    )

    await moderation.unban_user(db, user)

    assert calls == [{"remnawave_id": 4245, "status": "ACTIVE", "active_internal_squads": ["sq-a", "sq-b"]}]


async def test_ban_survives_an_unreachable_panel(db, make_user, monkeypatch):
    async def _unavailable(**kwargs):
        raise remnawave.RemnawaveUnavailable("panel down")

    monkeypatch.setattr(moderation.remnawave, "update_user", _unavailable)
    user = await make_user(telegram_id=800100003, remnawave_numeric_id=4244)

    await moderation.ban_user(db, user, reason="abuse")

    await db.refresh(user)
    assert user.is_banned is True


async def test_a_user_without_a_panel_profile_is_banned_without_any_call(
    db, make_user, monkeypatch
):
    calls = _patch_calls(monkeypatch)
    monkeypatch.setattr(moderation.remnawave, "update_user", remnawave.update_user)
    user = await make_user(telegram_id=800100004, remnawave_numeric_id=None)

    await moderation.ban_user(db, user, reason="abuse")

    assert calls == []
    assert user.is_banned is True


async def test_provisioning_keeps_a_banned_user_disabled(db, make_user, monkeypatch):
    calls = _patch_calls(monkeypatch)
    monkeypatch.setattr(provisioning.remnawave, "update_user", remnawave.update_user)

    plan = Plan(
        name="pro", short_name="pro", price=300, duration_days=30, plan_type="periodic",
        name_ru="Pro", name_en="Pro", device_limit_default=3, squad_ids=["sq-pro"],
    )
    db.add(plan)
    await db.commit()
    await db.refresh(plan)

    banned = await make_user(telegram_id=800100005, remnawave_numeric_id=5001, is_banned=True)
    active = await make_user(telegram_id=800100006, remnawave_numeric_id=5002)
    expire_at = datetime.now(timezone.utc) + timedelta(days=30)

    await provisioning.provision_remnawave(db, banned, expire_at=expire_at, plan=plan)
    await provisioning.provision_remnawave(db, active, expire_at=expire_at, plan=plan)

    statuses = {call["remnawave_id"]: call["status"] for call in calls}
    assert statuses[5001] == "DISABLED"
    assert statuses[5002] == "ACTIVE"
    squads = {call["remnawave_id"]: call["active_internal_squads"] for call in calls}
    assert squads == {5001: [], 5002: ["sq-pro"]}


async def test_hourly_sync_disables_a_banned_profile_still_active_on_the_panel(
    db, make_user, monkeypatch
):
    calls = _patch_calls(monkeypatch)
    monkeypatch.setattr(remnawave_sync.remnawave, "update_user", remnawave.update_user)

    drifted = await make_user(telegram_id=800100007, remnawave_numeric_id=6001, is_banned=True)
    already_disabled = await make_user(telegram_id=800100008, remnawave_numeric_id=6002, is_banned=True)
    not_banned = await make_user(telegram_id=800100009, remnawave_numeric_id=6003)

    squads_left = await make_user(telegram_id=800100011, remnawave_numeric_id=6004, is_banned=True)

    rw_by_id = {
        6001: {"id": 6001, "status": "ACTIVE"},
        6002: {"id": 6002, "status": "DISABLED", "activeInternalSquads": []},
        6003: {"id": 6003, "status": "ACTIVE"},
        6004: {"id": 6004, "status": "DISABLED", "activeInternalSquads": [{"uuid": "sq-pro", "name": "Pro"}]},
    }

    run_id = await _stage_panel_users(db, list(rw_by_id.values()))
    fixed = await remnawave_sync._enforce_ban_status(db, run_id)

    assert fixed == 2
    assert sorted(calls, key=lambda call: call["remnawave_id"]) == [
        {"remnawave_id": 6001, "status": "DISABLED", "active_internal_squads": []},
        {"remnawave_id": 6004, "status": "DISABLED", "active_internal_squads": []},
    ]


async def test_hourly_sync_never_pushes_active(db, make_user, monkeypatch):
    calls = _patch_calls(monkeypatch)
    monkeypatch.setattr(remnawave_sync.remnawave, "update_user", remnawave.update_user)

    await make_user(telegram_id=800100010, remnawave_numeric_id=7001)

    run_id = await _stage_panel_users(db, [{"id": 7001, "status": "DISABLED"}])
    fixed = await remnawave_sync._enforce_ban_status(db, run_id)

    assert fixed == 0
    assert calls == []
