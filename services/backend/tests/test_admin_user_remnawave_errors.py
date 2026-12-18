from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.config import settings
from app.models import Plan, PlanPeriod, RemnawaveSquad
from app.services import remnawave

SQUAD_UUID = "6c1f0a7e-3d88-4e1b-8c9a-8d2d2a3b0f02"


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    async def _quiet(*args, **kwargs):
        return False

    async def _no_devices(*args, **kwargs):
        return []

    monkeypatch.setattr("app.middleware.maintenance.is_maintenance_active", _quiet)
    monkeypatch.setattr("app.services.notify._send", _quiet)
    monkeypatch.setattr(remnawave, "get_user_hwid_devices", _no_devices)
    monkeypatch.setattr("app.services.user.provisioning._auto_disable_plan_for_squad_failure", _quiet)


@pytest.fixture
async def admin_target(db, make_user, monkeypatch):
    db.add(RemnawaveSquad(uuid=SQUAD_UUID, name="squad"))
    plan = Plan(
        name="admin-errors-plan", short_name="E", price=Decimal("299.00"), duration_days=30,
        plan_type="periodic", name_ru="Тариф", name_en="Plan", device_limit_default=3,
        squad_ids=[SQUAD_UUID],
    )
    db.add(plan)
    await db.flush()
    period = PlanPeriod(plan_id=plan.id, duration_days=30, price=Decimal("299.00"))
    db.add(period)
    await db.commit()

    admin = await make_user(telegram_id=906000)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    user = await make_user(
        telegram_id=906001,
        current_plan_name=plan.name,
        subscription_status="active",
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=20),
        remnawave_numeric_id=88,
    )
    return admin, user, plan, period


def _fail_with(monkeypatch, name: str, exc: Exception) -> None:
    async def _raise(*args, **kwargs):
        raise exc

    monkeypatch.setattr(remnawave, name, _raise)


def _request(plan, period, route: str):
    return {
        "change-plan": ("POST", "subscription/change-plan", {"plan_id": plan.id}),
        "add-days": ("POST", "subscription/add-days", {"days": 5}),
        "deduct-days": ("POST", "subscription/deduct-days", {"days": 5}),
        "disable": ("POST", "subscription/disable", None),
        "create": ("POST", "subscription/create", {"plan_id": plan.id, "period_id": period.id}),
        "traffic-limit": ("PATCH", "subscription/traffic-limit", {"mode": "set", "value_bytes": 1}),
        "device-limit": ("PATCH", "subscription/device-limit", {"mode": "set", "value": 4}),
    }[route]


@pytest.mark.parametrize(
    ("route", "squad_status", "squad_detail"),
    [
        ("change-plan", 503, "plan_unavailable"),
        ("add-days", 503, "plan_unavailable"),
        ("deduct-days", 503, "plan_unavailable"),
        ("disable", 503, "plan_unavailable"),
        ("create", 502, "Remnawave unavailable"),
        ("traffic-limit", 502, "Remnawave unavailable"),
        ("device-limit", 502, "Remnawave unavailable"),
    ],
)
async def test_panel_write_errors_keep_their_status_per_route(
    client, cabinet_auth, monkeypatch, admin_target, route, squad_status, squad_detail
):
    admin, user, plan, period = admin_target
    method, path, body = _request(plan, period, route)
    url = f"/api/admin/users/{user.id}/{path}"

    if route == "disable":
        _fail_with(monkeypatch, "update_user", remnawave.RemnawaveSquadNotFound("missing squad"))
    else:
        _fail_with(monkeypatch, "update_user", remnawave.RemnawaveNotFound("profile gone"))
        _fail_with(monkeypatch, "create_user", remnawave.RemnawaveSquadNotFound("missing squad"))
    response = await client.request(method, url, json=body, headers=cabinet_auth(admin))
    assert (response.status_code, response.json()["detail"]) == (squad_status, squad_detail)

    _fail_with(monkeypatch, "update_user", remnawave.RemnawaveUnavailable("down"))
    response = await client.request(method, url, json=body, headers=cabinet_auth(admin))
    if route != "disable":
        # Local state was committed; the ambiguous panel result is fenced for
        # operator reconciliation and the API returns the committed state.
        assert response.status_code == 200, response.text
    else:
        assert (response.status_code, response.json()["detail"]) == (502, "Remnawave unavailable")


@pytest.mark.parametrize(
    ("method", "path", "panel_call"),
    [
        ("POST", "subscription/regenerate-link", "revoke_subscription"),
        ("POST", "devices/reset", "delete_all_user_hwid_devices"),
        ("GET", "connection", "get_user_by_id"),
        ("GET", "subscription/requests", "get_user_subscription_request_history"),
        ("DELETE", "", "delete_user"),
    ],
)
async def test_panel_read_errors_are_bad_gateway(
    client, cabinet_auth, monkeypatch, admin_target, method, path, panel_call
):
    admin, user, _, _ = admin_target
    _fail_with(monkeypatch, panel_call, remnawave.RemnawaveUnavailable("down"))

    url = f"/api/admin/users/{user.id}/{path}".rstrip("/")
    response = await client.request(method, url, headers=cabinet_auth(admin))

    assert (response.status_code, response.json()["detail"]) == (502, "Remnawave unavailable")


async def test_device_reset_and_connection_shapes(client, cabinet_auth, monkeypatch, admin_target):
    admin, user, _, _ = admin_target

    async def _removed(user_id):
        return 3

    async def _rw_user(user_id):
        return {"userTraffic": {"firstConnectedAt": "2026-01-02T03:04:05Z", "onlineAt": None}}

    monkeypatch.setattr(remnawave, "delete_all_user_hwid_devices", _removed)
    monkeypatch.setattr(remnawave, "get_user_by_id", _rw_user)

    reset = await client.post(f"/api/admin/users/{user.id}/devices/reset", headers=cabinet_auth(admin))
    connection = await client.get(f"/api/admin/users/{user.id}/connection", headers=cabinet_auth(admin))

    assert reset.json() == {"ok": True, "removed": 3}
    assert connection.json() == {"first_connected_at": "2026-01-02T03:04:05Z", "last_connected_at": None}


async def test_summary_route_is_not_shadowed_by_the_user_card(client, cabinet_auth, admin_target):
    admin, user, _, _ = admin_target

    summary = await client.get("/api/admin/users/summary", headers=cabinet_auth(admin))
    card = await client.get(f"/api/admin/users/{user.id}", headers=cabinet_auth(admin))

    assert summary.status_code == 200 and "total" in summary.json()
    assert card.status_code == 200 and card.json()["current_plan_name"] == "admin-errors-plan"


async def test_override_is_restored_after_definitive_panel_rejection(
    client, cabinet_auth, monkeypatch, admin_target, db,
):
    admin, user, plan, period = admin_target

    async def rejected(**kwargs):
        raise remnawave.RemnawaveSquadNotFound("missing squad")

    monkeypatch.setattr(remnawave, "update_user", rejected)
    response = await client.patch(
        f"/api/admin/users/{user.id}/subscription/traffic-limit",
        headers=cabinet_auth(admin),
        json={"mode": "add", "value_bytes": 1024, "permanent": True},
    )
    assert response.status_code == 502
    await db.refresh(user)
    assert user.traffic_limit_override_bytes is None
    assert user.traffic_limit_override_permanent is False
    assert user.traffic_limit_override_source is None
