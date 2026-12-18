from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from app.models import BackupJob
from app.services.backup_jobs import claim_next, enqueue_due, enqueue_manual, parse_database_time


@pytest.mark.parametrize("value", ["4:00", "24:00", "12:60", "test!", "01:-1", "１１:００"])
def test_invalid_schedule_is_rejected(value):
    with pytest.raises(ValueError):
        parse_database_time(value)


async def test_scheduled_jobs_are_unique_per_kind_and_utc_day(db):
    before = datetime(2026, 12, 11, 3, 59, tzinfo=timezone.utc)
    after = datetime(2026, 12, 11, 4, 0, tzinfo=timezone.utc)
    await enqueue_due(db, "04:00", before)
    await enqueue_due(db, "04:00", before)
    await enqueue_due(db, "04:00", after)
    await enqueue_due(db, "04:00", after)
    await enqueue_manual(db)
    await db.commit()
    jobs = (await db.execute(select(BackupJob))).scalars().all()
    assert len(jobs) == 3
    assert sorted(job.kind for job in jobs) == ["logs", "recovery", "recovery"]
    assert len([job for job in jobs if job.scheduled_for is None]) == 1
    claimed = await claim_next(db, after)
    assert claimed and claimed.status == "running" and claimed.started_at == after


async def test_failed_scheduled_jobs_retry_after_delay(db):
    from datetime import timedelta
    now = datetime(2026, 12, 11, 4, 0, tzinfo=timezone.utc)
    await enqueue_due(db, "04:00", now)
    await db.commit()
    result = await db.execute(select(BackupJob).where(BackupJob.kind == "recovery"))
    job = result.scalar_one()
    job.status = "failed"
    job.error_code = "backup_failed"
    job.completed_at = now
    await db.commit()
    await enqueue_due(db, "04:00", now + timedelta(minutes=14))
    await db.commit()
    await db.refresh(job)
    assert job.status == "failed"
    await enqueue_due(db, "04:00", now + timedelta(minutes=15))
    await db.commit()
    await db.refresh(job)
    assert job.status == "queued" and job.error_code is None


async def test_failed_job_retries_after_midnight_without_replaying_covered_history(db):
    from datetime import timedelta
    previous_day = datetime(2026, 12, 10, 23, 50, tzinfo=timezone.utc)
    await enqueue_due(db, "04:00", previous_day)
    await db.commit()
    result = await db.execute(select(BackupJob).where(BackupJob.kind == "recovery"))
    job = result.scalar_one()
    job.status, job.error_code, job.completed_at = "failed", "backup_failed", previous_day
    await db.commit()
    await enqueue_due(db, "04:00", previous_day + timedelta(minutes=15))
    await db.commit()
    await db.refresh(job)
    assert job.status == "queued" and job.scheduled_for == previous_day.date()
    job.status, job.completed_at = "failed", previous_day
    db.add(BackupJob(id="f" * 32, kind="recovery", status="completed",
                     scheduled_for=(previous_day + timedelta(days=1)).date()))
    await db.commit()
    await enqueue_due(db, "04:00", previous_day + timedelta(days=2))
    await db.commit()
    await db.refresh(job)
    assert job.status == "failed"


async def test_newest_failure_in_cooldown_does_not_replay_older_failures(db):
    from datetime import timedelta
    now = datetime(2026, 12, 12, 1, 0, tzinfo=timezone.utc)
    for offset in (3, 2, 1):
        db.add(BackupJob(id=str(offset) * 32, kind="recovery", status="failed",
                         scheduled_for=(now - timedelta(days=offset)).date(),
                         completed_at=now - timedelta(minutes=5 if offset == 1 else 30)))
    await db.commit()
    await enqueue_due(db, "04:00", now)
    await db.commit()
    jobs = (await db.execute(select(BackupJob).where(BackupJob.kind == "recovery"))).scalars().all()
    assert all(job.status == "failed" for job in jobs)
    await enqueue_due(db, "04:00", now + timedelta(minutes=10))
    await db.commit()
    for job in jobs:
        await db.refresh(job)
    assert [job.scheduled_for for job in jobs if job.status == "queued"] == [(now - timedelta(days=1)).date()]
