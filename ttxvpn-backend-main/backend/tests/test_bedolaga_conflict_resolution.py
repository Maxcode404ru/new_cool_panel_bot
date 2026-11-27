from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.v1.admin_migrations import (
    ConflictResolutionIn,
    ItemConflictResolutionUpdate,
    resolve_item_conflict,
    resume_session,
    start_session,
    update_config,
    validate_session,
)
from app.models import MigrationItem, User
from app.services.bedolaga_migration import runner
from tests.conftest import _BASE_TEST_URL
from tests.test_bedolaga_lifecycle_api import _make_ready_session
from tests.test_bedolaga_runner import (
    _item,
    _make_plan,
    _make_session,
    _patch_remnawave_create,
    _patch_remnawave_find_by_username,
    _subscription_snapshot,
)

_FUTURE_END_DATE = (datetime.now(timezone.utc) + timedelta(days=180)).isoformat()


def _no_sub_snapshot(**overrides) -> dict:
    base = {
        "telegram_id": None, "google_id": None, "yandex_id": None, "discord_id": None,
        "balance_kopeks": 0, "referred_by_id": None, "email_verified_provider": None,
        "source_subscription": None,
    }
    base.update(overrides)
    return base


async def _missing_end_date_item(db, session_id, source_user_id=1) -> MigrationItem:
    item = _item(session_id, source_user_id, _no_sub_snapshot(telegram_id=900500000 + source_user_id), status="conflict")
    item.error_code = "canonical_subscription_missing_end_date"
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return item


async def _multiple_matched_item(db, session_id, candidate_ids: list[int], source_user_id=2) -> MigrationItem:
    item = _item(
        session_id, source_user_id,
        _no_sub_snapshot(telegram_id=900500000 + source_user_id, conflicting_target_user_ids=candidate_ids),
        status="conflict",
    )
    item.error_code = "multiple_target_users_matched"
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return item


# ─── 1/2/3/4: endpoint existence + input validation ──────────────────────────

async def test_resolve_endpoint_exists_and_applies_skip(db):
    session = await _make_ready_session(db)
    item = await _missing_end_date_item(db, session.id)

    out = await resolve_item_conflict(
        session.id, item.id,
        ItemConflictResolutionUpdate(conflict_resolution=ConflictResolutionIn(
            code="canonical_subscription_missing_end_date", action="skip",
        )),
        db=db,
    )
    assert out.status == "skipped"
    assert out.allowed_conflict_actions == []


async def test_conflict_code_mismatch_is_422(db):
    session = await _make_ready_session(db)
    item = await _missing_end_date_item(db, session.id)

    with pytest.raises(HTTPException) as exc_info:
        await resolve_item_conflict(
            session.id, item.id,
            ItemConflictResolutionUpdate(conflict_resolution=ConflictResolutionIn(
                code="multiple_target_users_matched", action="skip",
            )),
            db=db,
        )
    assert exc_info.value.status_code == 422
    await db.refresh(item)
    assert item.status == "conflict"


async def test_unsupported_action_for_code_is_422(db):
    session = await _make_ready_session(db)
    item = await _missing_end_date_item(db, session.id)

    with pytest.raises(HTTPException) as exc_info:
        await resolve_item_conflict(
            session.id, item.id,
            ItemConflictResolutionUpdate(conflict_resolution=ConflictResolutionIn(
                code="canonical_subscription_missing_end_date", action="select_target", user_id=1,
            )),
            db=db,
        )
    assert exc_info.value.status_code == 422
    await db.refresh(item)
    assert item.status == "conflict"


async def test_default_code_only_allows_skip(db):
    session = await _make_ready_session(db)
    item = _item(session.id, 3, _no_sub_snapshot(), status="conflict")
    item.error_code = "balance_overflow"
    db.add(item)
    await db.commit()
    await db.refresh(item)

    with pytest.raises(HTTPException) as exc_info:
        await resolve_item_conflict(
            session.id, item.id,
            ItemConflictResolutionUpdate(conflict_resolution=ConflictResolutionIn(code="balance_overflow", action="force")),
            db=db,
        )
    assert exc_info.value.status_code == 422

    out = await resolve_item_conflict(
        session.id, item.id,
        ItemConflictResolutionUpdate(conflict_resolution=ConflictResolutionIn(code="balance_overflow", action="skip")),
        db=db,
    )
    assert out.status == "skipped"


async def test_unknown_item_is_404(db):
    session = await _make_ready_session(db)
    with pytest.raises(HTTPException) as exc_info:
        await resolve_item_conflict(
            session.id, 999999,
            ItemConflictResolutionUpdate(conflict_resolution=ConflictResolutionIn(code="x", action="skip")),
            db=db,
        )
    assert exc_info.value.status_code == 404


async def test_item_from_a_different_session_is_404(db):
    session_a = await _make_ready_session(db)
    session_b = await _make_ready_session(db)
    item = await _missing_end_date_item(db, session_a.id)

    with pytest.raises(HTTPException) as exc_info:
        await resolve_item_conflict(
            session_b.id, item.id,
            ItemConflictResolutionUpdate(conflict_resolution=ConflictResolutionIn(
                code="canonical_subscription_missing_end_date", action="skip",
            )),
            db=db,
        )
    assert exc_info.value.status_code == 404


async def test_resolution_rejected_on_non_conflict_item(db):
    session = await _make_ready_session(db)
    item = _item(session.id, 4, _no_sub_snapshot(), status="successful")
    db.add(item)
    await db.commit()
    await db.refresh(item)

    with pytest.raises(HTTPException) as exc_info:
        await resolve_item_conflict(
            session.id, item.id,
            ItemConflictResolutionUpdate(conflict_resolution=ConflictResolutionIn(code="anything", action="skip")),
            db=db,
        )
    assert exc_info.value.status_code == 409


# ─── 5/6: skip ───────────────────────────────────────────────────────────────

async def test_canonical_missing_end_date_skip(db):
    session = await _make_ready_session(db)
    item = await _missing_end_date_item(db, session.id)
    out = await resolve_item_conflict(
        session.id, item.id,
        ItemConflictResolutionUpdate(conflict_resolution=ConflictResolutionIn(
            code="canonical_subscription_missing_end_date", action="skip",
        )),
        db=db,
    )
    assert out.status == "skipped"
    assert out.error_code is None


# ─── 8/9/10: select_target ───────────────────────────────────────────────────

async def test_multiple_target_matched_select_target(db, make_user):
    user_a = await make_user(telegram_id=900700001)
    user_b = await make_user(telegram_id=900700002)
    session = await _make_ready_session(db)
    item = await _multiple_matched_item(db, session.id, [user_a.id, user_b.id])

    out = await resolve_item_conflict(
        session.id, item.id,
        ItemConflictResolutionUpdate(conflict_resolution=ConflictResolutionIn(
            code="multiple_target_users_matched", action="select_target", user_id=user_b.id,
        )),
        db=db,
    )
    assert out.status == "pending"
    assert out.conflict_resolution == {"code": "multiple_target_users_matched", "action": "select_target", "user_id": user_b.id}


async def test_select_target_rejects_non_candidate_user(db, make_user):
    user_a = await make_user(telegram_id=900700003)
    stranger = await make_user(telegram_id=900700004)
    session = await _make_ready_session(db)
    item = await _multiple_matched_item(db, session.id, [user_a.id])

    with pytest.raises(HTTPException) as exc_info:
        await resolve_item_conflict(
            session.id, item.id,
            ItemConflictResolutionUpdate(conflict_resolution=ConflictResolutionIn(
                code="multiple_target_users_matched", action="select_target", user_id=stranger.id,
            )),
            db=db,
        )
    assert exc_info.value.status_code == 422
    await db.refresh(item)
    assert item.status == "conflict"


async def test_select_target_rejects_nonexistent_user(db, make_user):
    user_a = await make_user(telegram_id=900700005)
    session = await _make_ready_session(db)
    item = await _multiple_matched_item(db, session.id, [user_a.id, 999999])

    with pytest.raises(HTTPException) as exc_info:
        await resolve_item_conflict(
            session.id, item.id,
            ItemConflictResolutionUpdate(conflict_resolution=ConflictResolutionIn(
                code="multiple_target_users_matched", action="select_target", user_id=999999,
            )),
            db=db,
        )
    assert exc_info.value.status_code == 422


# ─── 11/12/20: validate / start integration ──────────────────────────────────

async def test_unresolved_conflict_blocks_validate_and_start(db):
    session = await _make_ready_session(db)
    await _missing_end_date_item(db, session.id)

    validation = await validate_session(session.id, db=db)
    assert validation.ready is False
    assert any(r.startswith("unresolved_conflict:") for r in validation.blocking_reasons)

    with pytest.raises(HTTPException) as exc_info:
        await start_session(session.id, db=db)
    assert exc_info.value.status_code == 409


async def test_resolved_conflict_unblocks_validate_and_start(db, monkeypatch):
    _patch_remnawave_create(monkeypatch)
    _patch_remnawave_find_by_username(monkeypatch, None)
    session = await _make_ready_session(db)
    item = await _missing_end_date_item(db, session.id)

    await resolve_item_conflict(
        session.id, item.id,
        ItemConflictResolutionUpdate(conflict_resolution=ConflictResolutionIn(
            code="canonical_subscription_missing_end_date", action="skip",
        )),
        db=db,
    )

    validation = await validate_session(session.id, db=db)
    assert validation.ready is True

    started = await start_session(session.id, db=db)
    assert started.status == "running"


async def test_skipped_conflict_item_does_not_require_its_own_tariff_mapping(db):
    session = await _make_ready_session(db, config={})
    item = _item(session.id, 1, {
        "telegram_id": 900930001, "google_id": None, "yandex_id": None, "discord_id": None,
        "balance_kopeks": 0, "referred_by_id": None, "email_verified_provider": None,
        "source_subscription": {**_subscription_snapshot(tariff_id=77), "end_date": None},
    }, status="conflict")
    item.error_code = "canonical_subscription_missing_end_date"
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await resolve_item_conflict(
        session.id, item.id,
        ItemConflictResolutionUpdate(conflict_resolution=ConflictResolutionIn(
            code="canonical_subscription_missing_end_date", action="skip",
        )),
        db=db,
    )

    validation = await validate_session(session.id, db=db)
    assert validation.ready is True
    assert validation.blocking_reasons == []


async def test_a_failed_resolution_attempt_never_bypasses_validation(db):
    session = await _make_ready_session(db)
    item = await _missing_end_date_item(db, session.id)

    with pytest.raises(HTTPException):
        await resolve_item_conflict(
            session.id, item.id,
            ItemConflictResolutionUpdate(conflict_resolution=ConflictResolutionIn(
                code="wrong_code", action="skip",
            )),
            db=db,
        )

    validation = await validate_session(session.id, db=db)
    assert validation.ready is False
    with pytest.raises(HTTPException) as exc_info:
        await start_session(session.id, db=db)
    assert exc_info.value.status_code == 409


# ─── 13/14/15: runner semantics ──────────────────────────────────────────────

async def test_skipped_item_never_executes(db):
    session = await _make_ready_session(db)
    item = await _missing_end_date_item(db, session.id)
    await resolve_item_conflict(
        session.id, item.id,
        ItemConflictResolutionUpdate(conflict_resolution=ConflictResolutionIn(
            code="canonical_subscription_missing_end_date", action="skip",
        )),
        db=db,
    )
    await db.commit()

    await runner.run_users_pass(db, session)
    await db.refresh(item)
    assert item.status == "skipped"
    assert item.target_user_id is None


async def test_select_target_executes_against_selected_user_replacing_balance(db, make_user):
    existing_a = await make_user(telegram_id=900800001, balance=Decimal("50.00"))
    existing_b = await make_user(telegram_id=900800002, balance=Decimal("999.00"))
    session = await _make_session(db)
    item = _item(session.id, 7, _no_sub_snapshot(
        telegram_id=900800003, balance_kopeks=25000, conflicting_target_user_ids=[existing_a.id, existing_b.id],
    ), status="conflict")
    item.error_code = "multiple_target_users_matched"
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await resolve_item_conflict(
        session.id, item.id,
        ItemConflictResolutionUpdate(conflict_resolution=ConflictResolutionIn(
            code="multiple_target_users_matched", action="select_target", user_id=existing_a.id,
        )),
        db=db,
    )
    await db.refresh(item)
    assert item.status == "pending"

    await runner.execute_item(db, session, item)

    assert item.status == "merged"
    assert item.target_user_id == existing_a.id
    target_a = await db.get(User, existing_a.id)
    target_b = await db.get(User, existing_b.id)
    assert target_a.balance == Decimal("250.00")
    assert target_b.balance == Decimal("999.00")


# ─── 17: reconciliation ──────────────────────────────────────────────────────


# ─── 18: durability ──────────────────────────────────────────────────────────

async def test_resolution_survives_a_simulated_process_restart(db, make_user):
    user_a = await make_user(telegram_id=900910001)
    session = await _make_ready_session(db)
    item = await _multiple_matched_item(db, session.id, [user_a.id])

    await resolve_item_conflict(
        session.id, item.id,
        ItemConflictResolutionUpdate(conflict_resolution=ConflictResolutionIn(
            code="multiple_target_users_matched", action="select_target", user_id=user_a.id,
        )),
        db=db,
    )
    await db.commit()

    engine = create_async_engine(_BASE_TEST_URL)
    session_factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    try:
        async with session_factory() as fresh_db:
            reloaded = await fresh_db.get(MigrationItem, item.id)
            assert reloaded.status == "pending"
            assert reloaded.conflict_resolution == {
                "code": "multiple_target_users_matched", "action": "select_target", "user_id": user_a.id,
            }
    finally:
        await engine.dispose()


# ─── 19: config/start immutability still enforced ────────────────────────────

async def test_config_still_immutable_once_running(db):
    session = await _make_ready_session(db)
    session.status = "running"
    await db.commit()

    from app.api.v1.admin_migrations import ConfigUpdate
    with pytest.raises(HTTPException) as exc_info:
        await update_config(session.id, ConfigUpdate(user_scope="ALL"), db=db)
    assert exc_info.value.status_code == 409


async def test_legacy_config_conflict_resolutions_bridge_still_works(db):
    session = await _make_ready_session(db)
    item = await _missing_end_date_item(db, session.id)
    original_code = item.error_code

    from app.api.v1.admin_migrations import ConfigUpdate
    out = await update_config(
        session.id,
        ConfigUpdate(conflict_resolutions={str(item.id): {"code": original_code, "action": "exclude"}}),
        db=db,
    )
    assert out.config["conflict_resolutions"] == {str(item.id): {"code": original_code, "action": "exclude"}}
    await db.refresh(item)
    assert item.status == "skipped"

    validation = await validate_session(session.id, db=db)
    assert validation.ready is True


# ─── resume-from-completed extension ─────────────────────────────────────────

async def test_resume_from_completed_with_errors_reexecutes_resolved_item(db, make_user, monkeypatch):
    _patch_remnawave_create(monkeypatch)
    _patch_remnawave_find_by_username(monkeypatch, None)
    session = await _make_session(db)
    session.status = "running"
    await db.commit()

    user_a = await make_user(telegram_id=900920001)
    item = await _multiple_matched_item(db, session.id, [user_a.id], source_user_id=9)

    session.stage = "done"
    session.status = "completed_with_errors"
    await db.commit()

    await resolve_item_conflict(
        session.id, item.id,
        ItemConflictResolutionUpdate(conflict_resolution=ConflictResolutionIn(
            code="multiple_target_users_matched", action="select_target", user_id=user_a.id,
        )),
        db=db,
    )
    await db.commit()

    resumed = await resume_session(session.id, db=db)
    assert resumed.status == "running"

    from app.api.v1 import admin_migrations
    task = admin_migrations._running_tasks.get(session.id)
    assert task is not None
    await task

    await db.refresh(item)
    assert item.status == "merged"
    await db.refresh(session)
    assert session.status in ("completed", "completed_with_errors")


async def test_resume_refuses_when_nothing_pending(db):
    session = await _make_ready_session(db)
    session.status = "completed"
    await db.commit()

    with pytest.raises(HTTPException) as exc_info:
        await resume_session(session.id, db=db)
    assert exc_info.value.status_code == 409
