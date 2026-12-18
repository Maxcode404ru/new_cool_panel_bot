import types
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.v1.admin_settings import (
    AdminUpdateRepositoryUpdate,
    AdminUpdateSettingsUpdate,
    get_admin_update_settings,
    update_admin_update_settings,
)
from app.api.v1.system import ServiceVersionReportRequest, report_service_version
from app.config import settings
from app.models import AdminNotificationSettings, AdminUpdateRepository, UpdateReleaseNotification
from app.services import update_tracking
from app.services.runtime_settings import refresh_runtime_settings
from app.services.secret_encryption import SecretCategory
from app.services.secret_store import set_secret
from app.services.update_tracking import (
    ALLOWED_SERVICES,
    LEGACY_NOTIFICATION_REASON,
    PROJECT_REPOSITORY,
    UPDATE_SETTINGS_CONFLICT,
    _persist_project_check,
    _shared_state,
    classify_service_version,
    fetch_latest_release,
    get_repository_snapshots,
    is_update_available,
    normalize_update_settings,
    parse_stable_version,
    run_update_checks,
    validate_version,
)

LEGACY_REPOSITORIES = {
    "frontend": "MXLXTXFF/ttxvpn-frontend",
    "backend": "MXLXTXFF/ttxvpn-backend",
    "bot": "MXLXTXFF/ttxvpn-bot",
}


@pytest_asyncio.fixture
async def update_factory(db, monkeypatch):
    from sqlalchemy.pool import NullPool
    from sqlalchemy.ext.asyncio import create_async_engine

    test_url = settings.database_url.rsplit("/", 1)[0] + "/ttxvpn_test"
    engine = create_async_engine(test_url, poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    monkeypatch.setattr(update_tracking, "AsyncSessionFactory", factory)
    yield factory
    await engine.dispose()


def _legacy_command(service: str) -> str:
    return f"cd /opt/ttxvpn-{service} && git pull --ff-only origin main && docker compose up -d --build"


async def _seed_058_rows(db) -> None:
    for service in ALLOWED_SERVICES:
        db.add(
            AdminUpdateRepository(
                service=service,
                repository=LEGACY_REPOSITORIES[service],
                branch="main",
                enabled=True,
                check_interval_hours=24,
                update_available=False,
            )
        )
    await db.commit()


async def _seed_legacy_rows(
    db,
    *,
    enabled=(True, True, True),
    intervals=(24, 24, 24),
    versions=(None, None, None),
    latest="v2.5.0",
) -> None:
    for service, service_enabled, interval, version in zip(ALLOWED_SERVICES, enabled, intervals, versions):
        db.add(
            AdminUpdateRepository(
                service=service,
                repository=LEGACY_REPOSITORIES[service],
                branch="main",
                enabled=service_enabled,
                check_interval_hours=interval,
                current_version=version,
                last_checked_at=datetime.now(timezone.utc),
                last_release_tag="v2.4.0",
                last_release_url=f"https://github.com/{LEGACY_REPOSITORIES[service]}/releases/tag/v2.4.0",
                latest_release_tag=latest,
                latest_release_url=f"https://github.com/{LEGACY_REPOSITORIES[service]}/releases/tag/{latest}",
                update_available=True,
                update_command=_legacy_command(service),
                last_error="github_unavailable",
            )
        )
    await db.commit()


async def _rows(db) -> dict[str, AdminUpdateRepository]:
    result = await db.execute(select(AdminUpdateRepository))
    return {row.service: row for row in result.scalars().all()}


def _notification_settings(chat: str | None = "12345"):
    return types.SimpleNamespace(events={"update_available": True}, notification_chat=chat)


# ─── API contract and validation ─────────────────────────────────────────────


async def test_admin_update_settings_reject_repository_url(db, make_user):
    user = await make_user(telegram_id=801002)
    with pytest.raises(HTTPException) as invalid:
        await update_admin_update_settings(
            AdminUpdateSettingsUpdate(repositories=[
                AdminUpdateRepositoryUpdate(
                    service="backend", repository="https://github.com/MXLXTXFF/ttxvpn"
                )
            ]),
            db=db,
            session={"user_id": user.id},
        )
    assert invalid.value.detail == "invalid_github_repository"


async def test_admin_update_settings_requires_all_three_services(db, make_user):
    user = await make_user(telegram_id=801003)
    with pytest.raises(HTTPException) as incomplete:
        await update_admin_update_settings(
            AdminUpdateSettingsUpdate(repositories=[
                AdminUpdateRepositoryUpdate(service="backend", repository=PROJECT_REPOSITORY)
            ]),
            db=db,
            session={"user_id": user.id},
        )
    assert incomplete.value.detail == "incomplete_update_services"


async def test_admin_update_settings_rejects_malicious_branch(db, make_user):
    user = await make_user(telegram_id=801004)
    with pytest.raises(HTTPException) as invalid:
        await update_admin_update_settings(
            AdminUpdateSettingsUpdate(repositories=[
                AdminUpdateRepositoryUpdate(
                    service=service, repository=PROJECT_REPOSITORY, branch="release/../../main"
                )
                for service in ALLOWED_SERVICES
            ]),
            db=db,
            session={"user_id": user.id},
        )
    assert invalid.value.detail == "invalid_git_branch"


async def test_admin_update_settings_unified_patch_never_returns_command(db, make_user):
    user = await make_user(telegram_id=801005)
    output = await update_admin_update_settings(
        AdminUpdateSettingsUpdate(repositories=[
            AdminUpdateRepositoryUpdate(
                service=service,
                repository=PROJECT_REPOSITORY,
                branch="main",
                enabled=True,
                check_interval_hours=12,
            )
            for service in ALLOWED_SERVICES
        ]),
        db=db,
        session={"user_id": user.id},
    )
    assert {item.repository for item in output.repositories} == {PROJECT_REPOSITORY}
    assert {item.enabled for item in output.repositories} == {True}
    assert {item.check_interval_hours for item in output.repositories} == {12}
    assert {item.update_command for item in output.repositories} == {None}
    assert {item.version_status for item in output.repositories} == {"unknown"}


async def test_admin_update_settings_legacy_repository_values_are_validated_not_persisted(db, make_user):
    user = await make_user(telegram_id=801006)
    output = await update_admin_update_settings(
        AdminUpdateSettingsUpdate(repositories=[
            AdminUpdateRepositoryUpdate(
                service=service,
                repository=LEGACY_REPOSITORIES[service],
                branch="main",
                enabled=True,
                check_interval_hours=24,
            )
            for service in ALLOWED_SERVICES
        ]),
        db=db,
        session={"user_id": user.id},
    )
    assert {item.repository for item in output.repositories} == {PROJECT_REPOSITORY}
    rows = await _rows(db)
    assert {row.repository for row in rows.values()} == {PROJECT_REPOSITORY}
    assert {row.update_command for row in rows.values()} == {None}


async def test_admin_update_settings_conflicting_legacy_values_disable_checks(db, make_user):
    user = await make_user(telegram_id=801007)
    output = await update_admin_update_settings(
        AdminUpdateSettingsUpdate(repositories=[
            AdminUpdateRepositoryUpdate(service="frontend", repository=PROJECT_REPOSITORY, enabled=True, check_interval_hours=24),
            AdminUpdateRepositoryUpdate(service="backend", repository=PROJECT_REPOSITORY, enabled=False, check_interval_hours=48),
            AdminUpdateRepositoryUpdate(service="bot", repository=PROJECT_REPOSITORY, enabled=True, check_interval_hours=6),
        ]),
        db=db,
        session={"user_id": user.id},
    )
    assert {item.enabled for item in output.repositories} == {False}
    assert {item.check_interval_hours for item in output.repositories} == {48}
    assert {item.last_error for item in output.repositories} == {UPDATE_SETTINGS_CONFLICT}


async def test_admin_update_settings_conflict_never_lowers_existing_interval(db, make_user):
    user = await make_user(telegram_id=801010)
    await update_admin_update_settings(
        AdminUpdateSettingsUpdate(repositories=[
            AdminUpdateRepositoryUpdate(service=service, repository=PROJECT_REPOSITORY, enabled=True, check_interval_hours=72)
            for service in ALLOWED_SERVICES
        ]),
        db=db,
        session={"user_id": user.id},
    )
    output = await update_admin_update_settings(
        AdminUpdateSettingsUpdate(repositories=[
            AdminUpdateRepositoryUpdate(service="frontend", repository=PROJECT_REPOSITORY, enabled=True, check_interval_hours=6),
            AdminUpdateRepositoryUpdate(service="backend", repository=PROJECT_REPOSITORY, enabled=False, check_interval_hours=24),
            AdminUpdateRepositoryUpdate(service="bot", repository=PROJECT_REPOSITORY, enabled=True, check_interval_hours=48),
        ]),
        db=db,
        session={"user_id": user.id},
    )
    assert {item.enabled for item in output.repositories} == {False}
    assert {item.check_interval_hours for item in output.repositories} == {72}
    assert {item.last_error for item in output.repositories} == {UPDATE_SETTINGS_CONFLICT}


async def test_admin_update_settings_requires_admin(client, db, make_user, cabinet_auth):
    unauthenticated = await client.get("/api/admin/settings/updates")
    assert unauthenticated.status_code == 401

    user = await make_user(telegram_id=801008)
    forbidden = await client.get("/api/admin/settings/updates", headers=cabinet_auth(user))
    assert forbidden.status_code == 403


async def test_admin_update_settings_routes_return_unified_view(client, db, make_user, cabinet_auth, monkeypatch):
    user = await make_user(telegram_id=801009)
    monkeypatch.setattr(settings, "owner_id", str(user.telegram_id))
    await _seed_legacy_rows(db)

    response = await client.get("/api/admin/settings/updates", headers=cabinet_auth(user))
    assert response.status_code == 200
    payload = response.json()
    assert {item["repository"] for item in payload["repositories"]} == {PROJECT_REPOSITORY}
    assert {item["update_command"] for item in payload["repositories"]} == {None}

    patch = await client.patch(
        "/api/admin/settings/updates",
        headers=cabinet_auth(user),
        json={
            "repositories": [
                {
                    "service": service,
                    "repository": LEGACY_REPOSITORIES[service],
                    "branch": "main",
                    "enabled": True,
                    "check_interval_hours": 24,
                }
                for service in ALLOWED_SERVICES
            ]
        },
    )
    assert patch.status_code == 200
    assert {item["repository"] for item in patch.json()["repositories"]} == {PROJECT_REPOSITORY}
    assert {item["latest_release_tag"] for item in patch.json()["repositories"]} == {None}
    rows = await _rows(db)
    assert {row.repository for row in rows.values()} == {PROJECT_REPOSITORY}
    assert {row.update_command for row in rows.values()} == {None}
    assert {row.latest_release_tag for row in rows.values()} == {None}
    assert {row.last_release_tag for row in rows.values()} == {None}


async def test_admin_update_settings_get_never_exposes_legacy_repository_or_command(db):
    await _seed_legacy_rows(db)
    output = await get_admin_update_settings(db=db)
    assert {item.repository for item in output.repositories} == {PROJECT_REPOSITORY}
    assert {item.branch for item in output.repositories} == {"main"}
    assert {item.update_command for item in output.repositories} == {None}
    assert {item.latest_release_tag for item in output.repositories} == {None}
    assert {item.last_checked_at for item in output.repositories} == {None}


# ─── GitHub release reading and lineage ─────────────────────────────────────


async def test_github_release_version_comparison_and_public_repository_read(monkeypatch):
    monkeypatch.setattr(settings, "github_api_token", "")
    assert is_update_available("1.0.0", "v1.0.1")
    assert not is_update_available("1.0.1", "v1.0.0")
    assert not is_update_available(None, "v1.3.0")
    assert not is_update_available("2.5.0", "v1.3.0")

    class Response:
        status_code = 200

        def json(self):
            return {
                "tag_name": "v1.0.1",
                "html_url": "https://github.com/MXLXTXFF/ttxvpn/releases/tag/v1.0.1",
            }

    async def fake_get(self, url, headers):
        assert headers["Accept"] == "application/vnd.github+json"
        assert "Authorization" not in headers
        return Response()

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    release = await fetch_latest_release(PROJECT_REPOSITORY)
    assert release is not None
    assert release.tag == "v1.0.1"
    assert not release.unstable


async def test_github_release_check_sends_bearer_token_to_private_repository(monkeypatch):
    monkeypatch.setattr(settings, "github_api_token", "github-read-token")
    calls: list[str] = []

    class RepositoryResponse:
        status_code = 200

    class ReleaseResponse:
        status_code = 200

        def json(self):
            return {
                "tag_name": "v1.0.1",
                "html_url": "https://github.com/MXLXTXFF/ttxvpn/releases/tag/v1.0.1",
            }

    async def fake_get(self, url, headers):
        calls.append(url)
        assert headers["Authorization"] == "Bearer github-read-token"
        return ReleaseResponse() if url.endswith("/releases/latest") else RepositoryResponse()

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    release = await fetch_latest_release(PROJECT_REPOSITORY)
    assert release is not None
    assert calls == [
        f"https://api.github.com/repos/{PROJECT_REPOSITORY}",
        f"https://api.github.com/repos/{PROJECT_REPOSITORY}/releases/latest",
    ]


async def test_github_release_check_reports_missing_token_for_private_repository(monkeypatch):
    monkeypatch.setattr(settings, "github_api_token", "")

    class NotFoundResponse:
        status_code = 404

    async def fake_get(self, url, headers):
        return NotFoundResponse()

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    with pytest.raises(RuntimeError, match="github_token_required"):
        await fetch_latest_release(PROJECT_REPOSITORY)


async def test_github_release_check_reports_unavailable_private_repository(monkeypatch):
    monkeypatch.setattr(settings, "github_api_token", "synthetic-read-token")

    class NotFoundResponse:
        status_code = 404

    async def fake_get(self, url, headers):
        return NotFoundResponse()

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    with pytest.raises(RuntimeError, match="github_repository_unavailable"):
        await fetch_latest_release(PROJECT_REPOSITORY)


async def test_github_release_check_returns_none_when_published_release_is_missing(monkeypatch):
    class RepositoryResponse:
        status_code = 200

    class MissingReleaseResponse:
        status_code = 404

    async def fake_get(self, url, headers):
        return MissingReleaseResponse() if url.endswith("/releases/latest") else RepositoryResponse()

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    assert await fetch_latest_release(PROJECT_REPOSITORY) is None


@pytest.mark.parametrize(
    ("status_code", "expected"),
    [(401, "github_auth_failed"), (403, "github_unavailable"), (429, "github_unavailable"), (500, "github_unavailable")],
)
async def test_github_release_check_distinguishes_status_errors(monkeypatch, status_code, expected):
    class RepositoryResponse:
        status_code = 200

    class ErrorResponse:
        pass

    ErrorResponse.status_code = status_code

    async def fake_get(self, url, headers):
        return ErrorResponse() if url.endswith("/releases/latest") else RepositoryResponse()

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    with pytest.raises(RuntimeError, match=expected):
        await fetch_latest_release(PROJECT_REPOSITORY)


async def test_github_release_check_rejects_invalid_json(monkeypatch):
    class RepositoryResponse:
        status_code = 200

    class InvalidResponse:
        status_code = 200

        def json(self):
            raise ValueError("invalid json")

    async def fake_get(self, url, headers):
        return InvalidResponse() if url.endswith("/releases/latest") else RepositoryResponse()

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    with pytest.raises(RuntimeError, match="github_response_invalid"):
        await fetch_latest_release(PROJECT_REPOSITORY)


async def test_github_release_check_marks_draft_and_prerelease_unstable(monkeypatch):
    class Response:
        status_code = 200

        def json(self):
            return {"tag_name": "v1.1.0-rc.1", "html_url": None, "prerelease": True}

    async def fake_get(self, url, headers):
        return Response()

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    release = await fetch_latest_release(PROJECT_REPOSITORY)
    assert release is not None and release.unstable


def test_service_version_validation_accepts_release_style_versions_and_rejects_commands():
    assert validate_version("v1.2.3-rc.1") == "v1.2.3-rc.1"
    assert validate_version("1.2") == "1.2"
    with pytest.raises(ValueError, match="invalid_service_version"):
        validate_version("1.2.3; docker compose down")


def test_classify_service_version_respects_release_lineage():
    assert classify_service_version("1.0.0", "v1.0.0") == "current"
    assert classify_service_version("1.0.0", "v1.0.1") == "outdated"
    assert classify_service_version("1.0.2", "v1.0.1") == "ahead"
    assert classify_service_version("2.5.0", "v1.0.1") == "legacy"
    assert classify_service_version("3.1.0", "v2.0.0") == "legacy"
    assert classify_service_version("1.0.0", "v2.5.0") == "unknown"
    assert classify_service_version(None, "v1.0.1") == "unknown"
    assert classify_service_version("1.0.0", None) == "unknown"
    assert classify_service_version("1.0.0", "nightly") == "unknown"
    assert parse_stable_version("v1.2.3") == (1, 2, 3)
    assert parse_stable_version("1.2.3-rc.1") is None


def test_classify_service_version_without_a_release_keeps_legacy_services_legacy():
    # No stable release exists yet: the old service lines are still legacy,
    # while the project line has nothing to compare with.
    assert classify_service_version("2.3.3", None) == "legacy"
    assert classify_service_version("2.5.0", None) == "legacy"
    assert classify_service_version("3.1.0", None) == "legacy"
    assert classify_service_version("1.0.0", None) == "unknown"
    assert classify_service_version("1.0.1", None) == "unknown"
    assert classify_service_version(None, None) == "unknown"
    assert classify_service_version("", None) == "unknown"
    assert classify_service_version("garbage", None) == "unknown"
    assert classify_service_version("1.0.0", "") == "unknown"
    # A non-empty but invalid tag keeps its existing unknown behavior.
    assert classify_service_version("2.5.0", "nightly") == "unknown"
    assert classify_service_version("1.0.0", "nightly") == "unknown"
    # A release from another major lineage is not compared.
    assert classify_service_version("1.0.0", "v2.5.0") == "unknown"
    assert is_update_available("2.5.0", None) is False
    assert is_update_available("1.0.0", None) is False
    assert is_update_available("1.0.0", "v1.0.1") is True


# ─── Persisted state transition ──────────────────────────────────────────────


async def test_normalize_legacy_rows_preserves_history_and_user_intent(db):
    await _seed_legacy_rows(db, enabled=(True, False, True), intervals=(6, 24, 48), versions=("2.5.0", "3.1.0", "2.3.3"))
    db.add(UpdateReleaseNotification(service="frontend", release_tag="v2.5.0", status="pending", attempts=0, next_attempt_at=datetime.now(timezone.utc)))
    db.add(UpdateReleaseNotification(service="backend", release_tag="v3.1.0", status="sending", attempts=1, next_attempt_at=datetime.now(timezone.utc)))
    db.add(UpdateReleaseNotification(service="bot", release_tag="v2.3.3", status="sent", attempts=1, next_attempt_at=datetime.now(timezone.utc), sent_at=datetime.now(timezone.utc)))
    db.add(UpdateReleaseNotification(service="monorepo", release_tag="v1.0.0", status="sent", attempts=1, next_attempt_at=datetime.now(timezone.utc), sent_at=datetime.now(timezone.utc)))
    db.add(AdminNotificationSettings(id=1, timezone="Europe/Moscow", events={"update_available": True}, ticket_category_chats={}, ticket_followup_delay_minutes=10, ticket_sla_enabled=True, ticket_sla_hours=24))
    await db.commit()

    assert await normalize_update_settings(db) is True
    rows = await _rows(db)
    for row in rows.values():
        assert row.repository == PROJECT_REPOSITORY
        assert row.branch == "main"
        assert row.enabled is False
        assert row.check_interval_hours == 48
        assert row.update_command is None
        assert row.latest_release_tag is None
        assert row.last_release_tag is None
        assert row.last_checked_at is None
        assert row.last_error == UPDATE_SETTINGS_CONFLICT
    assert {rows[service].current_version for service in ("frontend", "backend", "bot")} == {"2.5.0", "3.1.0", "2.3.3"}

    notifications = (await db.execute(select(UpdateReleaseNotification).order_by(UpdateReleaseNotification.id))).scalars().all()
    by_service = {item.service: item for item in notifications}
    assert by_service["frontend"].status == "skipped" and by_service["frontend"].last_error == LEGACY_NOTIFICATION_REASON
    assert by_service["backend"].status == "skipped" and by_service["backend"].last_error == LEGACY_NOTIFICATION_REASON
    assert by_service["bot"].status == "sent"
    assert by_service["monorepo"].status == "sent"
    assert (await db.get(AdminNotificationSettings, 1)).timezone == "Europe/Moscow"

    assert await normalize_update_settings(db) is False


async def test_normalize_different_cached_releases_is_not_a_settings_conflict(db):
    await _seed_legacy_rows(db, enabled=(True, True, True), intervals=(24, 24, 24))
    rows = await _rows(db)
    rows["frontend"].latest_release_tag = "v2.5.0"
    rows["backend"].latest_release_tag = "v3.1.0"
    rows["bot"].latest_release_tag = "v2.3.3"
    await db.commit()

    assert await normalize_update_settings(db) is True
    rows = await _rows(db)
    assert {row.enabled for row in rows.values()} == {True}
    assert {row.last_error for row in rows.values()} == {None}
    assert {row.latest_release_tag for row in rows.values()} == {None}
    assert {row.update_command for row in rows.values()} == {None}

    rows["frontend"].latest_release_tag = "v1.0.1"
    rows["backend"].latest_release_tag = "v1.0.2"
    rows["bot"].latest_release_tag = "v1.0.1"
    await db.commit()
    assert await normalize_update_settings(db) is True
    rows = await _rows(db)
    assert {row.latest_release_tag for row in rows.values()} == {None}
    assert {row.enabled for row in rows.values()} == {True}
    assert {row.last_error for row in rows.values()} == {None}


async def test_normalize_fresh_install_converges_with_legacy_upgrade(db):
    await _seed_058_rows(db)
    assert await normalize_update_settings(db) is True
    fresh = {row.service: (row.repository, row.branch, row.enabled, row.check_interval_hours, row.update_command) for row in (await _rows(db)).values()}

    await db.execute(delete(AdminUpdateRepository))
    await db.commit()
    await _seed_legacy_rows(db, enabled=(True, True, True), intervals=(24, 24, 24))
    assert await normalize_update_settings(db) is True
    upgraded = {row.service: (row.repository, row.branch, row.enabled, row.check_interval_hours, row.update_command) for row in (await _rows(db)).values()}
    assert fresh == upgraded


async def test_normalize_rolls_back_on_failure(db, update_factory, monkeypatch):
    await _seed_legacy_rows(db)

    async def failing_commit():
        raise RuntimeError("synthetic commit failure")

    with monkeypatch.context() as scoped:
        scoped.setattr(db, "commit", failing_commit)
        with pytest.raises(RuntimeError, match="synthetic commit failure"):
            await normalize_update_settings(db)
    await db.rollback()

    async with update_factory() as fresh:
        rows = await _rows(fresh)
    assert {row.repository for row in rows.values()} == set(LEGACY_REPOSITORIES.values())
    assert all(row.update_command for row in rows.values())


async def test_shared_state_conflict_is_conservative():
    class Row:
        def __init__(self, enabled, interval, repository=PROJECT_REPOSITORY, branch="main", command=None):
            self.enabled = enabled
            self.check_interval_hours = interval
            self.repository = repository
            self.branch = branch
            self.update_command = command
            self.last_checked_at = None
            self.last_release_tag = None
            self.last_release_url = None
            self.latest_release_tag = None
            self.latest_release_url = None
            self.last_error = None

    shared = _shared_state([Row(True, 6), Row(False, 48)])
    assert shared.conflict is True
    assert shared.enabled is False
    assert shared.check_interval_hours == 48
    assert shared.last_error == UPDATE_SETTINGS_CONFLICT

    legacy = _shared_state([Row(True, 24, repository=LEGACY_REPOSITORIES["backend"], command="old")])
    assert legacy.latest_release_tag is None
    assert legacy.last_checked_at is None


# ─── Checks, notifications, first release ──────────────────────────────────


async def test_run_update_checks_calls_github_once_per_due_interval(db, update_factory, monkeypatch):
    await _seed_058_rows(db)
    await normalize_update_settings(db)
    calls: list[str] = []

    async def fake_fetch(repository: str):
        calls.append(repository)
        return update_tracking.GitHubRelease(tag="v1.0.0", url=None)

    async def noop_deliver():
        return None

    monkeypatch.setattr(update_tracking, "fetch_latest_release", fake_fetch)
    monkeypatch.setattr(update_tracking, "deliver_release_notifications", noop_deliver)
    await run_update_checks()
    assert calls == [PROJECT_REPOSITORY]
    await run_update_checks()
    assert calls == [PROJECT_REPOSITORY]


async def test_run_update_checks_persists_network_error(db, update_factory, monkeypatch):
    await _seed_058_rows(db)
    await normalize_update_settings(db)

    async def failing_fetch(repository: str):
        raise httpx.ConnectError("synthetic network failure")

    async def noop_deliver():
        return None

    monkeypatch.setattr(update_tracking, "fetch_latest_release", failing_fetch)
    monkeypatch.setattr(update_tracking, "deliver_release_notifications", noop_deliver)
    await run_update_checks()
    rows = await _rows(db)
    assert {row.last_error for row in rows.values()} == {"github_unavailable"}


async def test_first_release_is_baseline_and_later_release_notifies_once(db):
    now = datetime.now(timezone.utc)
    await _seed_058_rows(db)
    await normalize_update_settings(db)

    await _persist_project_check(db, update_tracking.GitHubRelease(tag="v1.0.0", url=None), None, now)
    first = (await db.execute(select(UpdateReleaseNotification))).scalars().all()
    assert first == []
    rows = await _rows(db)
    assert rows["backend"].latest_release_tag == "v1.0.0"
    assert rows["backend"].last_release_tag == "v1.0.0"
    assert rows["backend"].update_available is False

    await _persist_project_check(db, update_tracking.GitHubRelease(tag="v1.0.1", url=None), None, now + timedelta(hours=1))
    await _persist_project_check(db, update_tracking.GitHubRelease(tag="v1.0.1", url=None), None, now + timedelta(hours=2))
    notifications = (await db.execute(select(UpdateReleaseNotification))).scalars().all()
    assert len(notifications) == 1
    assert notifications[0].service == "monorepo"
    assert notifications[0].release_tag == "v1.0.1"
    rows = await _rows(db)
    assert rows["backend"].update_available is True
    assert rows["frontend"].update_available is False
    assert rows["bot"].update_available is False


async def test_unstable_or_invalid_release_does_not_notify_or_advance_baseline(db):
    now = datetime.now(timezone.utc)
    await _seed_058_rows(db)
    await normalize_update_settings(db)
    await _persist_project_check(db, update_tracking.GitHubRelease(tag="v1.0.0", url=None), None, now)

    await _persist_project_check(db, update_tracking.GitHubRelease(tag="v1.1.0-rc.1", url=None, unstable=True), None, now)
    await _persist_project_check(db, update_tracking.GitHubRelease(tag="nightly", url=None), None, now)
    assert (await db.execute(select(UpdateReleaseNotification))).scalars().all() == []
    rows = await _rows(db)
    assert rows["backend"].last_release_tag == "v1.0.0"
    assert rows["backend"].latest_release_tag == "nightly"

    await _persist_project_check(db, update_tracking.GitHubRelease(tag="v1.0.2", url=None), None, now)
    notifications = (await db.execute(select(UpdateReleaseNotification))).scalars().all()
    assert [item.release_tag for item in notifications] == ["v1.0.2"]


async def test_github_error_keeps_last_confirmed_release(db):
    now = datetime.now(timezone.utc)
    await _seed_058_rows(db)
    await normalize_update_settings(db)
    await _persist_project_check(db, update_tracking.GitHubRelease(tag="v1.0.0", url=None), None, now)
    await _persist_project_check(db, None, "github_unavailable", now)

    rows = await _rows(db)
    assert rows["backend"].latest_release_tag == "v1.0.0"
    assert rows["backend"].last_release_tag == "v1.0.0"
    assert rows["backend"].last_error == "github_unavailable"
    snapshots = await get_repository_snapshots(db)
    assert {item.version_status for item in snapshots} == {"unknown"}


async def test_successful_check_clears_the_previous_error(db):
    now = datetime.now(timezone.utc)
    await _seed_058_rows(db)
    await normalize_update_settings(db)
    await _persist_project_check(db, None, "github_unavailable", now)
    rows = await _rows(db)
    assert {row.last_error for row in rows.values()} == {"github_unavailable"}

    await _persist_project_check(db, update_tracking.GitHubRelease(tag="v1.0.0", url=None), None, now)
    rows = await _rows(db)
    assert {row.last_error for row in rows.values()} == {None}
    assert {row.latest_release_tag for row in rows.values()} == {"v1.0.0"}


async def test_mixed_and_stale_service_versions_are_reported_honestly(db):
    await _seed_legacy_rows(db, versions=("2.5.0", "3.1.0", "2.3.3"))
    await normalize_update_settings(db)
    await _persist_project_check(db, update_tracking.GitHubRelease(tag="v1.0.0", url=None), None, datetime.now(timezone.utc))
    snapshots = await get_repository_snapshots(db)
    assert {item.version_status for item in snapshots} == {"legacy"}
    assert {item.update_available for item in snapshots} == {False}


async def test_snapshots_without_release_keep_mixed_versions_honest(db):
    await _seed_legacy_rows(db, versions=("1.0.0", "2.3.3", "2.5.0"))
    await normalize_update_settings(db)
    rows = await _rows(db)
    assert {row.latest_release_tag for row in rows.values()} == {None}
    assert {row.last_release_tag for row in rows.values()} == {None}
    snapshots = {item.service: item for item in await get_repository_snapshots(db)}
    assert snapshots["frontend"].version_status == "unknown"
    assert snapshots["backend"].version_status == "legacy"
    assert snapshots["bot"].version_status == "legacy"
    assert {item.update_available for item in snapshots.values()} == {False}
    assert {item.latest_release_tag for item in snapshots.values()} == {None}

    # The persistence path derives update_available from the same classifier.
    await _persist_project_check(db, None, None, datetime.now(timezone.utc))
    rows = await _rows(db)
    assert {row.latest_release_tag for row in rows.values()} == {None}
    assert {row.update_available for row in rows.values()} == {False}


async def test_admin_update_settings_without_release_reports_legacy(db):
    await _seed_legacy_rows(db, versions=("1.0.0", "2.3.3", "2.5.0"))
    await normalize_update_settings(db)
    output = await get_admin_update_settings(db=db)
    by_service = {item.service: item for item in output.repositories}
    assert by_service["frontend"].version_status == "unknown"
    assert by_service["backend"].version_status == "legacy"
    assert by_service["bot"].version_status == "legacy"
    assert {item.update_available for item in output.repositories} == {False}
    assert {item.latest_release_tag for item in output.repositories} == {None}
    assert {item.update_command for item in output.repositories} == {None}


async def test_version_report_without_release_never_marks_legacy_as_update(db):
    row = AdminUpdateRepository(
        service="bot",
        repository=PROJECT_REPOSITORY,
        branch="main",
        enabled=True,
        check_interval_hours=24,
        update_command=None,
        update_available=False,
    )
    db.add(row)
    await db.commit()

    response = await report_service_version(
        ServiceVersionReportRequest(service="bot", version="2.3.3"), db=db
    )
    assert response.current_version == "2.3.3"
    assert response.latest_release_tag is None
    assert response.update_available is False
    assert row.update_available is False


async def test_monorepo_notification_is_claimed_and_delivered_once(db, update_factory, monkeypatch):
    now = datetime.now(timezone.utc)
    await _seed_058_rows(db)
    await normalize_update_settings(db)
    await _persist_project_check(db, update_tracking.GitHubRelease(tag="v1.0.0", url=None), None, now)
    await _persist_project_check(db, update_tracking.GitHubRelease(tag="v1.0.1", url=None), None, now)

    monkeypatch.setattr(update_tracking, "get_effective_notification_settings", lambda _db: _awaitable(_notification_settings()))
    sent: list[tuple[str, str]] = []

    async def fake_send(chat: str, text: str) -> bool:
        sent.append((chat, text))
        return True

    monkeypatch.setattr(update_tracking.telegram_notify, "send_to_chat", fake_send)
    await update_tracking.deliver_release_notifications()
    await update_tracking.deliver_release_notifications()
    assert len(sent) == 1
    assert "v1.0.1" in sent[0][1]
    notification = (await db.execute(select(UpdateReleaseNotification))).scalars().one()
    assert notification.status == "sent"
    assert notification.attempts == 1


def _awaitable(value):
    async def _inner():
        return value

    return _inner()


async def test_legacy_notifications_are_never_claimed(db, update_factory):
    db.add(UpdateReleaseNotification(service="frontend", release_tag="v2.5.0", status="pending", attempts=0, next_attempt_at=datetime.now(timezone.utc)))
    await db.commit()
    assert await update_tracking._claim_release_notifications() == []
    row = (await db.execute(select(UpdateReleaseNotification))).scalars().one()
    assert row.status == "pending"


# ─── Per-service version reporting ─────────────────────────────────────────


async def test_version_report_keeps_legacy_service_out_of_project_lineage(db):
    row = AdminUpdateRepository(
        service="bot",
        repository=PROJECT_REPOSITORY,
        branch="main",
        enabled=True,
        check_interval_hours=24,
        update_command=None,
        update_available=False,
        latest_release_tag="v1.0.0",
    )
    db.add(row)
    await db.commit()

    response = await report_service_version(
        ServiceVersionReportRequest(service="bot", version="2.3.3"), db=db
    )
    assert response.current_version == "2.3.3"
    assert response.update_available is False
    assert row.current_version == "2.3.3"

    with pytest.raises(HTTPException) as invalid:
        await report_service_version(
            ServiceVersionReportRequest(service="bot", version="2.3.3; rm -rf /"), db=db
        )
    assert invalid.value.detail == "invalid_service_version"


async def test_effective_github_token_prefers_runtime_secret(db, monkeypatch):
    from app.api.v1.admin_settings import _github_token_configured
    from app.models import ApplicationSecret

    monkeypatch.setattr(settings, "app_encryption_key_integrations", "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=")
    monkeypatch.setattr(settings, "github_api_token", "")
    assert _github_token_configured(None) is False
    await set_secret(db, "github_api_token", SecretCategory.INTEGRATIONS, "synthetic-runtime-token", actor_user_id=None)
    await db.commit()
    await refresh_runtime_settings(db, import_legacy=False)
    headers = update_tracking._github_headers()
    assert headers["Authorization"] == "Bearer synthetic-runtime-token"
    assert _github_token_configured(await db.get(ApplicationSecret, "github_api_token")) is True

    await set_secret(db, "github_api_token", SecretCategory.INTEGRATIONS, None, actor_user_id=None)
    await db.commit()
    await refresh_runtime_settings(db, import_legacy=False)
    assert "Authorization" not in update_tracking._github_headers()
    assert _github_token_configured(await db.get(ApplicationSecret, "github_api_token")) is False


def test_github_token_configured_falls_back_to_the_environment(monkeypatch):
    from app.api.v1.admin_settings import _github_token_configured

    monkeypatch.setattr(settings, "github_api_token", "")
    assert _github_token_configured(None) is False
    monkeypatch.setattr(settings, "github_api_token", "synthetic-env-token")
    assert _github_token_configured(None) is True
    assert update_tracking._github_headers()["Authorization"] == "Bearer synthetic-env-token"


async def test_admin_update_settings_validation_error_does_not_echo_token(
    client, db, make_user, cabinet_auth, monkeypatch
):
    user = await make_user(telegram_id=801011)
    monkeypatch.setattr(settings, "owner_id", str(user.telegram_id))
    marker = "Z" * 5000
    response = await client.patch(
        "/api/admin/settings/updates",
        headers=cabinet_auth(user),
        json={"github_api_token": marker},
    )
    assert response.status_code == 422
    assert marker not in response.text
    assert "ZZZZZZZZ" not in response.text
