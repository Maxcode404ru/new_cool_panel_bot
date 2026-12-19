import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.api.v1.system import (
    ServiceVersionReportRequest,
    report_service_version,
)
from app.api.v1.version import get_public_version
from app.config import settings
from app.models import AdminUpdateRepository


async def test_service_version_report_recalculates_known_release_state(db):
    db.add(AdminUpdateRepository(
        service="frontend",
        repository="MXLXTXFF/ttxvpn-frontend",
        branch="main",
        enabled=True,
        check_interval_hours=24,
        latest_release_tag="v1.3.0",
        update_available=False,
    ))
    await db.commit()

    output = await report_service_version(
        ServiceVersionReportRequest(service="frontend", version="1.2.0"), db=db
    )

    assert output.current_version == "1.2.0"
    assert output.latest_release_tag == "v1.3.0"
    assert output.update_available is True
    row = await db.get(AdminUpdateRepository, "frontend")
    assert row.current_version == "1.2.0"


async def test_service_version_report_creates_missing_repository_state(db):
    output = await report_service_version(
        ServiceVersionReportRequest(service="bot", version="1.2.0"), db=db
    )

    assert output.service == "bot"
    assert output.current_version == "1.2.0"
    row = await db.scalar(
        select(AdminUpdateRepository).where(AdminUpdateRepository.service == "bot")
    )
    assert row is not None
    assert row.repository == "MXLXTXFF/ttxvpn"
    assert row.update_command is None


async def test_service_version_report_rejects_invalid_version(db):
    with pytest.raises(HTTPException) as invalid:
        await report_service_version(
            ServiceVersionReportRequest(service="bot", version="latest"), db=db
        )
    assert invalid.value.detail == "invalid_service_version"


async def test_service_version_report_is_internal_http_contract(db, client, internal_auth):
    response = await client.post(
        "/api/system/version",
        headers=internal_auth,
        json={"service": "frontend", "version": "1.2.0"},
    )
    assert response.status_code == 200
    assert response.json() == {
        "service": "frontend",
        "current_version": "1.2.0",
        "latest_release_tag": None,
        "update_available": False,
    }


async def test_public_version_returns_backend_application_version():
    version = await get_public_version()
    assert version.backend == settings.app_version


def test_app_version_cannot_be_overridden_by_environment(monkeypatch):
    from app.config import Settings
    from app.version import APP_VERSION

    monkeypatch.setenv("APP_VERSION", "9.9.9")
    fresh = Settings(_env_file=None)
    assert fresh.app_version == APP_VERSION
