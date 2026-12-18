import asyncio
import hashlib
import logging
import tempfile
from datetime import datetime, timezone
from functools import partial
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, AdminAuth, AdminAuthSSE
from app.database import AsyncSessionFactory
from app.models import MigrationItem, MigrationSession, User
from app.services import sse
from app.services.bedolaga_migration import analyzer, repair, runner
from app.services.bedolaga_migration.parser import BackupParseError, extract_verified_email_provider, extract_short_uuid_key, load_backup

logger = logging.getLogger(__name__)

_running_tasks: dict[int, asyncio.Task] = {}

router = APIRouter(prefix="/admin/migrations/bedolaga", tags=["admin-migrations"])

_VALID_USER_SCOPES = ("ALL", "ACTIVE_ONLY", "EVER_SUBSCRIBED")
_VALID_PROVIDER_CATEGORIES = ("telegram", "google", "yandex", "discord", "other_unknown")

_CONFLICT_ACTIONS_BY_CODE: dict[str, tuple[str, ...]] = {
    "canonical_subscription_missing_end_date": ("skip",),
    "multiple_target_users_matched": ("skip", "select_target"),
}
_DEFAULT_CONFLICT_ACTIONS: tuple[str, ...] = ("skip",)


class UploadResponse(BaseModel):
    session_id: int
    duplicate_of_session_id: int | None = None


class SessionOut(BaseModel):
    id: int
    status: str
    stage: str
    file_sha256: str
    config: dict
    analysis_snapshot: dict
    selection_preview: dict
    total_selected: int
    processed: int
    successful: int
    merged: int
    skipped: int
    conflicts: int
    failed: int
    created_at: datetime


async def _build_session_out(db: AsyncSession, session: MigrationSession) -> SessionOut:
    result = await db.execute(select(MigrationItem.status, MigrationItem.snapshot, MigrationItem.target_user_id)
                               .where(MigrationItem.session_id == session.id))
    items = [{"status": row[0], "snapshot": row[1], "target_user_id": row[2]} for row in result.all()]
    preview = analyzer.build_selection_preview(items, session.config)
    return SessionOut(
        id=session.id, status=session.status, stage=session.stage, file_sha256=session.file_sha256,
        config=session.config, analysis_snapshot=session.analysis_snapshot, selection_preview=preview,
        total_selected=session.total_selected, processed=session.processed, successful=session.successful,
        merged=session.merged, skipped=session.skipped, conflicts=session.conflicts, failed=session.failed,
        created_at=session.created_at,
    )


async def _get_session_or_404(db: AsyncSession, session_id: int) -> MigrationSession:
    session = await db.get(MigrationSession, session_id)
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="session_not_found")
    return session


@router.post("/upload", response_model=UploadResponse, dependencies=[AdminAuth])
async def upload_backup(db: AsyncSession = DB, file: UploadFile = File(...)) -> UploadResponse:
    from app.config import settings

    max_bytes = settings.migration_upload_max_mb * 1024 * 1024
    hasher = hashlib.sha256()
    total_bytes = 0

    with tempfile.NamedTemporaryFile(delete=False, suffix=".json") as tmp:
        tmp_path = Path(tmp.name)
        try:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="file_too_large")
                hasher.update(chunk)
                tmp.write(chunk)

            tmp.flush()
            file_sha256 = hasher.hexdigest()

            try:
                parsed = await asyncio.to_thread(load_backup, str(tmp_path))
            except BackupParseError as exc:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=exc.code)
        finally:
            tmp_path.unlink(missing_ok=True)

    logger.info(
        "parsed Bedolaga backup: %d tariffs, %d users, %d subscriptions, sha256=%s",
        len(parsed["tariffs"]), len(parsed["users"]), len(parsed["subscriptions"]), file_sha256,
    )

    duplicate_result = await db.execute(
        select(MigrationSession.id).where(MigrationSession.file_sha256 == file_sha256).order_by(MigrationSession.id.desc())
    )
    duplicate_of_session_id = duplicate_result.scalars().first()

    migration_started_at = datetime.now(timezone.utc)
    session = MigrationSession(
        file_sha256=file_sha256, status="analyzing", stage="analyze",
        migration_started_at=migration_started_at,
    )
    db.add(session)
    await db.flush()

    subs_by_user: dict[int, list[dict]] = {}
    for sub in parsed["subscriptions"]:
        subs_by_user.setdefault(sub["user_id"], []).append(sub)

    traffic_limit_gb_by_tariff_id: dict[int, int | None] = {
        t["id"]: t.get("traffic_limit_gb") for t in parsed["tariffs"] if t.get("id") is not None
    }

    for user in parsed["users"]:
        user_subs = subs_by_user.get(user["id"], [])
        canonical = analyzer.select_canonical_subscription(user_subs)

        item_status = "pending"
        error_code = None
        warning_codes: list[str] = []
        source_subscription = None

        if canonical is not None:
            classification = analyzer.classify_subscription(canonical, migration_started_at)
            warning_codes.extend(classification.warning_codes)
            if classification.error_code:
                item_status = "conflict"
                error_code = classification.error_code
            source_subscription = {
                "id": canonical.get("id"), "status": canonical.get("status"), "is_trial": canonical.get("is_trial"),
                "start_date": canonical.get("start_date"), "end_date": canonical.get("end_date"),
                "device_limit": canonical.get("device_limit"), "tariff_id": canonical.get("tariff_id"),
                "autopay_enabled": canonical.get("autopay_enabled"), "autopay_period_days": canonical.get("autopay_period_days"),
                "short_uuid_key": extract_short_uuid_key(canonical),
                "traffic_limit_gb": traffic_limit_gb_by_tariff_id.get(canonical.get("tariff_id")),
                "effective_active": classification.effective_active if not classification.error_code else None,
                "effective_expired": classification.effective_expired if not classification.error_code else None,
            }

        match = await analyzer.match_existing_target_user(db, user)
        if match.potential_legacy_provider:
            warning_codes.append(f"potential_legacy_identity:{match.potential_legacy_provider}")
        target_user_id = None
        if match.conflicting_target_user_ids and item_status != "conflict":
            item_status = "conflict"
            error_code = "multiple_target_users_matched"
        elif match.target_user_id is not None:
            target_user_id = match.target_user_id

        verified_email_provider = extract_verified_email_provider(user)

        snapshot = {
            "telegram_id": user.get("telegram_id"), "google_id": user.get("google_id"),
            "yandex_id": user.get("yandex_id"), "discord_id": user.get("discord_id"),
            "auth_type": user.get("auth_type"), "user_status": user.get("status"),
            "balance_kopeks": user.get("balance_kopeks"), "referred_by_id": user.get("referred_by_id"),
            "email": user.get("email") if verified_email_provider else None,
            "email_verified": bool(verified_email_provider),
            "email_verified_provider": verified_email_provider,
            "matched_via": match.matched_via,
            "conflicting_target_user_ids": match.conflicting_target_user_ids,
            "source_subscription": source_subscription,
        }

        db.add(MigrationItem(
            session_id=session.id, source_user_id=user["id"],
            source_subscription_id=canonical.get("id") if canonical else None,
            target_user_id=target_user_id, status=item_status, error_code=error_code,
            warning_codes=warning_codes, snapshot=snapshot,
            existing_user_match=target_user_id is not None,
        ))

    analysis_snapshot = analyzer.build_analysis_snapshot(parsed["users"], parsed["subscriptions"], migration_started_at)
    analysis_snapshot["total_tariffs"] = len(parsed["tariffs"])
    analysis_snapshot["tariffs"] = parsed["tariffs"]
    analysis_snapshot["duplicate_of_session_id"] = duplicate_of_session_id

    session.analysis_snapshot = analysis_snapshot
    session.status = "ready"
    await db.commit()

    return UploadResponse(session_id=session.id, duplicate_of_session_id=duplicate_of_session_id)


@router.get("/{session_id}", response_model=SessionOut, dependencies=[AdminAuth])
async def get_session(session_id: int, db: AsyncSession = DB) -> SessionOut:
    session = await _get_session_or_404(db, session_id)
    return await _build_session_out(db, session)


@router.get("/{session_id}/tariffs", dependencies=[AdminAuth])
async def get_tariffs(session_id: int, db: AsyncSession = DB) -> list[dict]:
    session = await _get_session_or_404(db, session_id)
    return session.analysis_snapshot.get("tariffs", [])


class ItemOut(BaseModel):
    id: int
    source_user_id: int
    source_subscription_id: int | None
    target_user_id: int | None
    status: str
    existing_user_action: str | None
    error_code: str | None
    warning_codes: list[str]
    user_status: str | None = None
    effective_active: bool | None = None
    allowed_conflict_actions: list[str] = []
    conflicting_target_user_ids: list[int] | None = None
    conflict_resolution: dict | None = None


def _item_to_out(item: MigrationItem) -> ItemOut:
    sub = item.snapshot.get("source_subscription") or {}
    allowed_actions = (
        list(_CONFLICT_ACTIONS_BY_CODE.get(item.error_code, _DEFAULT_CONFLICT_ACTIONS))
        if item.status == "conflict" else []
    )
    candidate_ids = item.snapshot.get("conflicting_target_user_ids") if item.status == "conflict" else None
    return ItemOut(
        id=item.id, source_user_id=item.source_user_id, source_subscription_id=item.source_subscription_id,
        target_user_id=item.target_user_id, status=item.status, existing_user_action=item.existing_user_action,
        error_code=item.error_code, warning_codes=item.warning_codes,
        user_status=item.snapshot.get("user_status"), effective_active=sub.get("effective_active"),
        allowed_conflict_actions=allowed_actions, conflicting_target_user_ids=candidate_ids or None,
        conflict_resolution=item.conflict_resolution,
    )


@router.get("/{session_id}/items", response_model=list[ItemOut], dependencies=[AdminAuth])
async def list_items(
    session_id: int, status_filter: str | None = None, limit: int = 100, offset: int = 0, db: AsyncSession = DB
) -> list[ItemOut]:
    await _get_session_or_404(db, session_id)
    query = select(MigrationItem).where(MigrationItem.session_id == session_id)
    if status_filter:
        query = query.where(MigrationItem.status == status_filter)
    query = query.order_by(MigrationItem.source_user_id).limit(limit).offset(offset)
    result = await db.execute(query)
    return [_item_to_out(item) for item in result.scalars().all()]


class ConflictResolutionIn(BaseModel):
    code: str
    action: str
    user_id: int | None = None


class ItemConflictResolutionUpdate(BaseModel):
    conflict_resolution: ConflictResolutionIn


async def _apply_conflict_resolution(db: AsyncSession, item: MigrationItem, resolution: ConflictResolutionIn) -> None:
    if resolution.code != item.error_code:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="conflict_code_mismatch")

    allowed_actions = _CONFLICT_ACTIONS_BY_CODE.get(item.error_code, _DEFAULT_CONFLICT_ACTIONS)
    if resolution.action not in allowed_actions:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="unsupported_conflict_action")

    if resolution.action == "select_target":
        if resolution.user_id is None:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="user_id_required")
        candidate_ids = item.snapshot.get("conflicting_target_user_ids") or []
        if resolution.user_id not in candidate_ids:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="user_id_not_a_candidate")
        target = await db.get(User, resolution.user_id)
        if target is None:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="target_user_not_found")

    if resolution.action == "skip":
        item.conflict_resolution = {"code": resolution.code, "action": "skip"}
        item.status = "skipped"
        item.error_code = None
        item.completed_at = datetime.now(timezone.utc)
    else:
        item.conflict_resolution = resolution.model_dump(exclude_none=True)
        item.status = "pending"
        item.error_code = None
        item.completed_at = None


class ConfigUpdate(BaseModel):
    tariff_mapping: dict[str, dict] | None = None
    user_scope: str | None = None
    provider_filter: dict[str, bool] | None = None
    existing_user_default_action: str | None = None
    existing_user_overrides: dict[str, str] | None = None
    conflict_resolutions: dict[str, dict] | None = None


@router.patch("/{session_id}/config", response_model=SessionOut, dependencies=[AdminAuth])
async def update_config(session_id: int, body: ConfigUpdate, db: AsyncSession = DB) -> SessionOut:
    session = await _get_session_or_404(db, session_id)
    if session.status != "ready":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="config_immutable_once_running")

    if body.user_scope is not None and body.user_scope not in _VALID_USER_SCOPES:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="invalid_user_scope")
    if body.provider_filter is not None:
        for category in body.provider_filter:
            if category not in _VALID_PROVIDER_CATEGORIES:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="invalid_provider_category")

    new_config = dict(session.config)
    for field_name, value in body.model_dump(exclude_unset=True).items():
        new_config[field_name] = value
    session.config = new_config

    if body.conflict_resolutions is not None:
        for item_id_str, entry in body.conflict_resolutions.items():
            try:
                item_id = int(item_id_str)
            except (TypeError, ValueError):
                continue
            item = await db.get(MigrationItem, item_id)
            if item is None or item.session_id != session.id or item.status != "conflict":
                continue
            action = "skip" if entry.get("action") in (None, "exclude") else entry.get("action")
            try:
                resolution = ConflictResolutionIn(code=entry.get("code") or item.error_code, action=action)
                await _apply_conflict_resolution(db, item, resolution)
            except HTTPException:
                continue

    await db.commit()
    return await _build_session_out(db, session)


@router.patch("/{session_id}/items/{item_id}", response_model=ItemOut, dependencies=[AdminAuth])
async def resolve_item_conflict(
    session_id: int, item_id: int, body: ItemConflictResolutionUpdate, db: AsyncSession = DB
) -> ItemOut:
    item = await db.get(MigrationItem, item_id)
    if item is None or item.session_id != session_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="item_not_found")
    if item.status != "conflict":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="item_not_conflict")

    await _apply_conflict_resolution(db, item, body.conflict_resolution)
    await db.commit()
    return _item_to_out(item)


class ValidateResponse(BaseModel):
    ready: bool
    blocking_reasons: list[str]


async def _compute_validation(db: AsyncSession, session: MigrationSession) -> ValidateResponse:
    reasons: list[str] = []

    result = await db.execute(select(MigrationItem.id, MigrationItem.status).where(MigrationItem.session_id == session.id))
    unresolved_conflicts = [item_id for item_id, item_status in result.all() if item_status == "conflict"]

    for item_id in unresolved_conflicts:
        reasons.append(f"unresolved_conflict:{item_id}")

    return ValidateResponse(ready=not reasons, blocking_reasons=reasons)


@router.post("/{session_id}/validate", response_model=ValidateResponse, dependencies=[AdminAuth])
async def validate_session(session_id: int, db: AsyncSession = DB) -> ValidateResponse:
    session = await _get_session_or_404(db, session_id)
    return await _compute_validation(db, session)


async def _run_in_background(session_id: int) -> None:
    async with AsyncSessionFactory() as db:
        session = await db.get(MigrationSession, session_id)
        if session is None:
            return
        try:
            await runner.run_migration(db, session)
        except Exception:
            logger.exception("bedolaga migration session %s crashed", session_id)
            session.status = "failed"
            await db.commit()
        finally:
            sse.publish_migration(session_id, "status", {"status": session.status, "stage": session.stage})
            sse.publish_migration(session_id, "completed", {
                "status": session.status, "successful": session.successful, "merged": session.merged,
                "skipped": session.skipped, "conflicts": session.conflicts, "failed": session.failed,
            })
            _running_tasks.pop(session_id, None)


@router.post("/{session_id}/start", response_model=SessionOut, dependencies=[AdminAuth])
async def start_session(session_id: int, db: AsyncSession = DB) -> SessionOut:
    session = await _get_session_or_404(db, session_id)
    if session.status != "ready":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="session_not_ready")

    validation = await _compute_validation(db, session)
    if not validation.ready:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "validation_failed", "reasons": validation.blocking_reasons},
        )

    await runner.apply_scope_filter(db, session)

    session.total_selected = await db.scalar(
        select(func.count()).select_from(MigrationItem).where(
            MigrationItem.session_id == session_id, MigrationItem.status.not_in(("conflict", "excluded"))
        )
    )
    session.status = "running"
    session.started_at = datetime.now(timezone.utc)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="another_session_already_active")

    _running_tasks[session_id] = asyncio.create_task(_run_in_background(session_id))
    return await _build_session_out(db, session)


@router.post("/{session_id}/stop", response_model=SessionOut, dependencies=[AdminAuth])
async def stop_session(session_id: int, db: AsyncSession = DB) -> SessionOut:
    session = await _get_session_or_404(db, session_id)
    if session.status != "running":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="session_not_running")
    session.status = "stop_requested"
    await db.commit()
    return await _build_session_out(db, session)


_RESUMABLE_STATUSES = ("stopped", "completed", "completed_with_errors")


@router.post("/{session_id}/resume", response_model=SessionOut, dependencies=[AdminAuth])
async def resume_session(session_id: int, db: AsyncSession = DB) -> SessionOut:
    session = await _get_session_or_404(db, session_id)
    if session.status not in _RESUMABLE_STATUSES:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="session_not_stopped")
    if session.status in ("completed", "completed_with_errors"):
        pending_result = await db.execute(
            select(MigrationItem.id)
            .where(MigrationItem.session_id == session_id, MigrationItem.status == "pending")
            .limit(1)
        )
        if pending_result.scalar_one_or_none() is None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="nothing_to_resume")
    session.status = "running"
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="another_session_already_active")

    _running_tasks[session_id] = asyncio.create_task(_run_in_background(session_id))
    return await _build_session_out(db, session)


class RepairClassificationOut(BaseModel):
    bucket_a_reapply_source_priority: int
    bucket_b_reopen_renewal_period_unresolved_skips: int
    bucket_c_excluded_untouched: int
    bucket_d_genuine_conflicts_untouched: int
    other_untouched: int
    total_will_reopen: int


@router.get("/{session_id}/repair/dry-run", response_model=RepairClassificationOut, dependencies=[AdminAuth])
async def repair_dry_run(session_id: int, db: AsyncSession = DB) -> RepairClassificationOut:
    session = await _get_session_or_404(db, session_id)
    classification = await repair.classify_session_for_repair(db, session)
    return RepairClassificationOut(**classification.to_summary())


@router.post("/{session_id}/repair/apply", response_model=RepairClassificationOut, dependencies=[AdminAuth])
async def repair_apply(session_id: int, db: AsyncSession = DB) -> RepairClassificationOut:
    session = await _get_session_or_404(db, session_id)
    if session.status not in ("completed", "completed_with_errors", "stopped"):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="session_not_in_a_repairable_state")
    classification = await repair.apply_repair(db, session)
    return RepairClassificationOut(**classification.to_summary())


@router.post("/{session_id}/items/{item_id}/retry", response_model=ItemOut, dependencies=[AdminAuth])
async def retry_item(session_id: int, item_id: int, db: AsyncSession = DB) -> ItemOut:
    item = await db.get(MigrationItem, item_id)
    if item is None or item.session_id != session_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="item_not_found")
    if item.status != "failed":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="item_not_failed")
    item.status = "pending"
    item.error_code = None
    await db.commit()
    return _item_to_out(item)


@router.get("/{session_id}/stream")
async def stream_session(session_id: int, session: dict = AdminAuthSSE):
    queue = sse.subscribe_migration(session_id)

    return StreamingResponse(
        sse.event_stream(queue, partial(sse.unsubscribe_migration, session_id, queue)), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/{session_id}/report", dependencies=[AdminAuth])
async def get_report(session_id: int, db: AsyncSession = DB) -> dict:
    session = await _get_session_or_404(db, session_id)
    if session.status not in ("completed", "completed_with_errors"):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="session_not_finished")
    return {
        "status": session.status, "total_selected": session.total_selected, "processed": session.processed,
        "successful": session.successful, "merged": session.merged, "skipped": session.skipped,
        "conflicts": session.conflicts, "failed": session.failed,
        "reconciliation_failures": session.reconciliation_failures, "completed_at": session.completed_at,
    }
