from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.models import Plan
from app.services import remnawave
from app.services.user.pricing import plan_purchasable_by_user
from app.tasks import expired_plan_removal


def _ago(days: float) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=days)


class _PanelState(dict):
    def __init__(self) -> None:
        super().__init__()
        self.statuses: dict[int, str] = {}
        self.squads: dict[int, list[str]] = {}


@pytest.fixture
def panel_expiries(monkeypatch) -> _PanelState:
    state = _PanelState()

    async def _get_user(remnawave_id):
        expires_at = state.get(remnawave_id, _ago(31))
        return {
            "id": remnawave_id,
            "status": state.statuses.get(remnawave_id, "EXPIRED"),
            "expireAt": expires_at.isoformat(),
            "activeInternalSquads": state.squads.get(remnawave_id, []),
        }

    monkeypatch.setattr(expired_plan_removal.remnawave, "get_user_by_id", _get_user)
    return state


@pytest.fixture
def calls(monkeypatch, panel_expiries) -> list[dict]:
    recorded: list[dict] = []

    async def _update_user(**kwargs):
        recorded.append(kwargs)
        return {"id": kwargs["remnawave_id"], "status": "EXPIRED"}

    async def _disable_user(remnawave_id):
        recorded.append({"remnawave_id": remnawave_id, "action": "disable"})
        return {"id": remnawave_id, "status": "DISABLED"}

    monkeypatch.setattr(expired_plan_removal.remnawave, "update_user", _update_user)
    monkeypatch.setattr(expired_plan_removal.remnawave, "disable_user", _disable_user)
    return recorded


async def test_plan_is_removed_after_30_days_without_a_subscription(
    db, make_user, calls, panel_expiries
):
    future = datetime.now(timezone.utc) + timedelta(days=30)
    panel_expiries[9002] = future
    panel_expiries[9003] = future
    old = await make_user(
        telegram_id=810100001, remnawave_numeric_id=9001, subscription_status="expired",
        subscription_expires_at=_ago(31), current_plan_name="pro", current_plan_period_id=None,
        device_addon_count=2, device_addon_expires_at=_ago(31),
    )
    recent = await make_user(
        telegram_id=810100002, remnawave_numeric_id=9002, subscription_status="expired",
        subscription_expires_at=_ago(29), current_plan_name="pro",
    )
    active = await make_user(
        telegram_id=810100003, remnawave_numeric_id=9003, subscription_status="active",
        subscription_expires_at=_ago(40), current_plan_name="pro",
    )
    no_profile = await make_user(
        telegram_id=810100004, remnawave_numeric_id=None, subscription_status="expired",
        subscription_expires_at=_ago(60), current_plan_name="pro",
    )

    assert await expired_plan_removal.remove_long_expired_plans(db) == 2

    assert calls == [
        {"remnawave_id": 9001, "action": "disable"},
    ]
    for user in (old, recent, active, no_profile):
        await db.refresh(user)
    assert old.current_plan_name is None and old.current_plan_period_id is None
    assert old.device_addon_count == 0 and old.device_addon_expires_at is None
    assert old.subscription_status == "expired" and old.subscription_expires_at is not None
    assert no_profile.current_plan_name is None
    assert recent.current_plan_name == "pro"
    assert active.current_plan_name == "pro"
    assert await expired_plan_removal.remove_long_expired_plans(db) == 0


async def test_exact_30_day_panel_boundary_removes_the_plan(
    db, make_user, calls, panel_expiries
):
    now = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
    panel_expiries[9040] = now - timedelta(days=30)
    user = await make_user(
        telegram_id=810100040, remnawave_numeric_id=9040, subscription_status="expired",
        subscription_expires_at=now - timedelta(days=30), current_plan_name="pro",
    )

    assert await expired_plan_removal.remove_long_expired_plans(db, now=now) == 1

    await db.refresh(user)
    assert user.current_plan_name is None


async def test_a_newer_remnawave_expiry_vetoes_removal(db, make_user, monkeypatch):
    user = await make_user(
        telegram_id=810100030, remnawave_numeric_id=9030, subscription_status="expired",
        subscription_expires_at=_ago(45), current_plan_name="pro",
    )

    async def _get_user(remnawave_id):
        return {
            "id": remnawave_id,
            "status": "EXPIRED",
            "expireAt": (datetime.now(timezone.utc) + timedelta(days=10)).isoformat(),
        }

    async def _unexpected_update(**kwargs):
        raise AssertionError("a newer Remnawave expiry must veto the removal")

    monkeypatch.setattr(expired_plan_removal.remnawave, "get_user_by_id", _get_user)
    monkeypatch.setattr(expired_plan_removal.remnawave, "update_user", _unexpected_update)

    assert await expired_plan_removal.remove_long_expired_plans(db) == 0

    await db.refresh(user)
    assert user.current_plan_name == "pro"


async def test_panel_expiry_read_failure_defers_removal(db, make_user, monkeypatch):
    user = await make_user(
        telegram_id=810100031, remnawave_numeric_id=9031, subscription_status="expired",
        subscription_expires_at=_ago(45), current_plan_name="pro",
    )

    async def _unavailable(remnawave_id):
        raise remnawave.RemnawaveUnavailable("panel down")

    async def _unexpected_update(**kwargs):
        raise AssertionError("removal must wait for a readable Remnawave expiry")

    monkeypatch.setattr(expired_plan_removal.remnawave, "get_user_by_id", _unavailable)
    monkeypatch.setattr(expired_plan_removal.remnawave, "update_user", _unexpected_update)

    assert await expired_plan_removal.remove_long_expired_plans(db) == 0

    await db.refresh(user)
    assert user.current_plan_name == "pro"


async def test_panel_outage_stops_the_run_after_the_first_profile(
    db, make_user, monkeypatch
):
    await make_user(
        telegram_id=810100060, remnawave_numeric_id=9060, subscription_status="expired",
        subscription_expires_at=_ago(45), current_plan_name="pro",
    )
    await make_user(
        telegram_id=810100061, remnawave_numeric_id=9061, subscription_status="expired",
        subscription_expires_at=_ago(45), current_plan_name="pro",
    )
    local_only = await make_user(
        telegram_id=810100062, remnawave_numeric_id=None, subscription_status="expired",
        subscription_expires_at=_ago(45), current_plan_name="pro",
    )
    calls: list[int] = []

    async def _unavailable(remnawave_id):
        calls.append(remnawave_id)
        raise remnawave.RemnawaveUnavailable("panel down")

    async def _unexpected_update(**kwargs):
        raise AssertionError("removal must stop when the panel is unavailable")

    monkeypatch.setattr(expired_plan_removal.remnawave, "get_user_by_id", _unavailable)
    monkeypatch.setattr(expired_plan_removal.remnawave, "update_user", _unexpected_update)

    assert await expired_plan_removal.remove_long_expired_plans(db) == 1
    assert calls == [9060]
    await db.refresh(local_only)
    assert local_only.current_plan_name is None


async def test_plain_panel_error_defers_removal(db, make_user, monkeypatch):
    user = await make_user(
        telegram_id=810100034, remnawave_numeric_id=9034, subscription_status="expired",
        subscription_expires_at=_ago(45), current_plan_name="pro",
    )

    async def _error(remnawave_id):
        raise remnawave.RemnawaveError("panel returned 500")

    async def _unexpected_update(**kwargs):
        raise AssertionError("removal must wait for a readable Remnawave expiry")

    monkeypatch.setattr(expired_plan_removal.remnawave, "get_user_by_id", _error)
    monkeypatch.setattr(expired_plan_removal.remnawave, "update_user", _unexpected_update)

    assert await expired_plan_removal.remove_long_expired_plans(db) == 0

    await db.refresh(user)
    assert user.current_plan_name == "pro"


async def test_missing_panel_expiry_defers_removal(db, make_user, monkeypatch):
    user = await make_user(
        telegram_id=810100035, remnawave_numeric_id=9035, subscription_status="expired",
        subscription_expires_at=_ago(45), current_plan_name="pro",
    )

    async def _get_user(remnawave_id):
        return {"id": remnawave_id, "status": "EXPIRED"}

    async def _unexpected_update(**kwargs):
        raise AssertionError("removal must wait for a readable Remnawave expiry")

    monkeypatch.setattr(expired_plan_removal.remnawave, "get_user_by_id", _get_user)
    monkeypatch.setattr(expired_plan_removal.remnawave, "update_user", _unexpected_update)

    assert await expired_plan_removal.remove_long_expired_plans(db) == 0

    await db.refresh(user)
    assert user.current_plan_name == "pro"


async def test_panel_expiry_removes_a_locally_active_plan(db, make_user, calls):
    user = await make_user(
        telegram_id=810100036, remnawave_numeric_id=9036, subscription_status="active",
        subscription_expires_at=_ago(40), current_plan_name="pro",
    )

    assert await expired_plan_removal.remove_long_expired_plans(db) == 1

    assert calls == [
        {"remnawave_id": 9036, "action": "disable"},
    ]
    await db.refresh(user)
    assert user.current_plan_name is None
    assert user.subscription_status == "expired"


async def test_panel_expiry_removes_a_plan_with_a_newer_local_expiry(db, make_user, calls):
    user = await make_user(
        telegram_id=810100038, remnawave_numeric_id=9038, subscription_status="active",
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=10),
        current_plan_name="pro",
    )

    assert await expired_plan_removal.remove_long_expired_plans(db) == 1

    await db.refresh(user)
    assert user.current_plan_name is None
    assert user.subscription_status == "expired"


async def test_locked_local_expired_profile_clears_panel_squads(
    db, make_user, monkeypatch, panel_expiries
):
    panel_expiries.statuses[9068] = "EXPIRED"
    panel_expiries.squads[9068] = ["sq-old"]
    user = await make_user(
        telegram_id=810100068, remnawave_numeric_id=9068, subscription_status="active",
        subscription_expires_at=_ago(31), subscription_state_locked=True,
        current_plan_name="pro",
    )
    recorded: list[dict] = []

    async def _disable_user(remnawave_id):
        return {
            "id": remnawave_id,
            "status": "DISABLED",
            "activeInternalSquads": [{"uuid": "sq-old", "name": "old"}],
        }

    async def _update_user(**kwargs):
        recorded.append(kwargs)
        return {"id": kwargs["remnawave_id"], "status": "DISABLED"}

    monkeypatch.setattr(expired_plan_removal.remnawave, "disable_user", _disable_user)
    monkeypatch.setattr(expired_plan_removal.remnawave, "update_user", _update_user)

    assert await expired_plan_removal.remove_long_expired_plans(db) == 1

    assert recorded == [
        {"remnawave_id": 9068, "status": "DISABLED", "active_internal_squads": []},
    ]
    await db.refresh(user)
    assert user.current_plan_name is None


async def test_locked_local_state_remains_authoritative(db, make_user, calls, panel_expiries):
    future = datetime.now(timezone.utc) + timedelta(days=30)
    user = await make_user(
        telegram_id=810100037, remnawave_numeric_id=9037, subscription_status="active",
        subscription_expires_at=future, subscription_state_locked=True, current_plan_name="pro",
    )

    assert await expired_plan_removal.remove_long_expired_plans(db) == 0

    assert calls == []
    await db.refresh(user)
    assert user.current_plan_name == "pro"


async def test_banned_user_keeps_the_plan_until_expiry_plus_30_days(
    db, make_user, calls, panel_expiries
):
    now = datetime.now(timezone.utc)
    panel_expiries[9032] = now + timedelta(days=10)
    future = await make_user(
        telegram_id=810100032, remnawave_numeric_id=9032, is_banned=True,
        subscription_status="active", subscription_expires_at=now + timedelta(days=10),
        current_plan_name="pro",
    )
    long_expired = await make_user(
        telegram_id=810100033, remnawave_numeric_id=9033, is_banned=True,
        subscription_status="active", subscription_expires_at=_ago(31),
        current_plan_name="pro",
    )

    assert await expired_plan_removal.remove_long_expired_plans(db) == 1

    assert calls == [
        {"remnawave_id": 9033, "action": "disable"},
    ]
    await db.refresh(future)
    await db.refresh(long_expired)
    assert future.is_banned is True
    assert future.current_plan_name == "pro"
    assert future.subscription_status == "active"
    assert long_expired.is_banned is True
    assert long_expired.current_plan_name is None
    assert long_expired.subscription_status == "expired"


async def test_disabled_profile_with_squads_has_them_cleared(
    db, make_user, monkeypatch, panel_expiries
):
    panel_expiries.statuses[9007] = "DISABLED"
    panel_expiries.squads[9007] = ["sq-old"]
    user = await make_user(
        telegram_id=810100070, remnawave_numeric_id=9007, subscription_status="expired",
        subscription_expires_at=_ago(31), current_plan_name="pro",
    )
    recorded: list[dict] = []

    async def _update_user(**kwargs):
        recorded.append(kwargs)
        return {"id": kwargs["remnawave_id"], "status": "DISABLED"}

    async def _unexpected_disable(remnawave_id):
        raise AssertionError("an already disabled profile must not receive the disable action")

    monkeypatch.setattr(expired_plan_removal.remnawave, "update_user", _update_user)
    monkeypatch.setattr(expired_plan_removal.remnawave, "disable_user", _unexpected_disable)

    assert await expired_plan_removal.remove_long_expired_plans(db) == 1

    assert recorded == [
        {"remnawave_id": 9007, "status": "DISABLED", "active_internal_squads": []},
    ]
    await db.refresh(user)
    assert user.current_plan_name is None


async def test_already_disabled_profile_is_not_modified_again(
    db, make_user, monkeypatch, panel_expiries
):
    panel_expiries.statuses[9008] = "DISABLED"
    user = await make_user(
        telegram_id=810100008, remnawave_numeric_id=9008, subscription_status="expired",
        subscription_expires_at=_ago(31), current_plan_name="pro",
    )

    async def _unexpected_update(**kwargs):
        raise AssertionError("an already disabled profile must not be patched again")

    async def _unexpected_disable(remnawave_id):
        raise AssertionError("disable_user must not be called for an already disabled profile")

    monkeypatch.setattr(expired_plan_removal.remnawave, "update_user", _unexpected_update)
    monkeypatch.setattr(expired_plan_removal.remnawave, "disable_user", _unexpected_disable)

    assert await expired_plan_removal.remove_long_expired_plans(db) == 1

    await db.refresh(user)
    assert user.current_plan_name is None


async def test_panel_failure_keeps_the_plan_for_the_next_run(
    db, make_user, monkeypatch, panel_expiries
):
    async def _unavailable(remnawave_id):
        raise remnawave.RemnawaveUnavailable("panel down")

    monkeypatch.setattr(expired_plan_removal.remnawave, "disable_user", _unavailable)
    user = await make_user(
        telegram_id=810100005, remnawave_numeric_id=9005, subscription_status="expired",
        subscription_expires_at=_ago(45), current_plan_name="pro",
    )

    assert await expired_plan_removal.remove_long_expired_plans(db) == 0

    await db.refresh(user)
    assert user.current_plan_name == "pro"


async def test_disable_action_failure_keeps_the_plan_for_the_next_run(
    db, make_user, monkeypatch, panel_expiries
):
    async def _update_user(**kwargs):
        return {"id": kwargs["remnawave_id"], "status": "EXPIRED"}

    async def _unavailable(remnawave_id):
        raise remnawave.RemnawaveUnavailable("panel down")

    monkeypatch.setattr(expired_plan_removal.remnawave, "update_user", _update_user)
    monkeypatch.setattr(expired_plan_removal.remnawave, "disable_user", _unavailable)
    user = await make_user(
        telegram_id=810100009, remnawave_numeric_id=9009, subscription_status="expired",
        subscription_expires_at=_ago(45), current_plan_name="pro",
    )

    assert await expired_plan_removal.remove_long_expired_plans(db) == 0

    await db.refresh(user)
    assert user.current_plan_name == "pro"


async def test_active_profile_is_disabled_with_one_patch(
    db, make_user, monkeypatch, panel_expiries
):
    panel_expiries.statuses[9064] = "ACTIVE"
    user = await make_user(
        telegram_id=810100064, remnawave_numeric_id=9064, subscription_status="expired",
        subscription_expires_at=_ago(45), current_plan_name="pro",
    )
    recorded: list[dict] = []

    async def _update_user(**kwargs):
        recorded.append(kwargs)
        return {"id": kwargs["remnawave_id"], "status": "DISABLED"}

    async def _unexpected_disable(remnawave_id):
        raise AssertionError("ACTIVE profiles must be disabled through the update endpoint")

    monkeypatch.setattr(expired_plan_removal.remnawave, "update_user", _update_user)
    monkeypatch.setattr(expired_plan_removal.remnawave, "disable_user", _unexpected_disable)

    assert await expired_plan_removal.remove_long_expired_plans(db) == 1

    assert recorded == [
        {"remnawave_id": 9064, "status": "DISABLED", "active_internal_squads": []},
    ]
    await db.refresh(user)
    assert user.current_plan_name is None


async def test_permission_denied_disable_falls_back_to_patch_transition(
    db, make_user, monkeypatch, panel_expiries
):
    panel_expiries.statuses[9065] = "EXPIRED"
    user = await make_user(
        telegram_id=810100065, remnawave_numeric_id=9065, subscription_status="expired",
        subscription_expires_at=_ago(45), current_plan_name="pro",
    )
    recorded: list[dict] = []

    async def _update_user(**kwargs):
        recorded.append(kwargs)
        return {"id": kwargs["remnawave_id"], "status": kwargs.get("status", "EXPIRED")}

    async def _forbidden(remnawave_id):
        raise remnawave.RemnawaveError("disable_user [403]: Forbidden")

    monkeypatch.setattr(expired_plan_removal.remnawave, "update_user", _update_user)
    monkeypatch.setattr(expired_plan_removal.remnawave, "disable_user", _forbidden)

    assert await expired_plan_removal.remove_long_expired_plans(db) == 1

    assert [call["status"] for call in recorded] == ["ACTIVE", "DISABLED"]
    assert all(call["active_internal_squads"] == [] for call in recorded)
    await db.refresh(user)
    assert user.current_plan_name is None
    assert user.subscription_status == "expired"


async def test_already_disabled_disable_response_is_treated_as_success(
    db, make_user, monkeypatch, panel_expiries
):
    panel_expiries.statuses[9066] = "EXPIRED"
    user = await make_user(
        telegram_id=810100066, remnawave_numeric_id=9066, subscription_status="expired",
        subscription_expires_at=_ago(45), current_plan_name="pro",
    )

    async def _unexpected_update(**kwargs):
        raise AssertionError("an already disabled profile must not be patched again")

    async def _already_disabled(remnawave_id):
        panel_expiries.statuses[remnawave_id] = "DISABLED"
        raise remnawave.RemnawaveAlreadyDisabled("already disabled")

    monkeypatch.setattr(expired_plan_removal.remnawave, "update_user", _unexpected_update)
    monkeypatch.setattr(expired_plan_removal.remnawave, "disable_user", _already_disabled)

    assert await expired_plan_removal.remove_long_expired_plans(db) == 1

    await db.refresh(user)
    assert user.current_plan_name is None
    assert user.subscription_status == "expired"


async def test_missing_panel_profile_still_clears_the_plan(db, make_user, monkeypatch):
    async def _not_found(remnawave_id):
        raise remnawave.RemnawaveNotFound("gone")

    async def _get_user(remnawave_id):
        return {"id": remnawave_id, "status": "EXPIRED", "expireAt": _ago(45).isoformat()}

    monkeypatch.setattr(expired_plan_removal.remnawave, "get_user_by_id", _get_user)
    monkeypatch.setattr(expired_plan_removal.remnawave, "disable_user", _not_found)
    user = await make_user(
        telegram_id=810100006, remnawave_numeric_id=9006, subscription_status="expired",
        subscription_expires_at=_ago(45), current_plan_name="pro",
    )

    assert await expired_plan_removal.remove_long_expired_plans(db) == 1

    await db.refresh(user)
    assert user.current_plan_name is None


async def test_historical_planless_expired_profile_is_disabled_once(
    db, make_user, monkeypatch, panel_expiries
):
    panel_expiries.statuses[9069] = "EXPIRED"
    user = await make_user(
        telegram_id=810100069, remnawave_numeric_id=9069, subscription_status="expired",
        subscription_expires_at=_ago(60), current_plan_name=None,
    )
    calls: list[dict] = []

    async def _disable_user(remnawave_id):
        calls.append({"remnawave_id": remnawave_id, "action": "disable"})
        return {"id": remnawave_id, "status": "DISABLED", "activeInternalSquads": []}

    monkeypatch.setattr(expired_plan_removal.remnawave, "disable_user", _disable_user)

    assert await expired_plan_removal.remove_long_expired_plans(db) == 1
    assert calls == [{"remnawave_id": 9069, "action": "disable"}]
    await db.refresh(user)
    assert user.subscription_status == "inactive"
    assert user.subscription_expires_at is None
    assert user.remnawave_expiry_cleanup_done is True
    assert await expired_plan_removal.remove_long_expired_plans(db) == 0


async def test_archived_plan_cannot_be_bought_once_removed(db, make_user, calls):
    plan = Plan(
        name="legacy", short_name="legacy", price=Decimal("100.00"), duration_days=30, plan_type="periodic",
        name_ru="Legacy", name_en="Legacy", device_limit_default=3, is_archived=True,
    )
    db.add(plan)
    await db.commit()
    user = await make_user(
        telegram_id=810100007, remnawave_numeric_id=9007, subscription_status="expired",
        subscription_expires_at=_ago(31), current_plan_name="legacy",
    )

    await expired_plan_removal.remove_long_expired_plans(db)

    await db.refresh(user)
    assert plan_purchasable_by_user(plan, user, datetime.now(timezone.utc)) is False


async def test_panel_renewal_during_the_patch_restores_the_profile(
    db, make_user, monkeypatch
):
    future = datetime.now(timezone.utc) + timedelta(days=30)
    db.add(Plan(
        name="pro", name_ru="pro", name_en="pro", price=Decimal("100.00"), duration_days=30,
        plan_type="periodic", device_limit_default=3, squad_ids=["sq-pro"],
    ))
    await db.commit()
    user = await make_user(
        telegram_id=810100050, remnawave_numeric_id=9050, subscription_status="expired",
        subscription_expires_at=_ago(45), current_plan_name="pro",
    )
    recorded: list[dict] = []

    async def _get_user(remnawave_id):
        return {"id": remnawave_id, "status": "ACTIVE", "expireAt": _ago(45).isoformat()}

    async def _update_user(**kwargs):
        recorded.append(kwargs)
        if kwargs.get("status") == "DISABLED":
            return {
                "id": kwargs["remnawave_id"],
                "status": "DISABLED",
                "expireAt": future.isoformat(),
            }
        return {"id": kwargs["remnawave_id"], "status": "ACTIVE"}

    async def _unexpected_disable(remnawave_id):
        raise AssertionError("the renewed panel profile must not receive the disable action")

    monkeypatch.setattr(expired_plan_removal.remnawave, "get_user_by_id", _get_user)
    monkeypatch.setattr(expired_plan_removal.remnawave, "update_user", _update_user)
    monkeypatch.setattr(expired_plan_removal.remnawave, "disable_user", _unexpected_disable)

    assert await expired_plan_removal.remove_long_expired_plans(db) == 0

    assert recorded == [
        {"remnawave_id": 9050, "status": "DISABLED", "active_internal_squads": []},
        {
            "remnawave_id": 9050,
            "expire_at": future,
            "status": "ACTIVE",
            "active_internal_squads": ["sq-pro"],
        },
    ]
    await db.refresh(user)
    assert user.current_plan_name == "pro"


async def test_live_local_renewal_marks_restore_before_the_restore_call(
    db, make_user, monkeypatch
):
    user = await make_user(
        telegram_id=810100057, remnawave_numeric_id=9057, subscription_status="expired",
        subscription_expires_at=_ago(45), current_plan_name="pro",
    )
    db.add(Plan(
        name="max", name_ru="max", name_en="max", price=Decimal("100.00"), duration_days=30,
        plan_type="periodic", device_limit_default=3, squad_ids=["sq-max"],
    ))
    await db.commit()
    renewed_until = datetime.now(timezone.utc) + timedelta(days=30)
    recorded: list[dict] = []

    async def _get_user(remnawave_id):
        return {"id": remnawave_id, "status": "ACTIVE", "expireAt": _ago(45).isoformat()}

    async def _update_user(**kwargs):
        recorded.append(kwargs)
        if len(recorded) == 1:
            user.subscription_status = "active"
            user.subscription_expires_at = renewed_until
            user.current_plan_name = "max"
            await db.commit()
            return {"id": kwargs["remnawave_id"], "status": "EXPIRED"}
        return {"id": kwargs["remnawave_id"], "status": "ACTIVE"}

    async def _disable_user(remnawave_id):
        recorded.append({"remnawave_id": remnawave_id, "action": "disable"})
        return {"id": remnawave_id, "status": "DISABLED"}

    original_restore = expired_plan_removal._restore_plan_squads

    async def _skip_restore(*args, **kwargs):
        return False

    monkeypatch.setattr(expired_plan_removal.remnawave, "get_user_by_id", _get_user)
    monkeypatch.setattr(expired_plan_removal.remnawave, "update_user", _update_user)
    monkeypatch.setattr(expired_plan_removal.remnawave, "disable_user", _disable_user)
    monkeypatch.setattr(expired_plan_removal, "_restore_plan_squads", _skip_restore)

    assert await expired_plan_removal.remove_long_expired_plans(db) == 0
    await db.refresh(user)
    assert user.current_plan_name == "max"
    assert user.remnawave_restore_pending is True

    monkeypatch.setattr(expired_plan_removal, "_restore_plan_squads", original_restore)
    assert await expired_plan_removal.remove_long_expired_plans(db) == 0
    await db.refresh(user)
    assert user.current_plan_name == "max"
    assert user.remnawave_restore_pending is False


async def test_adopt_panel_expiry_marks_restore_pending(db, make_user):
    user = await make_user(
        telegram_id=810100058, remnawave_numeric_id=9058, subscription_status="expired",
        subscription_expires_at=_ago(45), current_plan_name="pro",
    )
    future = datetime.now(timezone.utc) + timedelta(days=30)

    await expired_plan_removal._adopt_panel_expiry(db, user.id, datetime.now(timezone.utc), future)

    await db.refresh(user)
    assert user.subscription_expires_at == future
    assert user.subscription_status == "active"
    assert user.remnawave_restore_pending is True


async def test_pending_restore_is_cleared_when_panel_profile_disappears(
    db, make_user, monkeypatch
):
    future = datetime.now(timezone.utc) + timedelta(days=30)
    db.add(Plan(
        name="pro", name_ru="pro", name_en="pro", price=Decimal("100.00"), duration_days=30,
        plan_type="periodic", device_limit_default=3, squad_ids=["sq-pro"],
    ))
    await db.commit()
    user = await make_user(
        telegram_id=810100059, remnawave_numeric_id=9059, subscription_status="active",
        subscription_expires_at=future, current_plan_name="pro",
        remnawave_restore_pending=True,
    )

    async def _unexpected_read(remnawave_id):
        raise AssertionError("a pending restore must not wait for a panel read")

    async def _not_found(**kwargs):
        raise remnawave.RemnawaveNotFound("gone")

    async def _unexpected_disable(remnawave_id):
        raise AssertionError("a live local plan must not be disabled")

    monkeypatch.setattr(expired_plan_removal.remnawave, "get_user_by_id", _unexpected_read)
    monkeypatch.setattr(expired_plan_removal.remnawave, "update_user", _not_found)
    monkeypatch.setattr(expired_plan_removal.remnawave, "disable_user", _unexpected_disable)

    assert await expired_plan_removal.remove_long_expired_plans(db) == 0

    await db.refresh(user)
    assert user.current_plan_name == "pro"
    assert user.remnawave_restore_pending is False


async def test_panel_renewal_restore_retries_after_a_transient_failure(
    db, make_user, monkeypatch
):
    future = datetime.now(timezone.utc) + timedelta(days=30)
    db.add(Plan(
        name="pro", name_ru="pro", name_en="pro", price=Decimal("100.00"), duration_days=30,
        plan_type="periodic", device_limit_default=3, squad_ids=["sq-pro"],
    ))
    await db.commit()
    user = await make_user(
        telegram_id=810100052, remnawave_numeric_id=9052, subscription_status="expired",
        subscription_expires_at=_ago(45), current_plan_name="pro",
    )
    recorded: list[dict] = []

    async def _get_user(remnawave_id):
        return {"id": remnawave_id, "status": "ACTIVE", "expireAt": _ago(45).isoformat()}

    async def _update_user(**kwargs):
        recorded.append(kwargs)
        if kwargs.get("status") == "DISABLED":
            return {
                "id": kwargs["remnawave_id"],
                "status": "DISABLED",
                "expireAt": future.isoformat(),
            }
        if len(recorded) == 2:
            raise remnawave.RemnawaveUnavailable("restore failed")
        return {"id": kwargs["remnawave_id"], "status": "ACTIVE"}

    async def _unexpected_disable(remnawave_id):
        raise AssertionError("the renewed panel profile must not receive the disable action")

    monkeypatch.setattr(expired_plan_removal.remnawave, "get_user_by_id", _get_user)
    monkeypatch.setattr(expired_plan_removal.remnawave, "update_user", _update_user)
    monkeypatch.setattr(expired_plan_removal.remnawave, "disable_user", _unexpected_disable)
    monkeypatch.setattr(expired_plan_removal, "_RESTORE_RETRY_DELAYS", (0.0, 0.0))

    assert await expired_plan_removal.remove_long_expired_plans(db) == 0

    restore_call = {
        "remnawave_id": 9052,
        "expire_at": future,
        "status": "ACTIVE",
        "active_internal_squads": ["sq-pro"],
    }
    assert recorded == [
        {"remnawave_id": 9052, "status": "DISABLED", "active_internal_squads": []},
        restore_call,
        restore_call,
    ]
    await db.refresh(user)
    assert user.current_plan_name == "pro"
    assert user.subscription_expires_at == future
    assert user.subscription_status == "active"


async def test_interrupted_removal_with_a_live_local_row_completes_removal(
    db, make_user, monkeypatch
):
    db.add(Plan(
        name="pro", name_ru="pro", name_en="pro", price=Decimal("100.00"), duration_days=30,
        plan_type="periodic", device_limit_default=3, squad_ids=["sq-pro"],
    ))
    await db.commit()
    user = await make_user(
        telegram_id=810100054, remnawave_numeric_id=9054, subscription_status="active",
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=30),
        current_plan_name="pro",
    )
    recorded: list[dict] = []

    async def _get_user(remnawave_id):
        return {"id": remnawave_id, "status": "DISABLED", "expireAt": _ago(31).isoformat()}

    async def _unexpected_update(**kwargs):
        raise AssertionError("an already disabled profile must not be patched again")

    async def _unexpected_restore(**kwargs):
        raise AssertionError("an interrupted removal must not restore the profile")

    monkeypatch.setattr(expired_plan_removal.remnawave, "get_user_by_id", _get_user)
    monkeypatch.setattr(expired_plan_removal.remnawave, "update_user", _unexpected_update)
    monkeypatch.setattr(expired_plan_removal.remnawave, "disable_user", _unexpected_restore)

    assert await expired_plan_removal.remove_long_expired_plans(db) == 1

    assert recorded == []
    await db.refresh(user)
    assert user.current_plan_name is None
    assert user.remnawave_restore_pending is False


async def test_restore_pending_survives_a_disabled_profile_without_expiry(
    db, make_user, monkeypatch
):
    future = datetime.now(timezone.utc) + timedelta(days=30)
    db.add(Plan(
        name="pro", name_ru="pro", name_en="pro", price=Decimal("100.00"), duration_days=30,
        plan_type="periodic", device_limit_default=3, squad_ids=["sq-pro"],
    ))
    await db.commit()
    user = await make_user(
        telegram_id=810100055, remnawave_numeric_id=9055, subscription_status="active",
        subscription_expires_at=future, current_plan_name="pro",
        remnawave_restore_pending=True,
    )
    recorded: list[dict] = []

    async def _unexpected_read(remnawave_id):
        raise AssertionError("a pending restore must not wait for a panel expiry")

    async def _update_user(**kwargs):
        recorded.append(kwargs)
        return {"id": kwargs["remnawave_id"], "status": "ACTIVE"}

    async def _unexpected_disable(remnawave_id):
        raise AssertionError("a live local plan must not be disabled")

    monkeypatch.setattr(expired_plan_removal.remnawave, "get_user_by_id", _unexpected_read)
    monkeypatch.setattr(expired_plan_removal.remnawave, "update_user", _update_user)
    monkeypatch.setattr(expired_plan_removal.remnawave, "disable_user", _unexpected_disable)

    assert await expired_plan_removal.remove_long_expired_plans(db) == 0

    assert recorded == [{
        "remnawave_id": 9055,
        "expire_at": future,
        "status": "ACTIVE",
        "active_internal_squads": ["sq-pro"],
    }]
    await db.refresh(user)
    assert user.current_plan_name == "pro"
    assert user.remnawave_restore_pending is False


async def test_restore_retries_all_fail_then_next_run_recovers(
    db, make_user, monkeypatch
):
    future = datetime.now(timezone.utc) + timedelta(days=30)
    db.add(Plan(
        name="pro", name_ru="pro", name_en="pro", price=Decimal("100.00"), duration_days=30,
        plan_type="periodic", device_limit_default=3, squad_ids=["sq-pro"],
    ))
    await db.commit()
    user = await make_user(
        telegram_id=810100056, remnawave_numeric_id=9056, subscription_status="active",
        subscription_expires_at=future, current_plan_name="pro",
    )
    failing = {"value": True}

    async def _get_user(remnawave_id):
        return {
            "id": remnawave_id,
            "status": "DISABLED",
            "expireAt": future.isoformat(),
        }

    async def _update_user(**kwargs):
        if failing["value"]:
            raise remnawave.RemnawaveUnavailable("restore failed")
        return {"id": kwargs["remnawave_id"], "status": "ACTIVE"}

    async def _unexpected_disable(remnawave_id):
        raise AssertionError("a live local plan must not be disabled")

    monkeypatch.setattr(expired_plan_removal.remnawave, "get_user_by_id", _get_user)
    monkeypatch.setattr(expired_plan_removal.remnawave, "update_user", _update_user)
    monkeypatch.setattr(expired_plan_removal.remnawave, "disable_user", _unexpected_disable)
    monkeypatch.setattr(expired_plan_removal, "_RESTORE_RETRY_DELAYS", (0.0, 0.0))

    assert await expired_plan_removal.remove_long_expired_plans(db) == 0
    await db.refresh(user)
    assert user.current_plan_name == "pro"
    assert user.remnawave_restore_pending is True

    failing["value"] = False
    assert await expired_plan_removal.remove_long_expired_plans(db) == 0
    await db.refresh(user)
    assert user.current_plan_name == "pro"
    assert user.remnawave_restore_pending is False


async def test_sync_moving_local_expiry_to_the_panel_old_value_still_removes(
    db, make_user, monkeypatch, panel_expiries
):
    panel_expiries[9051] = _ago(31)
    panel_expiries.statuses[9051] = "ACTIVE"
    user = await make_user(
        telegram_id=810100051, remnawave_numeric_id=9051, subscription_status="active",
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=10),
        current_plan_name="pro",
    )
    recorded: list[dict] = []

    async def _update_user(**kwargs):
        recorded.append(kwargs)
        user.subscription_status = "expired"
        user.subscription_expires_at = _ago(31)
        await db.commit()
        return {"id": kwargs["remnawave_id"], "status": "DISABLED"}

    async def _unexpected_restore(**kwargs):
        raise AssertionError("a sync update to an expired term must not restore the profile")

    monkeypatch.setattr(expired_plan_removal.remnawave, "update_user", _update_user)
    monkeypatch.setattr(expired_plan_removal.remnawave, "disable_user", _unexpected_restore)

    assert await expired_plan_removal.remove_long_expired_plans(db) == 1

    assert recorded == [
        {"remnawave_id": 9051, "status": "DISABLED", "active_internal_squads": []},
    ]
    await db.refresh(user)
    assert user.current_plan_name is None
    assert user.subscription_status == "expired"


async def test_renewal_during_the_panel_call_keeps_the_new_plan(db, make_user, monkeypatch):
    user = await make_user(
        telegram_id=810100020, remnawave_numeric_id=9020, subscription_status="expired",
        subscription_expires_at=_ago(45), current_plan_name="pro",
    )
    db.add(Plan(
        name="max", name_ru="max", name_en="max", price=Decimal("100.00"), duration_days=30,
        plan_type="periodic", device_limit_default=3, squad_ids=["sq-max"],
    ))
    await db.commit()
    renewed_until = datetime.now(timezone.utc) + timedelta(days=30)
    recorded: list[dict] = []

    async def _update_user(**kwargs):
        recorded.append(kwargs)
        if len(recorded) == 1:
            user.subscription_status = "active"
            user.subscription_expires_at = renewed_until
            user.current_plan_name = "max"
            await db.commit()
            return {"id": kwargs["remnawave_id"], "status": "EXPIRED"}
        if len(recorded) == 3:
            raise remnawave.RemnawaveUnavailable("restore failed")
        return {
            "id": kwargs["remnawave_id"],
            "status": "DISABLED" if kwargs.get("status") == "DISABLED" else "ACTIVE",
        }

    async def _disable_user(remnawave_id):
        recorded.append({"remnawave_id": remnawave_id, "action": "disable"})
        return {"id": remnawave_id, "status": "DISABLED"}

    async def _get_user(remnawave_id):
        return {"id": remnawave_id, "status": "ACTIVE", "expireAt": _ago(45).isoformat()}

    monkeypatch.setattr(expired_plan_removal.remnawave, "get_user_by_id", _get_user)
    monkeypatch.setattr(expired_plan_removal.remnawave, "update_user", _update_user)
    monkeypatch.setattr(expired_plan_removal.remnawave, "disable_user", _disable_user)
    monkeypatch.setattr(expired_plan_removal, "_RESTORE_RETRY_DELAYS", (0.0, 0.0))

    assert await expired_plan_removal.remove_long_expired_plans(db) == 0

    await db.refresh(user)
    assert (user.current_plan_name, user.subscription_status) == ("max", "active")
    restore_call = {
        "remnawave_id": 9020,
        "expire_at": renewed_until,
        "status": "ACTIVE",
        "active_internal_squads": ["sq-max"],
    }
    assert recorded == [
        {"remnawave_id": 9020, "status": "DISABLED", "active_internal_squads": []},
        {"remnawave_id": 9020, "action": "disable"},
        restore_call,
        restore_call,
    ]


async def test_normal_tracked_personal_term_expired_over_thirty_days_is_cleaned(
    db, make_user, calls, panel_expiries,
):
    from sqlalchemy import select
    from app.models import SubscriptionSegment

    now = datetime.now(timezone.utc)
    panel_expiries[9070] = now - timedelta(days=31)
    user = await make_user(
        telegram_id=810100070, remnawave_numeric_id=9070,
        subscription_status="active", subscription_expires_at=now - timedelta(days=31),
        current_plan_name="pro", subscription_segments_accounted_at=now - timedelta(days=40),
    )
    db.add(SubscriptionSegment(
        user_id=user.id, position=0, remaining_seconds=10 * 86400, origin="personal",
    ))
    await db.commit()

    assert await expired_plan_removal.remove_long_expired_plans(db, now=now) == 1
    await db.refresh(user)
    assert user.current_plan_name is None
    segments = (await db.scalars(select(SubscriptionSegment).where(
        SubscriptionSegment.user_id == user.id,
    ))).all()
    assert segments == []
