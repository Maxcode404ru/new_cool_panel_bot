import html
import logging
import re
import shlex
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import AsyncSessionFactory
from app.models import AdminUpdateRepository, UpdateReleaseNotification
from app.services import telegram_notify
from app.services.notification_settings import get_effective_notification_settings

logger = logging.getLogger(__name__)

ALLOWED_SERVICES = ("frontend", "backend", "bot")
REPORTABLE_SERVICES = ("frontend", "bot")
DEFAULT_REPOSITORIES = {
    "frontend": "MXLXTXFF/ttxvpn-frontend",
    "backend": "MXLXTXFF/ttxvpn-backend",
    "bot": "MXLXTXFF/ttxvpn-bot",
}
DEFAULT_BRANCH = "main"
DEFAULT_INTERVAL_HOURS = 24
_REPOSITORY_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9_.-]{0,99})/[A-Za-z0-9](?:[A-Za-z0-9_.-]{0,99})$")
_BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,127}$")
_TAG_RE = re.compile(r"^[vV]?([0-9]+)(?:\.([0-9]+))?(?:\.([0-9]+))?(?:[-+][0-9A-Za-z.-]+)?$")
_RETRY_DELAY = timedelta(minutes=5)
_MAX_NOTIFICATION_BATCH = 50
_GITHUB_ERROR_CODES = frozenset(
    {
        "github_auth_failed",
        "github_repository_unavailable",
        "github_response_invalid",
        "github_token_required",
        "github_unavailable",
    }
)


@dataclass(frozen=True)
class RepositorySettingsSnapshot:
    service: str
    repository: str
    branch: str
    enabled: bool
    check_interval_hours: int
    current_version: str | None
    last_checked_at: datetime | None
    last_release_tag: str | None
    last_release_url: str | None
    latest_release_tag: str | None
    latest_release_url: str | None
    update_available: bool
    update_command: str
    last_error: str | None


@dataclass(frozen=True)
class GitHubRelease:
    tag: str
    url: str | None


def validate_repository(value: str) -> str:
    value = value.strip()
    if not _REPOSITORY_RE.fullmatch(value):
        raise ValueError("invalid_github_repository")
    return value


def validate_branch(value: str) -> str:
    value = value.strip()
    if (
        not _BRANCH_RE.fullmatch(value)
        or ".." in value
        or value.endswith("/")
        or "@{" in value
    ):
        raise ValueError("invalid_git_branch")
    return value


def _default_current_version(service: str) -> str | None:
    return settings.app_version if service == "backend" else None


def build_update_command(service: str, branch: str) -> str:
    if service not in ALLOWED_SERVICES:
        raise ValueError("unsupported_update_service")
    validate_branch(branch)
    root = f"/opt/ttxvpn-{service}"
    quoted_branch = shlex.quote(branch)
    return f"cd {root} && git pull --ff-only origin {quoted_branch} && docker compose up -d --build"


def _default_snapshot(service: str) -> RepositorySettingsSnapshot:
    branch = DEFAULT_BRANCH
    return RepositorySettingsSnapshot(
        service=service,
        repository=DEFAULT_REPOSITORIES[service],
        branch=branch,
        enabled=True,
        check_interval_hours=DEFAULT_INTERVAL_HOURS,
        current_version=_default_current_version(service),
        last_checked_at=None,
        last_release_tag=None,
        last_release_url=None,
        latest_release_tag=None,
        latest_release_url=None,
        update_available=False,
        update_command=build_update_command(service, branch),
        last_error=None,
    )


def _snapshot(row: AdminUpdateRepository) -> RepositorySettingsSnapshot:
    return RepositorySettingsSnapshot(
        service=row.service,
        repository=row.repository,
        branch=row.branch,
        enabled=row.enabled,
        check_interval_hours=row.check_interval_hours,
        current_version=row.current_version or _default_current_version(row.service),
        last_checked_at=row.last_checked_at,
        last_release_tag=row.last_release_tag,
        last_release_url=row.last_release_url,
        latest_release_tag=row.latest_release_tag,
        latest_release_url=row.latest_release_url,
        update_available=row.update_available,
        update_command=row.update_command or build_update_command(row.service, row.branch),
        last_error=row.last_error,
    )


async def get_repository_snapshots(db: AsyncSession) -> list[RepositorySettingsSnapshot]:
    result = await db.execute(select(AdminUpdateRepository))
    by_service = {row.service: row for row in result.scalars().all()}
    return [_snapshot(by_service[service]) if service in by_service else _default_snapshot(service) for service in ALLOWED_SERVICES]


async def get_update_settings(db: AsyncSession) -> tuple[dict[str, str | None], list[RepositorySettingsSnapshot], datetime | None]:
    rows = await db.execute(select(AdminUpdateRepository))
    row_list = rows.scalars().all()
    by_service = {row.service: row for row in row_list}
    snapshots = [
        _snapshot(by_service[service]) if service in by_service else _default_snapshot(service)
        for service in ALLOWED_SERVICES
    ]
    updated_at = max((row.updated_at for row in row_list), default=None)
    versions = {snapshot.service: snapshot.current_version for snapshot in snapshots}
    versions["backend"] = settings.app_version
    return versions, snapshots, updated_at


def _parse_release_url(value: object) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    parsed = urlsplit(value)
    if parsed.scheme != "https" or parsed.netloc.lower() != "github.com" or parsed.query or parsed.fragment:
        return None
    return value


def _github_headers() -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "ttxvpn-backend-update-checker",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = settings.github_api_token.strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _raise_github_status(status_code: int, *, repository_lookup: bool = False) -> None:
    if status_code == 401:
        raise RuntimeError("github_auth_failed")
    if status_code == 404 and repository_lookup:
        if not settings.github_api_token.strip():
            raise RuntimeError("github_token_required")
        raise RuntimeError("github_repository_unavailable")
    if status_code in {403, 429} or status_code >= 500:
        raise RuntimeError("github_unavailable")
    raise RuntimeError("github_response_invalid")


async def fetch_latest_release(repository: str) -> GitHubRelease | None:
    repository = validate_repository(repository)
    repository_url = f"https://api.github.com/repos/{repository}"
    release_url = f"{repository_url}/releases/latest"
    headers = _github_headers()
    async with httpx.AsyncClient(timeout=15.0) as client:
        repository_response = await client.get(repository_url, headers=headers)
        if repository_response.status_code != 200:
            _raise_github_status(repository_response.status_code, repository_lookup=True)

        response = await client.get(release_url, headers=headers)
    if response.status_code == 404:
        return None
    if response.status_code != 200:
        _raise_github_status(response.status_code)
    try:
        payload = response.json()
    except ValueError as exc:
        raise RuntimeError("github_response_invalid") from exc
    tag = payload.get("tag_name") if isinstance(payload, dict) else None
    if not isinstance(tag, str) or not tag.strip():
        raise RuntimeError("github_response_invalid")
    return GitHubRelease(tag=tag.strip()[:128], url=_parse_release_url(payload.get("html_url")))


def _version_tuple(value: str | None) -> tuple[int, int, int] | None:
    if not value:
        return None
    match = _TAG_RE.fullmatch(value.strip())
    if not match:
        return None
    return tuple(int(part or 0) for part in match.groups())


def validate_version(value: str) -> str:
    value = value.strip()
    if len(value) > 64 or _version_tuple(value) is None:
        raise ValueError("invalid_service_version")
    return value


def is_update_available(current_version: str | None, latest_tag: str | None) -> bool:
    current = _version_tuple(current_version)
    latest = _version_tuple(latest_tag)
    return current is not None and latest is not None and latest > current


async def _persist_check(
    service: str,
    release: GitHubRelease | None,
    error: str | None,
    checked_at: datetime,
) -> None:
    async with AsyncSessionFactory() as db:
        row = await db.get(AdminUpdateRepository, service)
        if row is None:
            default = _default_snapshot(service)
            row = AdminUpdateRepository(
                service=service,
                repository=default.repository,
                branch=default.branch,
                enabled=True,
                check_interval_hours=default.check_interval_hours,
                update_command=default.update_command,
                update_available=False,
            )
            db.add(row)
            await db.flush()

        previous_tag = row.latest_release_tag
        row.last_checked_at = checked_at
        row.last_error = error
        if error is not None:
            await db.commit()
            return

        row.last_release_tag = previous_tag
        row.last_release_url = row.latest_release_url
        row.latest_release_tag = release.tag if release else None
        row.latest_release_url = release.url if release else None
        row.update_available = is_update_available(row.current_version or _default_current_version(service), row.latest_release_tag)
        row.update_command = build_update_command(service, row.branch)

        if release is not None and previous_tag is not None and previous_tag != release.tag:
            await db.execute(
                pg_insert(UpdateReleaseNotification)
                .values(
                    service=service,
                    release_tag=release.tag,
                    release_url=release.url,
                    status="pending",
                    attempts=0,
                    next_attempt_at=checked_at,
                )
                .on_conflict_do_nothing(index_elements=["service", "release_tag"])
            )
        await db.commit()


async def run_update_checks() -> None:
    now = datetime.now(timezone.utc)
    async with AsyncSessionFactory() as db:
        snapshots = await get_repository_snapshots(db)
    due = [
        snapshot for snapshot in snapshots
        if snapshot.enabled and (
            snapshot.last_checked_at is None
            or now - snapshot.last_checked_at >= timedelta(hours=snapshot.check_interval_hours)
        )
    ]

    for snapshot in due:
        try:
            release = await fetch_latest_release(snapshot.repository)
            await _persist_check(snapshot.service, release, None, now)
        except Exception as exc:
            error = str(exc) if str(exc) in _GITHUB_ERROR_CODES else "github_unavailable"
            logger.warning("Update check failed for %s: %s", snapshot.service, error)
            await _persist_check(snapshot.service, None, error, now)

    await deliver_release_notifications()


async def _claim_release_notifications() -> list[UpdateReleaseNotification]:
    now = datetime.now(timezone.utc)
    async with AsyncSessionFactory() as db:
        await db.execute(
            update(UpdateReleaseNotification)
            .where(
                UpdateReleaseNotification.status == "sending",
                UpdateReleaseNotification.updated_at < now - _RETRY_DELAY,
            )
            .values(status="pending", next_attempt_at=now)
        )
        settings_snapshot = await get_effective_notification_settings(db)
        if not settings_snapshot.events.get("update_available", True) or not settings_snapshot.notification_chat:
            await db.execute(
                update(UpdateReleaseNotification)
                .where(UpdateReleaseNotification.status == "pending")
                .values(status="skipped", last_error="notification_disabled")
            )
            await db.commit()
            return []
        result = await db.execute(
            select(UpdateReleaseNotification)
            .where(
                UpdateReleaseNotification.status == "pending",
                UpdateReleaseNotification.next_attempt_at <= now,
            )
            .order_by(UpdateReleaseNotification.id)
            .limit(_MAX_NOTIFICATION_BATCH)
            .with_for_update(skip_locked=True)
        )
        notifications = list(result.scalars().all())
        for notification in notifications:
            notification.status = "sending"
            notification.attempts += 1
        await db.commit()
        return notifications


async def _finish_release_notification(notification_id: int, success: bool) -> None:
    now = datetime.now(timezone.utc)
    async with AsyncSessionFactory() as db:
        notification = await db.get(UpdateReleaseNotification, notification_id)
        if notification is None:
            return
        if success:
            notification.status = "sent"
            notification.sent_at = now
            notification.last_error = None
        else:
            notification.status = "pending"
            notification.next_attempt_at = now + _RETRY_DELAY
            notification.last_error = "telegram_delivery_failed"
        await db.commit()


async def deliver_release_notifications() -> None:
    notifications = await _claim_release_notifications()
    if not notifications:
        return
    async with AsyncSessionFactory() as db:
        notification_settings = await get_effective_notification_settings(db)
    target = notification_settings.notification_chat
    if not target:
        return
    for notification in notifications:
        text = (
            f"📦 <b>Доступно обновление: {html.escape(notification.service)}</b>\n\n"
            f"🏷 Версия: <code>{html.escape(notification.release_tag)}</code>\n"
            f"🔗 {html.escape(notification.release_url or 'Ссылка недоступна')}"
        )
        try:
            success = await telegram_notify.send_to_chat(target, text)
        except Exception as exc:
            logger.warning("Release notification delivery failed (%s): %s", notification.id, exc)
            success = False
        await _finish_release_notification(notification.id, success)
