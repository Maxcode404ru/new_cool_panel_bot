"""Durable cleanup of Remnawave profiles detached by account merges."""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import and_, or_, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.config import settings
from app.database import AsyncSessionFactory
from app.models import RemnawaveProfileCleanupJob, User
from app.services import remnawave
from app.services.subscription_segments import lock_accounting

logger = logging.getLogger(__name__)

_PROFILE_LOCK_PREFIX = "remnawave-profile-cleanup"


class CleanupIntentConflict(RuntimeError):
    """A cleanup intent for this profile identity already exists."""


@dataclass(frozen=True)
class CleanupResult:
    terminal: str | None
    resolution: str | None = None
    error_code: str | None = None
    stale: bool = False


def valid_profile_id(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value


def _safe_username(value: Any) -> str | None:
    if isinstance(value, str) and 0 < len(value) <= 64:
        return value
    return None


async def get_cleanup_job_by_profile_id(
    db: AsyncSession, profile_id: int,
) -> RemnawaveProfileCleanupJob | None:
    return await db.scalar(
        select(RemnawaveProfileCleanupJob)
        .where(RemnawaveProfileCleanupJob.remnawave_profile_id == profile_id)
        .limit(1)
    )


async def enqueue_account_merge_cleanup(
    db: AsyncSession,
    *,
    profile_id: int,
    source_user: User,
    canonical_user_id: int,
    profile_username: str | None = None,
) -> RemnawaveProfileCleanupJob:
    """Stage one durable intent in the caller's merge transaction; do not commit."""
    normalized_id = valid_profile_id(profile_id)
    if normalized_id is None:
        raise ValueError("invalid Remnawave profile id")
    existing = await get_cleanup_job_by_profile_id(db, normalized_id)
    if existing is not None:
        raise CleanupIntentConflict("remnawave_cleanup_intent_conflict")
    snapshot = source_user.remnawave_profile_snapshot if isinstance(source_user.remnawave_profile_snapshot, dict) else {}
    username = _safe_username(profile_username)
    if username is None:
        username = _safe_username(source_user.remnawave_username)
    if username is None:
        username = _safe_username(snapshot.get("username"))
    now = datetime.now(timezone.utc)
    job = RemnawaveProfileCleanupJob(
        remnawave_profile_id=normalized_id,
        source_user_id=source_user.id,
        canonical_user_id=canonical_user_id,
        profile_username=username,
        reason="account_merge",
        status="pending",
        attempt_count=0,
        next_attempt_at=now,
    )
    db.add(job)
    await db.flush()
    return job


async def enqueue_created_profile_cleanup(
    db: AsyncSession,
    *,
    profile_id: int,
    source_user_id: int | None,
    canonical_user_id: int | None,
    profile_username: str | None = None,
) -> RemnawaveProfileCleanupJob | None:
    """Persist cleanup for a profile created while its user was being merged."""
    normalized_id = valid_profile_id(profile_id)
    if normalized_id is None:
        return None
    existing = await get_cleanup_job_by_profile_id(db, normalized_id)
    if existing is not None:
        return existing
    job = RemnawaveProfileCleanupJob(
        remnawave_profile_id=normalized_id,
        source_user_id=source_user_id,
        canonical_user_id=canonical_user_id,
        profile_username=_safe_username(profile_username),
        reason="account_merge_race",
        status="pending",
        attempt_count=0,
        next_attempt_at=datetime.now(timezone.utc),
    )
    db.add(job)
    await db.flush()
    return job


async def profile_binding_blocked(
    db: AsyncSession,
    profile_id: Any,
    *,
    user_id: int | None = None,
    current_numeric_id: int | None = None,
) -> bool:
    """Return True when a new binding of this profile identity is fenced.

    Callers must hold the accounting transaction lock (and the user row lock
    when binding to an existing user). Updating a user's already-owned
    profile is not a new binding and remains allowed.
    """
    normalized_id = valid_profile_id(profile_id)
    if normalized_id is None:
        return True
    if (
        user_id is not None
        and current_numeric_id is not None
        and valid_profile_id(current_numeric_id) == normalized_id
    ):
        return False
    existing = await db.scalar(
        select(RemnawaveProfileCleanupJob.id)
        .where(RemnawaveProfileCleanupJob.remnawave_profile_id == normalized_id)
        .limit(1)
    )
    return existing is not None


async def profile_identity_application_allowed(
    db: AsyncSession,
    *,
    user: User,
    raw: Any,
) -> bool:
    """Fail-closed guard for applying a panel profile identity to a user.

    Callers hold the accounting lock and the user row lock. A missing,
    malformed or non-positive numeric id is never accepted, and a new binding
    is refused while a cleanup record exists for that exact profile id.
    """
    if user.merged_into_user_id is not None or not isinstance(raw, dict):
        return False
    remote_id = valid_profile_id(raw.get("id"))
    if remote_id is None:
        return False
    return not await profile_binding_blocked(
        db,
        remote_id,
        user_id=user.id,
        current_numeric_id=user.remnawave_numeric_id,
    )


async def _active_profile_owner(db: AsyncSession, profile_id: int) -> bool:
    return (
        await db.scalar(
            select(User.id).where(User.remnawave_numeric_id == profile_id).limit(1)
        )
    ) is not None


def _profile_lock_key(profile_id: int) -> int:
    raw = hashlib.blake2b(
        f"{_PROFILE_LOCK_PREFIX}:{profile_id}".encode("utf-8"), digest_size=8
    ).digest()
    return int.from_bytes(raw, byteorder="big", signed=True)


async def _try_profile_lock(engine: AsyncEngine, profile_id: int):
    connection = await engine.connect()
    try:
        acquired = bool(
            await connection.scalar(
                text("SELECT pg_try_advisory_lock(:key)"),
                {"key": _profile_lock_key(profile_id)},
            )
        )
        if not acquired:
            await connection.close()
            return None
        await connection.commit()
        return connection
    except BaseException:
        await connection.close()
        raise


async def _release_profile_lock(connection, profile_id: int) -> None:
    try:
        await connection.execute(
            text("SELECT pg_advisory_unlock(:key)"),
            {"key": _profile_lock_key(profile_id)},
        )
        await connection.commit()
    except Exception:  # noqa: BLE001
        logger.warning(
            "Failed to release Remnawave cleanup advisory lock; closing connection"
        )
        try:
            await connection.rollback()
        except Exception:  # noqa: BLE001
            pass
    finally:
        try:
            await connection.close()
        except Exception:  # noqa: BLE001
            logger.warning("Failed to close Remnawave cleanup lock connection")


def _engine_for_session(db: AsyncSession) -> AsyncEngine | None:
    for candidate in (getattr(db, "bind", None), db.get_bind()):
        if isinstance(candidate, AsyncEngine):
            return candidate
        inner = getattr(candidate, "engine", None)
        if isinstance(inner, AsyncEngine):
            return inner
    return None


def _engine_for_factory(factory) -> AsyncEngine | None:
    bind = getattr(factory, "kw", {}).get("bind") if hasattr(factory, "kw") else None
    if isinstance(bind, AsyncEngine):
        return bind
    inner = getattr(bind, "engine", None)
    if isinstance(inner, AsyncEngine):
        return inner
    return None


def _retry_delay_seconds(attempt_count: int) -> int:
    base = max(settings.remnawave_profile_cleanup_retry_base_seconds, 0)
    cap = max(settings.remnawave_profile_cleanup_retry_max_seconds, base)
    exponent = max(attempt_count - 1, 0)
    return min(cap, base * (2 ** min(exponent, 20)))


async def _claim_job(
    db: AsyncSession,
    job_id: int,
    *,
    now: datetime,
) -> tuple[bool, str, bool]:
    """Fence and claim one job under the accounting lock, then commit.

    The third value allows DELETE. A stale ``dispatching`` claim that already
    consumed the final attempt may only perform a read-only reconciliation so
    a crash after a successful DELETE can still confirm A025 absence.
    """
    await lock_accounting(db)
    job = await db.scalar(
        select(RemnawaveProfileCleanupJob)
        .where(RemnawaveProfileCleanupJob.id == job_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if job is None or job.status not in ("pending", "dispatching"):
        await db.rollback()
        return False, "skip", False
    if job.status == "pending" and job.next_attempt_at > now:
        await db.rollback()
        return False, "skip", False
    at_limit = job.attempt_count >= settings.remnawave_profile_cleanup_max_attempts
    if at_limit and job.status == "pending":
        job.status = "blocked"
        job.error_code = "retry_exhausted"
        job.claim_token = None
        await db.commit()
        return False, "blocked", False
    if await _active_profile_owner(db, job.remnawave_profile_id):
        job.status = "blocked"
        job.error_code = "ownership_conflict"
        job.claim_token = None
        await db.commit()
        return False, "blocked", False
    recovery_read_only = at_limit and job.status == "dispatching"
    job.status = "dispatching"
    if not recovery_read_only:
        job.attempt_count += 1
    job.claim_token = uuid4().hex
    job.last_attempt_at = now
    job.started_at = job.started_at or now
    job.error_code = None
    job.next_attempt_at = now
    await db.commit()
    return True, job.claim_token, not recovery_read_only


async def _recheck_before_delete(
    session_factory,
    *,
    job_id: int,
    profile_id: int,
    claim_token: str,
) -> str:
    """Confirm the durable claim and ownership still hold just before DELETE."""
    async with session_factory() as db:
        await lock_accounting(db)
        job = await db.scalar(
            select(RemnawaveProfileCleanupJob)
            .where(RemnawaveProfileCleanupJob.id == job_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if (
            job is None
            or job.status != "dispatching"
            or job.claim_token != claim_token
            or job.remnawave_profile_id != profile_id
        ):
            await db.rollback()
            return "stale"
        if await _active_profile_owner(db, profile_id):
            await db.rollback()
            return "ownership_conflict"
        await db.commit()
        return "ok"


async def _reconcile_remote_profile(
    session_factory,
    *,
    job_id: int,
    profile_id: int,
    profile_username: str | None,
    claim_token: str,
    allow_delete: bool = True,
) -> CleanupResult:
    try:
        remote = await remnawave.get_user_for_cleanup(profile_id)
    except remnawave.RemnawaveAuthError:
        return CleanupResult(terminal="blocked", error_code="remnawave_auth_failed")
    except remnawave.RemnawaveUnexpectedResponse:
        return CleanupResult(terminal="blocked", error_code="remnawave_ambiguous_response")
    except remnawave.RemnawaveUnavailable:
        return CleanupResult(terminal=None, error_code="remnawave_unavailable")
    except remnawave.RemnawaveError:
        return CleanupResult(terminal="blocked", error_code="remnawave_request_failed")
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Remnawave cleanup read failed for job %s: %s", job_id, type(exc).__name__
        )
        return CleanupResult(terminal="blocked", error_code="internal_error")

    if remote is None:
        return CleanupResult(terminal="completed", resolution="already_absent")

    remote_id = valid_profile_id(remote.get("id"))
    if remote_id != profile_id:
        return CleanupResult(terminal="blocked", error_code="profile_identity_mismatch")
    if profile_username is not None and remote.get("username") != profile_username:
        return CleanupResult(terminal="blocked", error_code="profile_identity_mismatch")
    if not allow_delete:
        return CleanupResult(terminal="blocked", error_code="retry_exhausted")

    recheck = await _recheck_before_delete(
        session_factory, job_id=job_id, profile_id=profile_id, claim_token=claim_token
    )
    if recheck == "stale":
        return CleanupResult(terminal=None, stale=True)
    if recheck == "ownership_conflict":
        return CleanupResult(terminal="blocked", error_code="ownership_conflict")

    try:
        outcome = await remnawave.delete_user_for_cleanup(profile_id)
    except remnawave.RemnawaveAuthError:
        return CleanupResult(terminal="blocked", error_code="remnawave_auth_failed")
    except remnawave.RemnawaveUnexpectedResponse:
        return CleanupResult(terminal="blocked", error_code="remnawave_ambiguous_response")
    except remnawave.RemnawaveUnavailable:
        return CleanupResult(terminal=None, error_code="remnawave_unavailable")
    except remnawave.RemnawaveError:
        return CleanupResult(terminal="blocked", error_code="remnawave_delete_rejected")
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Remnawave cleanup delete failed for job %s: %s", job_id, type(exc).__name__
        )
        return CleanupResult(terminal="blocked", error_code="internal_error")
    if outcome in ("deleted", "already_absent"):
        return CleanupResult(terminal="completed", resolution=outcome)
    return CleanupResult(terminal="blocked", error_code="remnawave_ambiguous_response")


async def _record_outcome(
    session_factory,
    *,
    job_id: int,
    claim_token: str,
    result: CleanupResult,
    now: datetime,
) -> str:
    async with session_factory() as db:
        await lock_accounting(db)
        job = await db.scalar(
            select(RemnawaveProfileCleanupJob)
            .where(RemnawaveProfileCleanupJob.id == job_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if (
            job is None
            or job.status != "dispatching"
            or job.claim_token != claim_token
        ):
            await db.rollback()
            logger.warning("Ignored stale Remnawave cleanup claim for job %s", job_id)
            return "stale"
        if result.stale:
            await db.rollback()
            return "stale"
        if result.terminal == "completed":
            job.status = "completed"
            job.resolution = result.resolution
            job.error_code = None
            job.claim_token = None
            job.completed_at = now
            job.next_attempt_at = now
            await db.commit()
            return result.resolution or "completed"
        if result.terminal == "blocked":
            job.status = "blocked"
            job.error_code = result.error_code or "blocked"
            job.claim_token = None
            await db.commit()
            return "blocked"
        if job.attempt_count >= settings.remnawave_profile_cleanup_max_attempts:
            job.status = "blocked"
            job.error_code = "retry_exhausted"
            job.claim_token = None
            await db.commit()
            return "blocked"
        job.status = "pending"
        job.error_code = result.error_code or "retry"
        job.claim_token = None
        job.next_attempt_at = now + timedelta(
            seconds=_retry_delay_seconds(job.attempt_count)
        )
        await db.commit()
        return "retried"


async def _process_one(
    factory,
    engine: AsyncEngine,
    *,
    job_id: int,
    profile_id: int,
    now: datetime,
) -> str:
    lock_connection = await _try_profile_lock(engine, profile_id)
    if lock_connection is None:
        return "busy"
    try:
        async with factory() as db:
            claimed, claim_token, allow_delete = await _claim_job(db, job_id, now=now)
            if not claimed:
                return claim_token
            job = await db.get(
                RemnawaveProfileCleanupJob, job_id, populate_existing=True
            )
            if job is None or job.remnawave_profile_id != profile_id:
                return "skip"
            profile_username = job.profile_username
        result = await _reconcile_remote_profile(
            factory,
            job_id=job_id,
            profile_id=profile_id,
            profile_username=profile_username,
            claim_token=claim_token,
            allow_delete=allow_delete,
        )
        return await _record_outcome(
            factory,
            job_id=job_id,
            claim_token=claim_token,
            result=result,
            now=now,
        )
    finally:
        await _release_profile_lock(lock_connection, profile_id)


async def process_remnawave_profile_cleanups(
    session_factory=None,
    *,
    now: datetime | None = None,
    limit: int | None = None,
) -> dict[str, int]:
    factory = session_factory or AsyncSessionFactory
    now = now or datetime.now(timezone.utc)
    batch_size = limit or settings.remnawave_profile_cleanup_batch_size
    engine = _engine_for_factory(factory)
    if engine is None:
        async with factory() as probe:
            engine = _engine_for_session(probe)
    if engine is None:
        raise RuntimeError("async database engine unavailable")
    async with factory() as db:
        rows = (
            await db.execute(
                select(
                    RemnawaveProfileCleanupJob.id,
                    RemnawaveProfileCleanupJob.remnawave_profile_id,
                )
                .where(
                    or_(
                        and_(
                            RemnawaveProfileCleanupJob.status == "pending",
                            RemnawaveProfileCleanupJob.next_attempt_at <= now,
                        ),
                        RemnawaveProfileCleanupJob.status == "dispatching",
                    )
                )
                .order_by(RemnawaveProfileCleanupJob.id)
                .limit(batch_size)
            )
        ).all()
        await db.rollback()
    counts: dict[str, int] = {
        "deleted": 0,
        "already_absent": 0,
        "retried": 0,
        "blocked": 0,
        "busy": 0,
        "skip": 0,
        "stale": 0,
    }
    for job_id, profile_id in rows:
        outcome = await _process_one(
            factory, engine, job_id=job_id, profile_id=profile_id, now=now
        )
        counts[outcome] = counts.get(outcome, 0) + 1
    return counts


async def retry_blocked_cleanup_job(
    db: AsyncSession, job_id: int, *, now: datetime | None = None
) -> RemnawaveProfileCleanupJob | None:
    """Operator action: requeue a blocked cleanup intent after review."""
    now = now or datetime.now(timezone.utc)
    await lock_accounting(db)
    job = await db.scalar(
        select(RemnawaveProfileCleanupJob)
        .where(RemnawaveProfileCleanupJob.id == job_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if job is None or job.status != "blocked":
        await db.rollback()
        return None
    job.status = "pending"
    job.attempt_count = 0
    job.claim_token = None
    job.error_code = None
    job.completed_at = None
    job.next_attempt_at = now
    await db.commit()
    await db.refresh(job)
    return job


async def resolve_blocked_cleanup_job(
    db: AsyncSession,
    job_id: int,
    *,
    resolution: str,
    require_no_active_owner: bool = False,
    now: datetime | None = None,
) -> RemnawaveProfileCleanupJob | None:
    """Operator action: close a blocked intent without DELETE after remote review."""
    if resolution not in ("operator_confirmed_absent", "operator_cancelled"):
        raise ValueError("invalid cleanup resolution")
    now = now or datetime.now(timezone.utc)
    await lock_accounting(db)
    job = await db.scalar(
        select(RemnawaveProfileCleanupJob)
        .where(RemnawaveProfileCleanupJob.id == job_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if job is None or job.status != "blocked":
        await db.rollback()
        return None
    if require_no_active_owner and await _active_profile_owner(
        db, job.remnawave_profile_id
    ):
        await db.rollback()
        return None
    job.status = "completed"
    job.resolution = resolution
    job.claim_token = None
    job.completed_at = now
    await db.commit()
    await db.refresh(job)
    return job


async def list_cleanup_jobs(
    db: AsyncSession,
    *,
    after_id: int = 0,
    limit: int = 100,
    status: str | None = None,
) -> list[RemnawaveProfileCleanupJob]:
    query = select(RemnawaveProfileCleanupJob).where(
        RemnawaveProfileCleanupJob.id > after_id
    )
    if status is not None:
        query = query.where(RemnawaveProfileCleanupJob.status == status)
    result = await db.execute(
        query.order_by(RemnawaveProfileCleanupJob.id).limit(min(max(limit, 1), 500))
    )
    return list(result.scalars().all())
