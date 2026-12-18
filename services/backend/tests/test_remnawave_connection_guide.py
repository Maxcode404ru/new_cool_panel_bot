from uuid import UUID

import pytest
from fastapi import HTTPException

from app.api.v1 import admin_remnawave
from app.api.v1 import me_subscription as me
from app.config import settings
from app.models import AdminIntegrationSettings, ApplicationSecret, RemnawaveSettings
from app.services import remnawave
from app.services.remnawave_subpage import DEFAULT_SUBSCRIPTION_PAGE_ID


def _config(*, locales: list[str] | None = None) -> dict:
    return {
        "version": "1",
        "locales": locales or ["en", "ru"],
        "uiConfig": {
            "subscriptionInfoBlockType": "expanded",
            "installationGuidesBlockType": "cards",
        },
        "platforms": {},
        "baseTranslations": {},
        "svgLibrary": {},
    }


async def test_connection_guide_uses_default_id_and_returns_live_config(db, make_user, monkeypatch):
    user = await make_user(
        telegram_id=700000001,
        language_code="ru",
        subscription_url="https://sub.example/abc",
        remnawave_username="ttx42",
    )
    requested_ids: list[str] = []

    async def get_page(page_id: str):
        requested_ids.append(page_id)
        return {"uuid": page_id, "name": "Default", "config": _config()}

    async def resolve_user(*_args, **_kwargs):
        return user

    monkeypatch.setattr(me, "_get_session_user", resolve_user)
    monkeypatch.setattr(me.remnawave, "get_subscription_page_config", get_page)

    result = await me.get_me_connection_guide(locale="ru", session={}, db=db)

    assert requested_ids == [DEFAULT_SUBSCRIPTION_PAGE_ID]
    assert result.page_id == UUID(DEFAULT_SUBSCRIPTION_PAGE_ID)
    assert result.page_name == "Default"
    assert result.requested_locale == "ru"
    assert result.locale == "ru"
    assert result.available_locales == ["en", "ru"]
    assert result.subscription_url == "https://sub.example/abc"
    assert result.subscription_username == "ttx42"
    assert result.config["platforms"] == {}


async def test_connection_guide_falls_back_to_configured_locale(db, make_user, monkeypatch):
    user = await make_user(telegram_id=700000002, language_code="en")

    async def resolve_user(*_args, **_kwargs):
        return user

    async def get_page(_page_id: str):
        return {"uuid": DEFAULT_SUBSCRIPTION_PAGE_ID, "name": "Russian only", "config": _config(locales=["ru"])}

    monkeypatch.setattr(me, "_get_session_user", resolve_user)
    monkeypatch.setattr(me.remnawave, "get_subscription_page_config", get_page)

    result = await me.get_me_connection_guide(locale="en", session={}, db=db)

    assert result.requested_locale == "en"
    assert result.locale == "ru"
    assert result.available_locales == ["ru"]


async def test_connection_guide_maps_missing_remnawave_page_to_404(db, make_user, monkeypatch):
    user = await make_user(telegram_id=700000003)

    async def resolve_user(*_args, **_kwargs):
        return user

    async def missing_page(_page_id: str):
        raise remnawave.RemnawaveNotFound("missing")

    monkeypatch.setattr(me, "_get_session_user", resolve_user)
    monkeypatch.setattr(me.remnawave, "get_subscription_page_config", missing_page)

    with pytest.raises(HTTPException) as exc_info:
        await me.get_me_connection_guide(locale="ru", session={}, db=db)

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail == "subscription_page_not_found"


async def test_admin_remnawave_settings_default_and_update(db, monkeypatch):
    monkeypatch.setattr(settings, "remnawave_url", "https://panel.example.test")
    monkeypatch.setattr(settings, "remnawave_api_key", "configured-key")
    default = await admin_remnawave.get_admin_remnawave_settings(db)
    assert str(default.subscription_page_id) == DEFAULT_SUBSCRIPTION_PAGE_ID
    assert default.is_default is True

    selected = UUID("11111111-1111-1111-1111-111111111111")
    fetched: list[str] = []

    async def get_page(page_id: str):
        fetched.append(page_id)
        return {"uuid": page_id, "name": "Custom", "config": _config()}

    monkeypatch.setattr(admin_remnawave.remnawave, "get_subscription_page_config", get_page)
    result = await admin_remnawave.update_admin_remnawave_settings(
        admin_remnawave.AdminRemnawaveSettingsUpdate(subscription_page_id=selected),
        db=db,
        session={},
    )

    assert fetched == [str(selected)]
    assert result.subscription_page_id == selected
    assert result.is_default is False
    row = await db.get(RemnawaveSettings, 1)
    assert row is not None
    assert row.subscription_page_id == str(selected)


async def test_admin_remnawave_settings_rejects_missing_page(db, monkeypatch):
    monkeypatch.setattr(settings, "remnawave_url", "https://panel.example.test")
    monkeypatch.setattr(settings, "remnawave_api_key", "configured-key")

    async def missing_page(_page_id: str):
        raise remnawave.RemnawaveNotFound("missing")

    monkeypatch.setattr(admin_remnawave.remnawave, "get_subscription_page_config", missing_page)

    with pytest.raises(HTTPException) as exc_info:
        await admin_remnawave.update_admin_remnawave_settings(
            admin_remnawave.AdminRemnawaveSettingsUpdate(
                subscription_page_id=UUID("22222222-2222-2222-2222-222222222222")
            ),
            db=db,
            session={},
        )

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail == "subscription_page_not_found"


async def test_admin_remnawave_settings_saves_url_without_calling_incomplete_panel(db, monkeypatch):
    monkeypatch.setattr(settings, "remnawave_url", "")
    monkeypatch.setattr(settings, "remnawave_api_key", "")

    async def unexpected_call(_page_id: str):
        raise AssertionError("incomplete Remnawave settings must not call the panel")

    monkeypatch.setattr(admin_remnawave.remnawave, "get_subscription_page_config", unexpected_call)

    result = await admin_remnawave.update_admin_remnawave_settings(
        admin_remnawave.AdminRemnawaveSettingsUpdate(remnawave_url="https://panel.example.test"),
        db=db,
        session={},
    )

    assert result.remnawave_url == "https://panel.example.test"
    assert result.api_key_configured is False
    integration = await db.get(AdminIntegrationSettings, 1)
    assert integration is not None
    assert integration.remnawave_url == "https://panel.example.test"


async def test_admin_remnawave_settings_clears_api_key_without_panel(db, monkeypatch):
    monkeypatch.setattr(settings, "remnawave_url", "https://panel.example.test")
    monkeypatch.setattr(settings, "remnawave_api_key", "stale-key")
    db.add(AdminIntegrationSettings(id=1, remnawave_url="https://panel.example.test"))
    await db.commit()

    async def unexpected_call(_page_id: str):
        raise AssertionError("clearing Remnawave settings must not call the panel")

    monkeypatch.setattr(admin_remnawave.remnawave, "get_subscription_page_config", unexpected_call)

    result = await admin_remnawave.update_admin_remnawave_settings(
        admin_remnawave.AdminRemnawaveSettingsUpdate(api_key=""),
        db=db,
        session={},
    )

    assert result.remnawave_url == "https://panel.example.test"
    assert result.api_key_configured is False
    integration = await db.get(AdminIntegrationSettings, 1)
    assert integration is not None
    assert integration.remnawave_url == "https://panel.example.test"
    secret = await db.get(ApplicationSecret, "remnawave_api_key")
    assert secret is not None
    assert secret.ciphertext is None
    assert settings.remnawave_url == "https://panel.example.test"
    assert settings.remnawave_api_key == ""
