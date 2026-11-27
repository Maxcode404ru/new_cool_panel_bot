import httpx
import pytest
from fastapi import HTTPException

from app.api.v1.admin_settings import (
    AdminUpdateRepositoryUpdate,
    AdminUpdateSettingsUpdate,
    update_admin_update_settings,
)
from app.config import settings
from app.services.update_tracking import (
    build_update_command,
    fetch_latest_release,
    is_update_available,
    validate_repository,
    validate_version,
)


async def test_admin_update_settings_reject_repository_url_and_build_safe_command(db, make_user):
    user = await make_user(telegram_id=801002)
    session = {"user_id": user.id}
    with pytest.raises(HTTPException) as invalid:
        await update_admin_update_settings(
            AdminUpdateSettingsUpdate(repositories=[
                AdminUpdateRepositoryUpdate(
                    service="backend", repository="https://github.com/MXLXTXFF/ttxvpn-backend"
                )
            ]),
            db=db,
            session=session,
        )
    assert invalid.value.detail == "invalid_github_repository"

    output = await update_admin_update_settings(
        AdminUpdateSettingsUpdate(repositories=[
            AdminUpdateRepositoryUpdate(
                service="backend", repository="MXLXTXFF/ttxvpn-backend", branch="release/1.2"
            )
        ]),
        db=db,
        session=session,
    )
    backend = next(item for item in output.repositories if item.service == "backend")
    assert backend.update_command == (
        "cd /opt/ttxvpn-backend && git pull --ff-only origin release/1.2 && docker compose up -d --build"
    )
    assert "https://" not in backend.update_command
    assert validate_repository("MXLXTXFF/ttxvpn-backend") == "MXLXTXFF/ttxvpn-backend"
    with pytest.raises(ValueError):
        build_update_command("backend", "release/../../main")


async def test_github_release_version_comparison_and_public_repository_read(monkeypatch):
    monkeypatch.setattr(settings, "github_api_token", "")
    assert is_update_available("1.2.0", "v1.3.0")
    assert not is_update_available("1.3.0", "v1.2.0")
    assert not is_update_available(None, "v1.3.0")

    class Response:
        status_code = 200

        def json(self):
            return {
                "tag_name": "v1.4.0",
                "html_url": "https://github.com/MXLXTXFF/ttxvpn-backend/releases/tag/v1.4.0",
            }

    async def fake_get(self, url, headers):
        assert headers["Accept"] == "application/vnd.github+json"
        assert "Authorization" not in headers
        return Response()

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    release = await fetch_latest_release("MXLXTXFF/ttxvpn-backend")
    assert release is not None
    assert release.tag == "v1.4.0"


async def test_github_release_check_sends_bearer_token_to_private_repository(monkeypatch):
    monkeypatch.setattr(settings, "github_api_token", "github-read-token")
    calls: list[str] = []

    class RepositoryResponse:
        status_code = 200

    class ReleaseResponse:
        status_code = 200

        def json(self):
            return {
                "tag_name": "v1.4.0",
                "html_url": "https://github.com/MXLXTXFF/ttxvpn-backend/releases/tag/v1.4.0",
            }

    async def fake_get(self, url, headers):
        calls.append(url)
        assert headers["Authorization"] == "Bearer github-read-token"
        return ReleaseResponse() if url.endswith("/releases/latest") else RepositoryResponse()

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    release = await fetch_latest_release("MXLXTXFF/ttxvpn-backend")
    assert release is not None
    assert calls == [
        "https://api.github.com/repos/MXLXTXFF/ttxvpn-backend",
        "https://api.github.com/repos/MXLXTXFF/ttxvpn-backend/releases/latest",
    ]


async def test_github_release_check_reports_missing_token_for_private_repository(monkeypatch):
    monkeypatch.setattr(settings, "github_api_token", "")

    class NotFoundResponse:
        status_code = 404

    async def fake_get(self, url, headers):
        return NotFoundResponse()

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    with pytest.raises(RuntimeError, match="github_token_required"):
        await fetch_latest_release("MXLXTXFF/ttxvpn-backend")


async def test_github_release_check_returns_none_when_published_release_is_missing(monkeypatch):
    class RepositoryResponse:
        status_code = 200

    class MissingReleaseResponse:
        status_code = 404

    async def fake_get(self, url, headers):
        return MissingReleaseResponse() if url.endswith("/releases/latest") else RepositoryResponse()

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    assert await fetch_latest_release("MXLXTXFF/ttxvpn-backend") is None


async def test_github_release_check_reports_authentication_failure(monkeypatch):
    monkeypatch.setattr(settings, "github_api_token", "expired-token")

    class UnauthorizedResponse:
        status_code = 401

    async def fake_get(self, url, headers):
        return UnauthorizedResponse()

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    with pytest.raises(RuntimeError, match="github_auth_failed"):
        await fetch_latest_release("MXLXTXFF/ttxvpn-backend")


def test_service_version_validation_accepts_release_style_versions_and_rejects_commands():
    assert validate_version("v1.2.3-rc.1") == "v1.2.3-rc.1"
    assert validate_version("1.2") == "1.2"
    with pytest.raises(ValueError, match="invalid_service_version"):
        validate_version("1.2.3; docker compose down")
