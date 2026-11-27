import asyncio
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException

from app.api.v1 import admin_migrations
from app.api.v1.admin_migrations import resume_session, retry_item, start_session, stop_session
from app.models import MigrationItem, MigrationSession


async def _make_ready_session(db, config=None) -> MigrationSession:
    session = MigrationSession(
        file_sha256="b" * 64, status="ready", stage="analyze",
        migration_started_at=datetime.now(timezone.utc), config=config or {},
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return session


async def test_start_requires_ready_status(db):
    session = await _make_ready_session(db)
    session.status = "running"
    await db.commit()

    with pytest.raises(HTTPException) as exc_info:
        await start_session(session.id, db=db)
    assert exc_info.value.status_code == 409


async def test_start_blocks_on_failed_validation(db):
    session = await _make_ready_session(db)
    item = MigrationItem(
        session_id=session.id, source_user_id=1, status="conflict",
        error_code="canonical_subscription_missing_end_date",
        snapshot={"telegram_id": 1, "source_subscription": {"tariff_id": 10, "end_date": None}},
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)

    with pytest.raises(HTTPException) as exc_info:
        await start_session(session.id, db=db)
    assert exc_info.value.status_code == 409
    assert f"unresolved_conflict:{item.id}" in exc_info.value.detail["reasons"]


async def test_start_runs_the_session_to_completion(db):
    session = await _make_ready_session(db)
    item = MigrationItem(
        session_id=session.id, source_user_id=1, status="pending",
        snapshot={"telegram_id": 900555001, "balance_kopeks": 1000, "referred_by_id": None, "source_subscription": None},
    )
    db.add(item)
    await db.commit()

    result = await start_session(session.id, db=db)
    assert result.status == "running"

    task = admin_migrations._running_tasks.get(session.id)
    if task is not None:
        await asyncio.wait_for(task, timeout=60)
    await db.refresh(session)

    assert session.status == "completed"
    assert session.successful == 1


async def test_second_concurrent_start_is_rejected_by_db_lock(db):
    first = await _make_ready_session(db)
    first.status = "running"
    await db.commit()

    second = MigrationSession(file_sha256="c" * 64, status="ready", stage="analyze", migration_started_at=datetime.now(timezone.utc))
    db.add(second)
    await db.commit()
    await db.refresh(second)

    with pytest.raises(HTTPException) as exc_info:
        await start_session(second.id, db=db)
    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == "another_session_already_active"


async def test_stop_requires_running(db):
    session = await _make_ready_session(db)
    with pytest.raises(HTTPException) as exc_info:
        await stop_session(session.id, db=db)
    assert exc_info.value.status_code == 409


async def test_resume_requires_stopped(db):
    session = await _make_ready_session(db)
    with pytest.raises(HTTPException) as exc_info:
        await resume_session(session.id, db=db)
    assert exc_info.value.status_code == 409


async def test_retry_requires_failed_item(db):
    session = await _make_ready_session(db)
    item = MigrationItem(session_id=session.id, source_user_id=1, status="successful", snapshot={})
    db.add(item)
    await db.commit()
    await db.refresh(item)

    with pytest.raises(HTTPException) as exc_info:
        await retry_item(session.id, item.id, db=db)
    assert exc_info.value.status_code == 409


async def test_retry_resets_a_failed_item_to_pending(db):
    session = await _make_ready_session(db)
    item = MigrationItem(session_id=session.id, source_user_id=1, status="failed", error_code="some_error", snapshot={})
    db.add(item)
    await db.commit()
    await db.refresh(item)

    result = await retry_item(session.id, item.id, db=db)
    assert result.status == "pending"
    assert result.error_code is None
