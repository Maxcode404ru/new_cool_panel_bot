import hashlib
import html
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import AsyncSessionFactory
from app.models import AdminUpdateRepository, UpdateReleaseNotification
from app.services import telegram_notify
from app.services.notification_settings import get_effective_notification_settings
from app.version import APP_VERSION

logger = logging.getLogger(__name__)

ALLOWED_SERVICES = ("frontend", "backend", "bot")
REPORTABLE_SERVICES = ("frontend", "bot")
PROJECT_REPOSITORY = "MXLXTXFF/ttxvpn"
PROJECT_BRANCH = "main"
PROJECT_SERVICE = "monorepo"
DEFAULT_BRANCH = PROJECT_BRANCH
DEFAULT_INTERVAL_HOURS = 24
UPDATE_SETTINGS_CONFLICT = "update_settings_conflict"
LEGACY_NOTIFICATION_REASON = "legacy_repository"
_REPOSITORY_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9_.-]{0,99})/[A-Za-z0-9](?:[A-Za-z0-9_.-]{0,99})$")
_BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,127}$")
_VERSION_RE = re.compile(r"^[vV]?([0-9]+)(?:\.([0-9]+))?(?:\.([0-9]+))?(?:[-+][0-9A-Za-z.-]+)?$")
_STABLE_TAG_RE = re.compile(r"^[vV]?([0-9]+)\.([0-9]+)\.([0-9]+)$")
_RETRY_DELAY = timedelta(minutes=5)
_MAX_NOTIFICATION_BATCH = 50
_UPDATE_SETTINGS_LOCK_KEY = int.from_bytes(
    hashlib.blake2b(b"update_tracking_settings", digest_size=8).digest(),
    byteorder="big",
    signed=True,
)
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
    update_command: str | None
    last_error: str | None
    version_status: str


@dataclass(frozen=True)
class SharedUpdateState:
    enabled: bool
    check_interval_hours: int
    last_checked_at: datetime | None
    last_release_tag: str | None
    last_release_url: str | None
    latest_release_tag: str | None
    latest_release_url: str | None
    last_error: str | None
    conflict: bool


@dataclass(frozen=True)
class GitHubRelease:
    tag: str
    url: str | None
    unstable: bool = False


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
    return APP_VERSION if service == "backend" else None


def parse_stable_version(value: str | None) -> tuple[int, int, int] | None:
    if not value:
        return None
    match = _STABLE_TAG_RE.fullmatch(value.strip())
    if not match:
        return None
    return tuple(int(part) for part in match.groups())  # type: ignore[return-value]


def classify_service_version(
    current_version: str | None,
    latest_tag: str | None,
    project_version: str = APP_VERSION,
) -> str:
    """Classify a running service against the project release lineage.

    Versions from another major lineage (the pre-monorepo 2.x/3.x services)
    are ``legacy`` and are never compared as SemVer with the project line.
    A legacy service stays ``legacy`` when no stable release exists yet; a
    service on the project line needs an actual release to compare with and
    is ``unknown`` without one.
    """
    current = parse_stable_version(current_version)
    project = parse_stable_version(project_version)
    if current is None or project is None:
        return "unknown"
    if not latest_tag:
        return "legacy" if current[0] != project[0] else "unknown"
    latest = parse_stable_version(latest_tag)
    if latest is None:
        return "unknown"
    if current[0] != project[0]:
        return "legacy"
    if latest[0] != project[0]:
        # A release outside the project's major lineage is not compared: it
        # may be a future major or a stale pre-monorepo tag.
        return "unknown"
    if current == latest:
        return "current"
    return "outdated" if current < latest else "ahead"


def is_update_available(current_version: str | None, latest_tag: str | None) -> bool:
    return classify_service_version(current_version, latest_tag) == "outdated"


def validate_version(value: str) -> str:
    value = value.strip()
    if len(value) > 64 or _VERSION_RE.fullmatch(value) is None:
        raise ValueError("invalid_service_version")
    return value


def _row_error(rows: list[AdminUpdateRepository]) -> str | None:
    errors = {row.last_error for row in rows if row.last_error}
    if len(errors) == 1:
        return errors.pop()
    if len(errors) > 1:
        return UPDATE_SETTINGS_CONFLICT
    return None


def _shared_state(rows: list[AdminUpdateRepository]) -> SharedUpdateState:
    if not rows:
        return SharedUpdateState(
            enabled=True,
            check_interval_hours=DEFAULT_INTERVAL_HOURS,
            last_checked_at=None,
            last_release_tag=None,
            last_release_url=None,
            latest_release_tag=None,
            latest_release_url=None,
            last_error=None,
            conflict=False,
        )

    enabled_values = {row.enabled for row in rows}
    interval_values = {row.check_interval_hours for row in rows}
    latest_tags = {row.latest_release_tag for row in rows if row.latest_release_tag}
    latest_urls = {row.latest_release_url for row in rows if row.latest_release_url}
    last_tags = {row.last_release_tag for row in rows if row.last_release_tag}
    last_urls = {row.last_release_url for row in rows if row.last_release_url}
    conflict = len(enabled_values) > 1 or len(interval_values) > 1
    legacy = any(
        row.repository != PROJECT_REPOSITORY
        or row.branch != PROJECT_BRANCH
        or row.update_command is not None
        for row in rows
    )
    last_checked = max((row.last_checked_at for row in rows if row.last_checked_at), default=None)
    error = UPDATE_SETTINGS_CONFLICT if conflict or legacy else _row_error(rows)
    return SharedUpdateState(
        enabled=all(enabled_values) and not conflict,
        check_interval_hours=max(interval_values),
        last_checked_at=None if legacy else last_checked,
        last_release_tag=None if legacy or len(last_tags) > 1 else next(iter(last_tags), None),
        last_release_url=None if legacy or len(last_urls) > 1 else next(iter(last_urls), None),
        latest_release_tag=None if legacy or len(latest_tags) > 1 else next(iter(latest_tags), None),
        latest_release_url=None if legacy or len(latest_urls) > 1 else next(iter(latest_urls), None),
        last_error=error,
        conflict=conflict,
    )


def _snapshot(row: AdminUpdateRepository, shared: SharedUpdateState) -> RepositorySettingsSnapshot:
    current_version = row.current_version or _default_current_version(row.service)
    version_status = classify_service_version(current_version, shared.latest_release_tag)
    if shared.last_error is not None:
        version_status = "unknown"
    return RepositorySettingsSnapshot(
        service=row.service,
        repository=PROJECT_REPOSITORY,
        branch=PROJECT_BRANCH,
        enabled=shared.enabled,
        check_interval_hours=shared.check_interval_hours,
        current_version=current_version,
        last_checked_at=shared.last_checked_at,
        last_release_tag=shared.last_release_tag,
        last_release_url=shared.last_release_url,
        latest_release_tag=shared.latest_release_tag,
        latest_release_url=shared.latest_release_url,
        update_available=version_status == "outdated",
        update_command=None,
        last_error=shared.last_error,
        version_status=version_status,
    )


def _default_snapshot(service: str) -> RepositorySettingsSnapshot:
    shared = _shared_state([])
    current_version = _default_current_version(service)
    return RepositorySettingsSnapshot(
        service=service,
        repository=PROJECT_REPOSITORY,
        branch=PROJECT_BRANCH,
        enabled=shared.enabled,
        check_interval_hours=shared.check_interval_hours,
        current_version=current_version,
        last_checked_at=None,
        last_release_tag=None,
        last_release_url=None,
        latest_release_tag=None,
        latest_release_url=None,
        update_available=False,
        update_command=None,
        last_error=None,
        version_status=classify_service_version(current_version, None),
    )


async def _load_rows(db: AsyncSession, *, lock: bool = False) -> list[AdminUpdateRepository]:
    statement = select(AdminUpdateRepository).order_by(AdminUpdateRepository.service)
    if lock:
        statement = statement.with_for_update()
    result = await db.execute(statement)
    return [row for row in result.scalars().all() if row.service in ALLOWED_SERVICES]


async def get_repository_snapshots(db: AsyncSession) -> list[RepositorySettingsSnapshot]:
    rows = await _load_rows(db)
    shared = _shared_state(rows)
    by_service = {row.service: row for row in rows}
    return [_snapshot(by_service[service], shared) if service in by_service else _default_snapshot(service) for service in ALLOWED_SERVICES]


async def get_update_settings(db: AsyncSession) -> tuple[dict[str, str | None], list[RepositorySettingsSnapshot], datetime | None]:
    rows = await _load_rows(db)
    shared = _shared_state(rows)
    by_service = {row.service: row for row in rows}
    snapshots = [
        _snapshot(by_service[service], shared) if service in by_service else _default_snapshot(service)
        for service in ALLOWED_SERVICES
    ]
    updated_at = max((row.updated_at for row in rows), default=None)
    versions = {snapshot.service: snapshot.current_version for snapshot in snapshots}
    versions["backend"] = APP_VERSION
    return versions, snapshots, updated_at


def _ensure_row(service: str) -> AdminUpdateRepository:
    return AdminUpdateRepository(
        service=service,
        repository=PROJECT_REPOSITORY,
        branch=PROJECT_BRANCH,
        enabled=True,
        check_interval_hours=DEFAULT_INTERVAL_HOURS,
        update_command=None,
        update_available=False,
    )


async def normalize_update_settings(db: AsyncSession) -> bool:
    """Convert legacy per-service repository state into one project feed.

    Idempotent: the same rows and queued notifications are rewritten once and
    later calls change nothing. Conflicting legacy enable/interval values are
    never resolved by silently choosing one service row: automatic checks are
    disabled at the largest interval until an administrator saves one value.
    """
    await db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _UPDATE_SETTINGS_LOCK_KEY})
    rows = await _load_rows(db, lock=True)
    by_service = {row.service: row for row in rows}
    changed = False
    for service in ALLOWED_SERVICES:
        if service not in by_service:
            row = _ensure_row(service)
            db.add(row)
            by_service[service] = row
            changed = True
    rows = [by_service[service] for service in ALLOWED_SERVICES]

    enabled_values = {row.enabled for row in rows}
    interval_values = {row.check_interval_hours for row in rows}
    latest_tags = {row.latest_release_tag for row in rows if row.latest_release_tag}
    last_tags = {row.last_release_tag for row in rows if row.last_release_tag}
    conflict = len(enabled_values) > 1 or len(interval_values) > 1
    legacy = any(
        row.repository != PROJECT_REPOSITORY
        or row.branch != PROJECT_BRANCH
        or row.update_command is not None
        for row in rows
    )
    effective_enabled = False if conflict else next(iter(enabled_values))
    effective_interval = max(interval_values)
    if legacy:
        latest_tag = latest_url = last_tag = last_url = last_checked = None
        last_error = UPDATE_SETTINGS_CONFLICT if conflict else None
    else:
        latest_tag = next(iter(latest_tags), None) if len(latest_tags) <= 1 else None
        latest_url = next((row.latest_release_url for row in rows if row.latest_release_url), None) if len(latest_tags) <= 1 else None
        last_tag = next(iter(last_tags), None) if len(last_tags) <= 1 else None
        last_url = next((row.last_release_url for row in rows if row.last_release_url), None) if len(last_tags) <= 1 else None
        last_checked = max((row.last_checked_at for row in rows if row.last_checked_at), default=None)
        last_error = UPDATE_SETTINGS_CONFLICT if conflict else _row_error(rows)

    for row in rows:
        desired = {
            "repository": PROJECT_REPOSITORY,
            "branch": PROJECT_BRANCH,
            "update_command": None,
            "enabled": effective_enabled,
            "check_interval_hours": effective_interval,
            "last_checked_at": last_checked,
            "last_release_tag": last_tag,
            "last_release_url": last_url,
            "latest_release_tag": latest_tag,
            "latest_release_url": latest_url,
            "last_error": last_error,
        }
        if legacy:
            desired["update_available"] = False
        for field, value in desired.items():
            if getattr(row, field) != value:
                setattr(row, field, value)
                changed = True

    legacy_notifications = await db.execute(
        update(UpdateReleaseNotification)
        .where(
            UpdateReleaseNotification.service.in_(ALLOWED_SERVICES),
            UpdateReleaseNotification.status.in_(("pending", "sending")),
        )
        .values(status="skipped", last_error=LEGACY_NOTIFICATION_REASON)
    )
    changed = changed or bool(legacy_notifications.rowcount)
    await db.commit()
    return changed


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
    if not isinstance(payload, dict):
        raise RuntimeError("github_response_invalid")
    tag = payload.get("tag_name")
    if not isinstance(tag, str) or not tag.strip():
        raise RuntimeError("github_response_invalid")
    return GitHubRelease(
        tag=tag.strip()[:128],
        url=_parse_release_url(payload.get("html_url")),
        unstable=bool(payload.get("draft") or payload.get("prerelease")),
    )


async def _persist_project_check(
    db: AsyncSession,
    release: GitHubRelease | None,
    error: str | None,
    checked_at: datetime,
) -> None:
    await db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _UPDATE_SETTINGS_LOCK_KEY})
    rows = await _load_rows(db, lock=True)
    by_service = {row.service: row for row in rows}
    for service in ALLOWED_SERVICES:
        if service not in by_service:
            row = _ensure_row(service)
            db.add(row)
            by_service[service] = row
    rows = [by_service[service] for service in ALLOWED_SERVICES]

    for row in rows:
        row.last_checked_at = checked_at
        row.last_error = error

    if error is None:
        latest_tag = release.tag if release else None
        latest_url = release.url if release else None
        baseline_tag = rows[0].last_release_tag
        baseline_url = rows[0].last_release_url
        notify = False
        stable = parse_stable_version(latest_tag) if release and not release.unstable else None
        if stable is not None:
            baseline = parse_stable_version(baseline_tag)
            if baseline is None:
                baseline_tag, baseline_url = latest_tag, latest_url
            elif stable > baseline:
                baseline_tag, baseline_url = latest_tag, latest_url
                notify = True

        for row in rows:
            row.latest_release_tag = latest_tag
            row.latest_release_url = latest_url
            row.last_release_tag = baseline_tag
            row.last_release_url = baseline_url
            row.update_available = (
                classify_service_version(row.current_version or _default_current_version(row.service), latest_tag)
                == "outdated"
            )

        if notify:
            await db.execute(
                pg_insert(UpdateReleaseNotification)
                .values(
                    service=PROJECT_SERVICE,
                    release_tag=latest_tag,
                    release_url=latest_url,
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
        await normalize_update_settings(db)
        snapshots = await get_repository_snapshots(db)

    snapshot = snapshots[0]
    due = snapshot.enabled and (
        snapshot.last_checked_at is None
        or now - snapshot.last_checked_at >= timedelta(hours=snapshot.check_interval_hours)
    )
    if due:
        try:
            release = await fetch_latest_release(PROJECT_REPOSITORY)
        except Exception as exc:
            error = str(exc) if str(exc) in _GITHUB_ERROR_CODES else "github_unavailable"
            logger.warning("Update check failed for %s: %s", PROJECT_REPOSITORY, error)
            async with AsyncSessionFactory() as db:
                await _persist_project_check(db, None, error, now)
        else:
            async with AsyncSessionFactory() as db:
                await _persist_project_check(db, release, None, now)

    await deliver_release_notifications()


async def _claim_release_notifications() -> list[UpdateReleaseNotification]:
    now = datetime.now(timezone.utc)
    async with AsyncSessionFactory() as db:
        await db.execute(
            update(UpdateReleaseNotification)
            .where(
                UpdateReleaseNotification.service == PROJECT_SERVICE,
                UpdateReleaseNotification.status == "sending",
                UpdateReleaseNotification.updated_at < now - _RETRY_DELAY,
            )
            .values(status="pending", next_attempt_at=now)
        )
        settings_snapshot = await get_effective_notification_settings(db)
        if not settings_snapshot.events.get("update_available", True) or not settings_snapshot.notification_chat:
            await db.execute(
                update(UpdateReleaseNotification)
                .where(
                    UpdateReleaseNotification.service == PROJECT_SERVICE,
                    UpdateReleaseNotification.status == "pending",
                )
                .values(status="skipped", last_error="notification_disabled")
            )
            await db.commit()
            return []
        result = await db.execute(
            select(UpdateReleaseNotification)
            .where(
                UpdateReleaseNotification.service == PROJECT_SERVICE,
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
        text_message = (
            f"📦 <b>Доступно обновление проекта TWENTUR VPN</b>\n\n"
            f"🏷 Версия: <code>{html.escape(notification.release_tag)}</code>\n"
            f"🔗 {html.escape(notification.release_url or 'Ссылка недоступна')}"
        )
        try:
            success = await telegram_notify.send_to_chat(target, text_message)
        except Exception as exc:
            logger.warning("Release notification delivery failed (%s): %s", notification.id, exc)
            success = False
        await _finish_release_notification(notification.id, success)
