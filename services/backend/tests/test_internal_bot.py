from decimal import Decimal

import pytest
from sqlalchemy import select

from app.api.v1.admin_campaigns import AdminCampaignCreate, create_admin_campaign
from app.config import settings
from app.models import (
    AdminBotRuntimeSettings,
    BannedTelegramId,
    Campaign,
    User,
)
from app.services.bot_runtime_settings import get_bot_runtime_settings
from app.services.runtime_settings import import_legacy_configuration, refresh_runtime_settings


async def _campaign(db, *, label="onboarding", amount="25.00") -> Campaign:
    return await create_admin_campaign(
        AdminCampaignCreate(
            name="Onboarding",
            label=label,
            bonuses=[{"type": "balance", "amount_rub": amount}],
        ),
        db=db,
    )


# ─── Runtime settings endpoint ────────────────────────────────────────────────

async def test_internal_bot_settings_require_the_internal_key(client):
    response = await client.get("/api/internal/bot/settings")
    assert response.status_code == 403


async def test_internal_bot_settings_serve_stored_values(client, db, internal_auth):
    db.add(AdminBotRuntimeSettings(id=1, stars_min_amount=250, heartbeat_interval_seconds=45))
    await db.commit()

    response = await client.get("/api/internal/bot/settings", headers=internal_auth)
    assert response.status_code == 200
    assert response.json() == {"stars_min_amount": 1, "heartbeat_interval_seconds": 45}


async def test_internal_bot_settings_fall_back_to_env_without_a_row(client, db, internal_auth):
    response = await client.get("/api/internal/bot/settings", headers=internal_auth)
    assert response.status_code == 200
    assert response.json() == {
        "stars_min_amount": 1,
        "heartbeat_interval_seconds": settings.bot_heartbeat_interval_seconds,
    }


# ─── Admin settings surface ──────────────────────────────────────────────────

async def test_admin_bot_settings_require_admin_access(client, db):
    response = await client.get("/api/admin/settings/bot")
    assert response.status_code == 401


async def test_admin_bot_settings_patch_updates_stored_values(
    client, db, internal_auth, make_user, monkeypatch, cabinet_auth
):
    admin = await make_user(telegram_id=930002)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    monkeypatch.setattr(settings, "bot_heartbeat_interval_seconds", 30)
    headers = cabinet_auth(admin)

    response = await client.get("/api/admin/settings/bot", headers=headers)
    assert response.status_code == 200
    assert response.json()["stars_min_amount"] == 1

    response = await client.patch(
        "/api/admin/settings/bot",
        headers=headers,
        json={"stars_min_amount": 500, "heartbeat_interval_seconds": 90},
    )
    assert response.status_code == 200
    assert response.json() == {
        "stars_min_amount": 1,
        "heartbeat_interval_seconds": 90,
        "updated_at": response.json()["updated_at"],
    }
    assert (await get_bot_runtime_settings(db)).stars_min_amount == 1
    assert settings.bot_heartbeat_interval_seconds == 90

    served = await client.get("/api/internal/bot/settings", headers=internal_auth)
    assert served.json() == {"stars_min_amount": 1, "heartbeat_interval_seconds": 90}


async def test_admin_bot_settings_reject_out_of_range_and_null_values(
    client, db, make_user, monkeypatch, cabinet_auth
):
    admin = await make_user(telegram_id=930003)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    headers = cabinet_auth(admin)

    for payload in (
        {"stars_min_amount": 0},
        {"stars_min_amount": 10_001},
        {"heartbeat_interval_seconds": 4},
        {"heartbeat_interval_seconds": 301},
        {"stars_min_amount": "many"},
        {"stars_min_amount": None},
        {"heartbeat_interval_seconds": None},
    ):
        response = await client.patch("/api/admin/settings/bot", headers=headers, json=payload)
        assert response.status_code == 422, payload


async def test_runtime_refresh_tracks_the_stored_heartbeat_window(db, monkeypatch):
    monkeypatch.setattr(settings, "bot_heartbeat_interval_seconds", 60)
    db.add(AdminBotRuntimeSettings(id=1, stars_min_amount=1, heartbeat_interval_seconds=20))
    await db.commit()

    await refresh_runtime_settings(db, import_legacy=False)
    assert settings.bot_heartbeat_interval_seconds == 20


async def test_legacy_import_seeds_the_untouched_row_from_env(db, monkeypatch):
    monkeypatch.setattr(settings, "bot_heartbeat_interval_seconds", 75)

    await import_legacy_configuration(db)
    await db.commit()
    row = await db.get(AdminBotRuntimeSettings, 1)
    assert row is not None
    assert row.stars_min_amount == 1
    assert row.heartbeat_interval_seconds == 75

    monkeypatch.setattr(settings, "bot_heartbeat_interval_seconds", 120)
    await import_legacy_configuration(db)
    await db.commit()
    assert (await db.get(AdminBotRuntimeSettings, 1)).heartbeat_interval_seconds == 120

    actor = User(telegram_id=930004, referral_code="ADMINACTOR1")
    db.add(actor)
    await db.flush()
    row = await db.get(AdminBotRuntimeSettings, 1)
    row.updated_by_user_id = actor.id
    await db.commit()

    monkeypatch.setattr(settings, "bot_heartbeat_interval_seconds", 150)
    await import_legacy_configuration(db)
    await db.commit()
    assert (await db.get(AdminBotRuntimeSettings, 1)).heartbeat_interval_seconds == 120


# ─── Version contract marker ──────────────────────────────────────────────────

async def test_public_version_exposes_the_bot_runtime_contract(client):
    response = await client.get("/api/version")
    assert response.status_code == 200
    payload = response.json()
    assert payload["backend"] == settings.app_version
    assert "bot-runtime-v1" in payload["contracts"]


# ─── Terms status ─────────────────────────────────────────────────────────────

async def test_terms_status_requires_the_internal_key(client):
    response = await client.get("/api/internal/bot/terms/931001")
    assert response.status_code == 403


async def test_terms_status_never_creates_a_user(client, db, internal_auth):
    response = await client.get("/api/internal/bot/terms/931001", headers=internal_auth)
    assert response.status_code == 200
    assert response.json() == {
        "user_exists": False,
        "terms_accepted": False,
        "language_code": None,
    }
    assert (await db.scalar(select(User).where(User.telegram_id == 931001))) is None


async def test_terms_status_reports_an_existing_user(client, db, internal_auth, make_user):
    user = await make_user(telegram_id=931002, language_code="en")
    user.terms_accepted_at = None
    await db.commit()

    response = await client.get("/api/internal/bot/terms/931002", headers=internal_auth)
    assert response.json() == {
        "user_exists": True,
        "terms_accepted": False,
        "language_code": "en",
    }

    user.terms_accepted_at = user.updated_at
    await db.commit()
    response = await client.get("/api/internal/bot/terms/931002", headers=internal_auth)
    assert response.json()["terms_accepted"] is True


# ─── Atomic terms acceptance ──────────────────────────────────────────────────

async def test_terms_accept_requires_the_internal_key(client):
    response = await client.post(
        "/api/internal/bot/terms/accept", json={"telegram_id": 931100}
    )
    assert response.status_code == 403


async def test_terms_accept_rejects_malformed_payloads(client, internal_auth):
    for payload in (
        {},
        {"telegram_id": "not-a-number"},
        {"telegram_id": 931100, "username": "u" * 65},
        {"telegram_id": 931100, "language_code": "russian"},
    ):
        response = await client.post("/api/internal/bot/terms/accept", headers=internal_auth, json=payload)
        assert response.status_code == 422, payload


async def test_terms_accept_creates_one_user_with_terms_and_language(
    client, db, internal_auth
):
    response = await client.post(
        "/api/internal/bot/terms/accept",
        headers=internal_auth,
        json={
            "telegram_id": 931101,
            "username": "newcomer",
            "first_name": "New",
            "last_name": "Comer",
            "language_code": "en",
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["telegram_id"] == 931101
    assert payload["username"] == "newcomer"
    assert payload["terms_accepted_at"] is not None
    assert payload["language_code"] == "en"
    assert payload["is_banned"] is False

    users = (
        await db.execute(select(User).where(User.telegram_id == 931101))
    ).scalars().all()
    assert len(users) == 1
    user = users[0]
    assert user.terms_accepted_at is not None
    assert user.language_code == "en"
    assert user.language_selected is True
    assert user.referral_code


async def test_terms_accept_is_idempotent_on_repeat(client, db, internal_auth):
    async def _accept():
        return await client.post(
            "/api/internal/bot/terms/accept",
            headers=internal_auth,
            json={"telegram_id": 931102, "language_code": "ru"},
        )

    first = await _accept()
    accepted_at = first.json()["terms_accepted_at"]
    second = await _accept()
    assert second.status_code == 200
    assert second.json()["terms_accepted_at"] == accepted_at
    users = (
        await db.execute(select(User).where(User.telegram_id == 931102))
    ).scalars().all()
    assert len(users) == 1


async def test_terms_accept_binds_referral_and_campaign(client, db, internal_auth, make_user):
    referrer = await make_user(telegram_id=931110)
    campaign = await _campaign(db)

    response = await client.post(
        "/api/internal/bot/terms/accept",
        headers=internal_auth,
        json={
            "telegram_id": 931111,
            "referral_code_used": referrer.referral_code,
            "campaign_label": campaign.label,
        },
    )
    assert response.status_code == 200

    user = await db.scalar(select(User).where(User.telegram_id == 931111))
    assert user.referred_by_id == referrer.id
    assert user.campaign_id == campaign.id
    assert user.balance == Decimal("25.00")
    assert user.terms_accepted_at is not None


async def test_terms_accept_reports_a_banned_user_instead_of_rejecting(
    client, db, internal_auth
):
    db.add(BannedTelegramId(telegram_id=931120, reason="fraud"))
    await db.commit()

    response = await client.post(
        "/api/internal/bot/terms/accept",
        headers=internal_auth,
        json={"telegram_id": 931120},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["is_banned"] is True
    assert payload["ban_reason"] == "fraud"
    assert payload["terms_accepted_at"] is not None


async def test_terms_accept_preserves_existing_referral_and_campaign(
    client, db, internal_auth, make_user
):
    referrer = await make_user(telegram_id=931130)
    campaign = await _campaign(db, label="first-campaign", amount="10.00")
    user = await make_user(telegram_id=931131)
    user.referred_by_id = referrer.id
    user.campaign_id = campaign.id
    user.balance = Decimal("10.00")
    await db.commit()

    other = await _campaign(db, label="second-campaign", amount="99.00")
    response = await client.post(
        "/api/internal/bot/terms/accept",
        headers=internal_auth,
        json={
            "telegram_id": 931131,
            "referral_code_used": user.referral_code,
            "campaign_label": other.label,
        },
    )
    assert response.status_code == 200
    await db.refresh(user)
    assert user.campaign_id == campaign.id
    assert user.balance == Decimal("10.00")
    assert user.referred_by_id == referrer.id
    assert user.terms_accepted_at is not None


async def test_terms_accept_for_an_existing_legacy_user_sets_terms(client, db, internal_auth, make_user):
    user = await make_user(telegram_id=931140, language_code="ru")
    user.language_selected = True
    await db.commit()

    response = await client.post(
        "/api/internal/bot/terms/accept",
        headers=internal_auth,
        json={"telegram_id": 931140},
    )
    assert response.status_code == 200
    await db.refresh(user)
    assert user.terms_accepted_at is not None
    assert user.language_selected is True


async def test_post_users_keeps_its_current_semantics(client, db, internal_auth):
    response = await client.post(
        "/api/users",
        headers=internal_auth,
        json={"telegram_id": 931150, "username": "legacy-flow"},
    )
    assert response.status_code == 200
    assert response.json()["terms_accepted_at"] is None
