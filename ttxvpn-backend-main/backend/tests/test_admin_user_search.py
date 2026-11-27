from datetime import datetime, timezone

from app.config import settings
from app.models import ExternalLogin
from app.services.user_service import link_external_login


async def test_admin_user_search_matches_identity_fragments_and_external_email(db, make_user):
    from app.api.v1.admin_users import list_admin_users

    user = await make_user(telegram_id=801008, username="CaseSensitiveName", first_name="Alex")
    db.add(ExternalLogin(
        provider="github",
        provider_subject="github-801008",
        user_id=user.id,
        email="fragment@example.test",
    ))
    await db.commit()

    by_username = await list_admin_users(query="@casesensitivename", page=1, page_size=30, db=db)
    assert [item.id for item in by_username.items] == [user.id]
    by_email = await list_admin_users(query="FRAGMENT@EXAMPLE", page=1, page_size=30, db=db)
    assert [item.id for item in by_email.items] == [user.id]
    by_numeric_fragment = await list_admin_users(query="1008", page=1, page_size=30, db=db)
    assert user.id in [item.id for item in by_numeric_fragment.items]


async def test_admin_user_responses_include_preferred_openid_identity(db, make_user):
    from app.api.v1.admin_users import get_admin_user_card, list_admin_users

    user = await make_user()
    await link_external_login(
        db,
        user,
        "google",
        "google-admin-identity",
        email="google@example.test",
        email_verified=True,
        display_name="Google Admin Name",
    )
    await link_external_login(
        db,
        user,
        "yandex",
        "yandex-admin-identity",
        email="yandex@example.test",
        email_verified=True,
        display_name="Yandex Admin Name",
    )

    listed = await list_admin_users(query="Yandex Admin Name", page=1, page_size=30, db=db)
    assert listed.total == 1
    assert listed.items[0].openid_display_name == "Google Admin Name"
    assert listed.items[0].openid_email == "google@example.test"

    detail = await get_admin_user_card(user.id, db=db)
    assert detail.telegram_id is None
    assert detail.openid_display_name == "Google Admin Name"
    assert detail.openid_email == "google@example.test"


async def test_admin_users_endpoint_handles_external_only_users_and_empty_results(
    client, db, make_user, cabinet_auth, monkeypatch
):
    admin = await make_user(telegram_id=801009)
    external_only = await make_user(username="openid-only")
    await link_external_login(db, external_only, "yandex", "yandex-admin-list-user")
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))

    for page_size in (30, 50, 100):
        headers = cabinet_auth(admin)
        for params in (
            {"page": 1, "page_size": page_size},
            {"query": "@openid-only", "page": 1, "page_size": page_size},
            {"query": "not-found-admin-user", "page": 1, "page_size": page_size},
        ):
            response = await client.get("/api/admin/users", params=params, headers=headers)
            assert response.status_code == 200
            payload = response.json()
            assert payload["page_size"] == page_size

    filtered = await client.get(
        "/api/admin/users",
        params={"query": "@openid-only", "page": 1, "page_size": 30},
        headers=cabinet_auth(admin),
    )
    assert filtered.json()["items"][0]["telegram_id"] is None

    empty = await client.get(
        "/api/admin/users",
        params={"query": "not-found-admin-user", "page": 1, "page_size": 30},
        headers=cabinet_auth(admin),
    )
    assert empty.json()["items"] == []
    assert empty.json()["total"] == 0


async def test_admin_responses_do_not_report_unlinked_users_as_bot_blocked(
    client, make_user, cabinet_auth, monkeypatch
):
    blocked_at = datetime.now(timezone.utc)
    admin = await make_user(telegram_id=801010)
    openid_only = await make_user(username="openid-blocked", bot_blocked_at=blocked_at)
    linked_blocked = await make_user(telegram_id=801011, bot_blocked_at=blocked_at)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    headers = cabinet_auth(admin)

    summary = await client.get("/api/admin/users/summary", headers=headers)
    assert summary.status_code == 200
    assert summary.json()["bot_blocked"] == 1

    listing = await client.get(
        "/api/admin/users", params={"page": 1, "page_size": 30}, headers=headers
    )
    assert listing.status_code == 200
    items = {item["id"]: item for item in listing.json()["items"]}
    assert items[openid_only.id]["bot_blocked"] is False
    assert items[linked_blocked.id]["bot_blocked"] is True

    card = await client.get(f"/api/admin/users/{openid_only.id}", headers=headers)
    assert card.status_code == 200
    assert card.json()["telegram_id"] is None
    assert card.json()["bot_blocked"] is False
