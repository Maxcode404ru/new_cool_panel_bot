"""Persist backup jobs and deduplicate scheduled jobs by UTC day."""

from datetime import datetime, time, timedelta, timezone
from uuid import uuid4

from sqlalchemy import case, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BackupJob


def parse_database_time(value: str) -> time:
    digits = value[:2] + value[3:]
    if len(value) != 5 or value[2] != ":" or not digits.isascii() or not digits.isdigit():
        raise ValueError("invalid_backup_time")
    try:
        hour = int(value[:2])
        minute = int(value[3:])
        return time(hour, minute)
    except ValueError as exc:
        raise ValueError("invalid_backup_time") from exc


async def enqueue_manual(db: AsyncSession) -> BackupJob:
    job = BackupJob(id=uuid4().hex, kind="recovery", status="queued")
    db.add(job)
    await db.flush()
    return job


async def enqueue_due(db: AsyncSession, database_time: str, now: datetime | None = None) -> None:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        raise ValueError("backup_time_requires_timezone")
    current = current.astimezone(timezone.utc)
    when = parse_database_time(database_time)
    # Retry the newest failed scheduled job from a previous UTC day unless a
    # newer successful backup of the same kind already covers it. This avoids
    # replaying an entire stale backlog after a long outage.
    for kind in ("logs", "recovery"):
        result = await db.execute(select(BackupJob).where(
            BackupJob.kind == kind, BackupJob.scheduled_for.is_not(None),
            BackupJob.scheduled_for <= current.date(),
        ).order_by(BackupJob.scheduled_for.desc()).limit(1).with_for_update())
        previous = result.scalar_one_or_none()
        if (previous is not None and previous.scheduled_for < current.date()
                and previous.status == "failed" and previous.completed_at is not None
                and previous.completed_at <= current - timedelta(minutes=15)):
            previous.status = "queued"
            previous.error_code = None
            previous.started_at = None
            previous.completed_at = None
    due = ["logs"]
    if current.time().replace(tzinfo=None) >= when:
        due.append("recovery")
    for kind in due:
        statement = insert(BackupJob).values(
            id=uuid4().hex, kind=kind, status="queued", scheduled_for=current.date(),
        ).on_conflict_do_update(
            constraint="uq_backup_job_schedule",
            set_={"status": "queued", "error_code": None, "started_at": None, "completed_at": None},
            where=(BackupJob.status == "failed") & (BackupJob.completed_at <= current - timedelta(minutes=15)),
        )
        await db.execute(statement)


async def claim_next(db: AsyncSession, now: datetime | None = None) -> BackupJob | None:
    result = await db.execute(
        select(BackupJob).where(BackupJob.status == "queued")
        .order_by(case((BackupJob.kind == "logs", 0), else_=1), BackupJob.created_at, BackupJob.id).limit(1)
        .with_for_update(skip_locked=True)
    )
    job = result.scalar_one_or_none()
    if job is not None:
        job.status = "running"
        job.started_at = now or datetime.now(timezone.utc)
        job.attempt_count += 1
        await db.flush()
    return job
