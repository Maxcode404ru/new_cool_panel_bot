from datetime import datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.api.v1.admin_campaigns import AdminCampaignCreate, create_admin_campaign
from app.config import settings
from app.models import AdminEmployee, BulkActionJob, Plan, SubscriptionAbuseAlert, User
from app.services import admin_permissions, bulk_actions, telegram_auth


@pytest.fixture(autouse=True)
async def _quiet_maintenance(monkeypatch):
    async def quiet(*args, **kwargs):
        return False

    monkeypatch.setattr("app.middleware.maintenance.is_maintenance_active", quiet)


@pytest.fixture
async def owner(db, make_user, monkeypatch):
    user = await make_user(telegram_id=993000)
    monkeypatch.setattr(settings, "owner_id", str(user.telegram_id))
    return user


async def _add_employee(client, owner, cabinet_auth, target, role, **extra):
    response = await client.post(
        "/api/admin/employees",
        headers=cabinet_auth(owner),
        json={"user_id": target.id, "role": role, **extra},
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _campaign(db, label):
    return await create_admin_campaign(
        AdminCampaignCreate(name=f"Campaign {label}", label=label, bonuses=[{"type": "none"}]),
        db=db,
    )


async def test_owner_manages_employees_and_roles_catalog(client, db, owner, make_user, cabinet_auth):
    target = await make_user(telegram_id=993001, username="staffer", first_name="Staff")
    empty = await client.get("/api/admin/employees", headers=cabinet_auth(owner))
    assert empty.status_code == 200
    assert empty.json()[0]["role"] == "owner"
    assert empty.json()[0]["is_owner"] is True
    assert empty.json()[0]["permissions"] == ["*"]

    roles = await client.get("/api/admin/employees/roles", headers=cabinet_auth(owner))
    assert roles.status_code == 200
    keys = [role["key"] for role in roles.json()["roles"]]
    assert keys == ["admin", "analyst", "developer", "support", "partner"]
    assert set(roles.json()["permissions"]) == set(admin_permissions.PERMISSION_ORDER)

    created = await _add_employee(client, owner, cabinet_auth, target, "developer")
    assert created["role"] == "developer"
    assert "admin" in created["permissions"]
    assert "admin.administration.manage" in created["permissions"]
    assert "admin.administration.branding.manage" not in created["permissions"]
    assert "admin.backups.run" in created["permissions"]
    assert "admin.backups.download" not in created["permissions"]
    assert "admin.commerce.payment_providers.manage" not in created["permissions"]

    duplicate = await client.post(
        "/api/admin/employees", headers=cabinet_auth(owner),
        json={"user_id": target.id, "role": "analyst"},
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == "employee_already_exists"

    updated = await client.patch(
        f"/api/admin/employees/{target.id}", headers=cabinet_auth(owner),
        json={"role": "support", "permissions": ["admin.support", "admin.database"]},
    )
    assert updated.status_code == 200
    assert updated.json()["role"] == "support"
    assert updated.json()["permissions"] == ["admin", "admin.database", "admin.support"]

    reset = await client.patch(
        f"/api/admin/employees/{target.id}", headers=cabinet_auth(owner),
        json={"permissions": None},
    )
    assert reset.status_code == 200
    assert "admin.support.reply" in reset.json()["permissions"]

    listed = await client.get("/api/admin/employees", headers=cabinet_auth(owner))
    assert [item["telegram_id"] for item in listed.json()] == [owner.telegram_id, target.telegram_id]

    deleted = await client.delete(
        f"/api/admin/employees/{target.id}", headers=cabinet_auth(owner),
    )
    assert deleted.status_code == 200 and deleted.json() == {"ok": True}
    assert await db.get(AdminEmployee, target.id) is None


@pytest.mark.parametrize("method,path,payload,status", [
    ("patch", "/api/admin/employees/{target}", {"role": "admin"}, 403),
    ("delete", "/api/admin/employees/{target}", None, 403),
    ("post", "/api/admin/employees", {"user_id": 999999, "role": "analyst"}, 403),
])
async def test_owner_is_immutable_and_owner_row_is_visible(
    client, owner, make_user, cabinet_auth, method, path, payload, status,
):
    target = await make_user(telegram_id=993010)
    if method in {"patch", "delete"}:
        await _add_employee(client, owner, cabinet_auth, target, "analyst")
    if method == "post":
        payload = {"telegram_id": owner.telegram_id, "role": "analyst"}
    url = path.format(target=owner.id)
    response = await getattr(client, method)(
        url, headers=cabinet_auth(owner), **({"json": payload} if payload is not None else {}),
    )
    assert response.status_code == status
    assert response.json()["detail"] == "owner_access_immutable"


async def test_employee_validation_errors(client, db, owner, make_user, cabinet_auth):
    target = await make_user(telegram_id=993020)
    headers = cabinet_auth(owner)

    missing = await client.post("/api/admin/employees", headers=headers, json={"telegram_id": 999999, "role": "analyst"})
    assert missing.status_code == 404 and missing.json()["detail"] == "employee_user_not_found"

    invalid_permission = await client.post(
        "/api/admin/employees", headers=headers,
        json={"user_id": target.id, "role": "analyst", "permissions": ["admin.unknown"]},
    )
    assert invalid_permission.status_code == 422 and invalid_permission.json()["detail"] == "invalid_admin_permission"

    scope_not_applicable = await client.post(
        "/api/admin/employees", headers=headers,
        json={"user_id": target.id, "role": "analyst", "campaign_ids": [1]},
    )
    assert scope_not_applicable.status_code == 422
    assert scope_not_applicable.json()["detail"] == "campaign_scope_not_applicable"

    campaign = await _campaign(db, "scopecheck")
    invalid_scope = await client.post(
        "/api/admin/employees", headers=headers,
        json={"user_id": target.id, "role": "partner", "campaign_ids": [campaign.id, campaign.id]},
    )
    assert invalid_scope.status_code == 422 and invalid_scope.json()["detail"] == "campaign_scope_invalid"

    unknown_scope = await client.post(
        "/api/admin/employees", headers=headers,
        json={"user_id": target.id, "role": "partner", "campaign_ids": [999999]},
    )
    assert unknown_scope.status_code == 422 and unknown_scope.json()["detail"] == "campaign_scope_invalid"

    invalid_role = await client.post(
        "/api/admin/employees", headers=headers,
        json={"user_id": target.id, "role": "superuser"},
    )
    assert invalid_role.status_code == 422

    both = await client.post(
        "/api/admin/employees", headers=headers,
        json={"user_id": target.id, "telegram_id": target.telegram_id, "role": "analyst"},
    )
    assert both.status_code == 422


async def test_administrator_has_full_access_but_cannot_manage_employees(
    client, db, owner, make_user, cabinet_auth,
):
    admin = await make_user(telegram_id=993030)
    victim = await make_user(telegram_id=993031)
    other = await make_user(telegram_id=993032)
    await _add_employee(client, owner, cabinet_auth, admin, "admin")
    await _add_employee(client, owner, cabinet_auth, victim, "analyst")
    headers = cabinet_auth(admin)

    assert (await client.get("/api/admin/employees", headers=headers)).status_code == 200
    assert (await client.get("/api/admin/users", headers=headers)).status_code == 200
    assert (await client.patch(
        "/api/admin/settings/branding", headers=headers, json={"name": "Admin Brand"},
    )).status_code == 200
    post_employee = await client.post(
        "/api/admin/employees", headers=headers, json={"user_id": other.id, "role": "analyst"},
    )
    assert post_employee.status_code == 403
    assert post_employee.json()["detail"] == "admin_permission_required"
    patch_employee = await client.patch(
        f"/api/admin/employees/{victim.id}", headers=headers, json={"role": "support"},
    )
    assert patch_employee.status_code == 403
    delete_employee = await client.delete(f"/api/admin/employees/{victim.id}", headers=headers)
    assert delete_employee.status_code == 403


async def test_analyst_can_view_sections_but_cannot_change_parameters(
    client, db, owner, make_user, cabinet_auth,
):
    analyst = await make_user(telegram_id=993040)
    target = await make_user(telegram_id=993041)
    await _add_employee(client, owner, cabinet_auth, analyst, "analyst")
    headers = cabinet_auth(analyst)

    for path in (
        "/api/admin/users", "/api/admin/plans", "/api/admin/campaigns",
        "/api/admin/support/categories", "/api/admin/support/pending-count",
        "/api/admin/settings/branding", "/api/admin/backups/jobs",
        "/api/admin/employees",
    ):
        assert (await client.get(path, headers=headers)).status_code == 200, path

    assert (await client.patch(
        "/api/admin/settings/branding", headers=headers, json={"name": "Nope"},
    )).status_code == 403
    assert (await client.post(
        "/api/admin/plans", headers=headers, json={"plan_type": "periodic", "name_ru": "X", "name_en": "X"},
    )).status_code == 403
    assert (await client.post(
        f"/api/admin/users/{target.id}/balance/adjust", headers=headers, json={"mode": "add", "amount": "1.00"},
    )).status_code == 403
    assert (await client.delete(f"/api/admin/users/{target.id}", headers=headers)).status_code == 403
    assert (await client.post("/api/admin/backups/jobs", headers=headers)).status_code == 403
    assert (await client.post(
        "/api/admin/campaigns", headers=headers, json={"name": "X", "label": "x", "bonuses": [{"type": "none"}]},
    )).status_code == 403
    assert (await client.post(
        "/api/admin/support/tickets/1/close", headers=headers,
    )).status_code == 403


async def test_developer_permissions_match_presets(client, db, owner, make_user, cabinet_auth):
    developer = await make_user(telegram_id=993050)
    await _add_employee(client, owner, cabinet_auth, developer, "developer")
    headers = cabinet_auth(developer)

    assert admin_permissions.required_permission("PATCH", "/api/admin/settings/branding") == "admin.administration.branding.manage"
    assert admin_permissions.required_permission("PATCH", "/api/admin/settings/notifications") == "admin.administration.manage"
    assert admin_permissions.required_permission("PATCH", "/api/admin/payment-providers/platega") == "admin.commerce.payment_providers.manage"
    assert admin_permissions.required_permission("POST", "/api/admin/backups/jobs") == "admin.backups.run"
    assert admin_permissions.required_permission("GET", "/api/admin/backups/files/recovery.7z") == "admin.backups.download"
    assert admin_permissions.required_permission("DELETE", "/api/admin/backups/files/recovery.7z") == "admin.backups.delete"

    assert (await client.get("/api/admin/settings/branding", headers=headers)).status_code == 200
    assert (await client.patch(
        "/api/admin/settings/branding", headers=headers, json={"name": "Blocked"},
    )).status_code == 403
    assert (await client.get("/api/admin/backups/jobs", headers=headers)).status_code == 200
    manual = await client.post("/api/admin/backups/jobs", headers=headers)
    assert manual.status_code == 409
    assert manual.json()["detail"] == "backup_password_required"
    assert (await client.get("/api/admin/backups/files/recovery.7z", headers=headers)).status_code == 403
    assert (await client.delete("/api/admin/backups/files/recovery.7z", headers=headers)).status_code == 403
    assert (await client.get("/api/admin/plans", headers=headers)).status_code == 200
    assert (await client.get("/api/admin/payment-providers", headers=headers)).status_code == 200
    assert (await client.patch(
        "/api/admin/payment-providers/platega", headers=headers, json={"enabled": False},
    )).status_code == 403
    assert (await client.get("/api/admin/employees", headers=headers)).status_code == 200
    assert (await client.get("/api/admin/users", headers=headers)).status_code == 403


async def test_support_tickets_and_read_only_user_profiles(client, db, owner, make_user, cabinet_auth):
    support = await make_user(telegram_id=993060)
    target = await make_user(telegram_id=993061, current_plan_name=None)
    await _add_employee(client, owner, cabinet_auth, support, "support")
    headers = cabinet_auth(support)

    assert (await client.get("/api/admin/support/categories", headers=headers)).status_code == 200
    assert (await client.get("/api/admin/support/pending-count", headers=headers)).status_code == 200
    assert (await client.get("/api/admin/support/tickets", headers=headers)).status_code == 200
    assert (await client.get("/api/admin/users", headers=headers)).status_code == 200
    assert (await client.get(f"/api/admin/users/{target.id}", headers=headers)).status_code == 200
    assert (await client.get(f"/api/admin/users/{target.id}/balance", headers=headers)).status_code == 200
    close_missing = await client.post("/api/admin/support/tickets/999999/close", headers=headers)
    assert close_missing.status_code == 404

    assert (await client.delete(f"/api/admin/users/{target.id}", headers=headers)).status_code == 403
    assert (await client.post(
        f"/api/admin/users/{target.id}/balance/adjust", headers=headers,
        json={"mode": "add", "amount": "10.00"},
    )).status_code == 403
    assert (await client.post(
        f"/api/admin/users/{target.id}/ban", headers=headers, json={"banned": True},
    )).status_code == 403
    assert (await client.post(
        f"/api/admin/users/{target.id}/subscription/add-days", headers=headers, json={"days": 1},
    )).status_code == 403
    assert (await client.get("/api/admin/plans", headers=headers)).status_code == 403
    assert (await client.get("/api/admin/backups/jobs", headers=headers)).status_code == 403


async def test_partner_campaign_scope_is_enforced_server_side(client, db, owner, make_user, cabinet_auth):
    first = await _campaign(db, "partnerone")
    second = await _campaign(db, "partnertwo")
    partner = await make_user(telegram_id=993070)
    await _add_employee(
        client, owner, cabinet_auth, partner, "partner", campaign_ids=[first.id],
    )
    headers = cabinet_auth(partner)

    listing = await client.get("/api/admin/campaigns", headers=headers)
    assert listing.status_code == 200
    assert [item["id"] for item in listing.json()] == [first.id]
    assert (await client.get(f"/api/admin/campaigns/{first.id}", headers=headers)).status_code == 200
    assert (await client.get(f"/api/admin/campaigns/{first.id}/statistics", headers=headers)).status_code == 200
    denied = await client.get(f"/api/admin/campaigns/{second.id}", headers=headers)
    assert denied.status_code == 403 and denied.json()["detail"] == "campaign_access_denied"
    assert (await client.patch(
        f"/api/admin/campaigns/{first.id}", headers=headers, json={"name": "Nope"},
    )).status_code == 403
    assert (await client.delete(f"/api/admin/campaigns/{first.id}", headers=headers)).status_code == 403
    assert (await client.get("/api/admin/users", headers=headers)).status_code == 403
    assert (await client.get("/api/admin/campaigns/capabilities", headers=headers)).status_code == 200

    unrestricted = await make_user(telegram_id=993071)
    await _add_employee(client, owner, cabinet_auth, unrestricted, "partner")
    all_campaigns = await client.get("/api/admin/campaigns", headers=cabinet_auth(unrestricted))
    assert {item["id"] for item in all_campaigns.json()} == {first.id, second.id}


async def test_role_change_and_deletion_take_effect_immediately(
    client, db, owner, make_user, cabinet_auth,
):
    employee = await make_user(telegram_id=993080)
    created = await _add_employee(client, owner, cabinet_auth, employee, "analyst")
    headers = cabinet_auth(employee)

    assert (await client.get("/api/admin/users", headers=headers)).status_code == 200
    assert (await client.get("/api/admin/plans", headers=headers)).status_code == 200
    changed = await client.patch(
        f"/api/admin/employees/{employee.id}", headers=cabinet_auth(owner), json={"role": "support"},
    )
    assert changed.status_code == 200
    # The same session token immediately reflects the DB lookup.
    assert (await client.get("/api/admin/users", headers=headers)).status_code == 200
    assert (await client.get("/api/admin/plans", headers=headers)).status_code == 403
    await client.delete(f"/api/admin/employees/{employee.id}", headers=cabinet_auth(owner))
    gone = await client.get("/api/admin/users", headers=headers)
    assert gone.status_code == 403
    assert gone.json()["detail"] == "Admin access required"


async def test_login_token_contains_employee_permissions(
    db, client, owner, make_user,
):
    employee = await make_user(telegram_id=993090)
    db.add(AdminEmployee(user_id=employee.id, role="support"))
    await db.commit()
    import app.services.telegram_webapp as telegram_webapp
    from unittest.mock import patch

    with patch.object(telegram_webapp, "validate_init_data", lambda value: {"id": employee.telegram_id}):
        response = await client.post(
            "/api/auth/telegram/webapp", json={"init_data": "signed", "terms_accepted": True},
        )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["is_admin"] is True
    session = telegram_auth.decode_session_token(payload["access_token"])
    assert "admin" in session["permissions"]
    assert "admin.support.reply" in session["permissions"]
    assert "admin.database" in session["permissions"]
    assert "admin.database.manage" not in session["permissions"]
    assert "admin.employees" not in session["permissions"]


async def test_every_admin_route_is_mapped_fail_closed():
    from tests.test_route_contract import collect_route_contract

    admin_routes = [
        entry for entry in collect_route_contract()
        if entry["path"].startswith("/api/admin")
    ]
    assert admin_routes
    unmapped = []
    for entry in admin_routes:
        if admin_permissions.required_permission(entry["method"], entry["path"]) is None:
            unmapped.append((entry["method"], entry["path"]))
    assert unmapped == []

async def test_administrator_cannot_delete_or_ban_owner_or_employee(
    client, db, owner, make_user, cabinet_auth,
):
    admin = await make_user(telegram_id=993095)
    staff = await make_user(telegram_id=993096)
    ordinary = await make_user(telegram_id=993097)
    await _add_employee(client, owner, cabinet_auth, admin, "admin")
    await _add_employee(client, owner, cabinet_auth, staff, "support")
    headers = cabinet_auth(admin)

    delete_staff = await client.delete(f"/api/admin/users/{staff.id}", headers=headers)
    assert delete_staff.status_code == 403
    assert delete_staff.json()["detail"] == "admin_permission_required"
    ban_staff = await client.post(
        f"/api/admin/users/{staff.id}/ban", headers=headers, json={"banned": True},
    )
    assert ban_staff.status_code == 403
    assert ban_staff.json()["detail"] == "admin_permission_required"
    delete_owner = await client.delete(f"/api/admin/users/{owner.id}", headers=headers)
    assert delete_owner.status_code == 403
    assert delete_owner.json()["detail"] == "owner_access_immutable"
    # Ordinary users remain manageable by the Administrator role.
    assert (await client.delete(f"/api/admin/users/{ordinary.id}", headers=headers)).status_code == 200


async def test_banned_staff_existing_jwt_is_rejected_and_admin_cannot_unban_staff(
    client, db, owner, make_user, cabinet_auth,
):
    admin = await make_user(telegram_id=993100)
    staff = await make_user(telegram_id=993101)
    await _add_employee(client, owner, cabinet_auth, admin, "admin")
    await _add_employee(client, owner, cabinet_auth, staff, "support")

    staff.is_banned = True
    staff.ban_reason = "owner test"
    await db.commit()

    banned_response = await client.get(
        "/api/admin/support/categories", headers=cabinet_auth(staff),
    )
    assert banned_response.status_code == 403
    assert banned_response.json()["detail"] == "user_banned"

    unban_by_admin = await client.post(
        f"/api/admin/users/{staff.id}/ban", headers=cabinet_auth(admin),
        json={"banned": False},
    )
    assert unban_by_admin.status_code == 403
    assert unban_by_admin.json()["detail"] == "admin_permission_required"
    await db.rollback()
    await db.refresh(owner)
    await db.refresh(admin)
    await db.refresh(staff)
    assert staff.is_banned is True

    unban_by_owner = await client.post(
        f"/api/admin/users/{staff.id}/ban", headers=cabinet_auth(owner),
        json={"banned": False},
    )
    assert unban_by_owner.status_code == 200
    await db.refresh(staff)
    assert staff.is_banned is False
    assert (await client.get(
        "/api/admin/support/categories", headers=cabinet_auth(staff),
    )).status_code == 200


async def test_administrator_cannot_ban_staff_via_bulk_action(
    client, db, owner, make_user, cabinet_auth, monkeypatch,
):
    admin = await make_user(telegram_id=993110)
    staff = await make_user(telegram_id=993111)
    ordinary = await make_user(telegram_id=993112)
    await _add_employee(client, owner, cabinet_auth, admin, "admin")
    await _add_employee(client, owner, cabinet_auth, staff, "support")

    class _Ctx:
        async def __aenter__(self):
            return db

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(bulk_actions, "AsyncSessionFactory", lambda: _Ctx())
    job = BulkActionJob(
        filter={}, action={"type": "ban", "params": {"reason": "bulk"}},
        actor_user_id=admin.id, status="pending",
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)
    await bulk_actions.run_bulk_action(job.id)
    await db.refresh(job)
    await db.refresh(staff)
    await db.refresh(ordinary)
    await db.refresh(owner)

    assert job.status == "completed_with_errors"
    assert job.succeeded_count == 1
    assert job.failed_count == 3
    assert staff.is_banned is False
    assert owner.is_banned is False
    assert ordinary.is_banned is True


async def test_administrator_cannot_ban_staff_via_subscription_abuse(
    client, db, owner, make_user, cabinet_auth,
):
    admin = await make_user(telegram_id=993120)
    staff = await make_user(telegram_id=993121)
    await _add_employee(client, owner, cabinet_auth, admin, "admin")
    await _add_employee(client, owner, cabinet_auth, staff, "support")
    alert = SubscriptionAbuseAlert(
        user_id=staff.id, detected_at=datetime.now(timezone.utc),
        ip_count=5, device_limit=3, status="open",
    )
    db.add(alert)
    await db.commit()

    response = await client.post(
        f"/api/admin/subscription-abuse/{alert.id}/action",
        headers=cabinet_auth(admin), json={"action": "ban"},
    )
    assert response.status_code == 403
    assert response.json()["detail"] == "admin_permission_required"
    await db.rollback()
    await db.refresh(staff)
    assert staff.is_banned is False


async def test_internal_ban_unban_endpoints_cannot_modify_staff_or_owner(
    client, db, owner, make_user, cabinet_auth, internal_auth,
):
    owner_telegram_id = owner.telegram_id
    staff = await make_user(telegram_id=993130)
    await _add_employee(client, owner, cabinet_auth, staff, "support")

    ban_staff = await client.post(
        f"/api/users/{staff.telegram_id}/ban", headers=internal_auth,
    )
    assert ban_staff.status_code == 403
    assert ban_staff.json()["detail"] == "admin_permission_required"
    await db.refresh(staff)
    assert staff.is_banned is False

    staff.is_banned = True
    await db.commit()
    await db.refresh(staff)
    unban_staff = await client.post(
        f"/api/users/{staff.telegram_id}/unban", headers=internal_auth,
    )
    assert unban_staff.status_code == 403
    assert unban_staff.json()["detail"] == "admin_permission_required"
    await db.rollback()
    await db.refresh(staff)
    assert staff.is_banned is True

    unban_owner = await client.post(
        f"/api/users/{owner_telegram_id}/unban", headers=internal_auth,
    )
    assert unban_owner.status_code == 403
    assert unban_owner.json()["detail"] == "cannot_ban_owner"
