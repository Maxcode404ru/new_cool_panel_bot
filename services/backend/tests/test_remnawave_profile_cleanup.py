"""Durable, fenced cleanup of secondary Remnawave profiles after account merges."""

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.config import settings
from app.models import (
    AccountMergeChallenge,
    LegacyProviderIdentity,
    RemnawaveProfileCleanupJob,
    SubscriptionProvisioning,
    User,
)
from app.services import account_merge, remnawave, remnawave_profile_cleanup, remnawave_profiles
from app.services.remnawave_profile_cleanup import (
    process_remnawave_profile_cleanups,
    resolve_blocked_cleanup_job,
    retry_blocked_cleanup_job,
)


def _factory_for(db):
    return async_sessionmaker(db.bind, expire_on_commit=False)


async def _merge_challenge(db, canonical, secondary, provider="discord"):
    return await account_merge.create_merge_challenge(db, canonical, secondary, provider)


async def _jobs(db):
    await db.commit()
    return list(
        (
            await db.scalars(
                select(RemnawaveProfileCleanupJob)
                .order_by(RemnawaveProfileCleanupJob.id)
                .execution_options(populate_existing=True)
            )
        ).all()
    )


class _FakeResponse:
    def __init__(self, status_code: int, payload=None, *, bad_json: bool = False):
        self.status_code = status_code
        self._payload = payload
        self._bad_json = bad_json
        self.text = "sensitive-body-must-not-leak"
        self.headers: dict[str, str] = {}

    def json(self):
        if self._bad_json:
            raise ValueError("invalid json")
        return self._payload

    def close(self):
        return None


class _FakeClient:
    def __init__(self, *, get_response=None, delete_response=None):
        self.get_response = get_response
        self.delete_response = delete_response
        self.gets = []
        self.deletes = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def get(self, path, **kwargs):
        self.gets.append(path)
        return self.get_response

    async def delete(self, path, **kwargs):
        self.deletes.append(path)
        return self.delete_response


@pytest.mark.parametrize(
    ("status", "payload", "expected"),
    [
        (200, {"response": {"id": 77, "username": "ttx1"}}, {"id": 77, "username": "ttx1"}),
        (404, {"errorCode": "A025"}, None),
    ],
)
async def test_strict_adapter_read_distinguishes_confirmed_absence(
    monkeypatch, status, payload, expected
):
    client = _FakeClient(get_response=_FakeResponse(status, payload))
    monkeypatch.setattr(remnawave, "_client", lambda: client)
    assert await remnawave.get_user_for_cleanup(77) == expected


@pytest.mark.parametrize(
    ("status", "payload", "exc_type"),
    [
        (404, {"errorCode": "E000"}, remnawave.RemnawaveUnexpectedResponse),
        (404, None, remnawave.RemnawaveUnexpectedResponse),
        (401, {"errorCode": "E401"}, remnawave.RemnawaveAuthError),
        (403, {"errorCode": "E403"}, remnawave.RemnawaveAuthError),
        (503, {"errorCode": "E500"}, remnawave.RemnawaveUnavailable),
        (200, {"response": {}}, remnawave.RemnawaveUnexpectedResponse),
        (200, {"response": {"id": "77"}}, remnawave.RemnawaveUnexpectedResponse),
    ],
)
async def test_strict_adapter_read_fails_closed_on_ambiguous_responses(
    monkeypatch, status, payload, exc_type
):
    client = _FakeClient(get_response=_FakeResponse(status, payload))
    monkeypatch.setattr(remnawave, "_client", lambda: client)
    with pytest.raises(exc_type) as exc_info:
        await remnawave.get_user_for_cleanup(77)
    assert "sensitive-body-must-not-leak" not in str(exc_info.value)


@pytest.mark.parametrize(
    ("status", "payload", "expected"),
    [
        (204, None, "deleted"),
        (404, {"errorCode": "A025"}, "already_absent"),
    ],
)
async def test_strict_adapter_delete_confirms_only_documented_success(
    monkeypatch, status, payload, expected
):
    client = _FakeClient(delete_response=_FakeResponse(status, payload))
    monkeypatch.setattr(remnawave, "_client", lambda: client)
    assert await remnawave.delete_user_for_cleanup(77) == expected


@pytest.mark.parametrize(
    ("status", "payload", "exc_type"),
    [
        (200, None, remnawave.RemnawaveUnexpectedResponse),
        (404, {"errorCode": "E000"}, remnawave.RemnawaveUnexpectedResponse),
        (404, None, remnawave.RemnawaveUnexpectedResponse),
        (401, {"errorCode": "E401"}, remnawave.RemnawaveAuthError),
        (403, {"errorCode": "E403"}, remnawave.RemnawaveAuthError),
        (500, {"errorCode": "E500"}, remnawave.RemnawaveUnavailable),
        (400, {"errorCode": "A025"}, remnawave.RemnawaveError),
    ],
)
async def test_strict_adapter_delete_never_treats_ambiguous_response_as_absent(
    monkeypatch, status, payload, exc_type
):
    client = _FakeClient(delete_response=_FakeResponse(status, payload))
    monkeypatch.setattr(remnawave, "_client", lambda: client)
    with pytest.raises(exc_type) as exc_info:
        await remnawave.delete_user_for_cleanup(77)
    assert "sensitive-body-must-not-leak" not in str(exc_info.value)


async def test_merge_stages_exactly_one_durable_job_without_panel_call(
    db, make_user, monkeypatch
):
    calls = []

    async def no_panel(*args, **kwargs):
        calls.append(args)
        raise AssertionError("merge must not call Remnawave")

    monkeypatch.setattr(remnawave, "delete_user", no_panel)
    monkeypatch.setattr(remnawave, "get_user_for_cleanup", no_panel)
    monkeypatch.setattr(remnawave, "delete_user_for_cleanup", no_panel)
    canonical = await make_user(telegram_id=992001, remnawave_numeric_id=61)
    secondary = await make_user(
        remnawave_numeric_id=62,
        remnawave_username="ttx-secondary",
        remnawave_short_uuid="secondary-path",
        remnawave_profile_snapshot={"username": "ttx-secondary"},
    )
    token = await _merge_challenge(db, canonical, secondary)
    await account_merge.execute_merge(db, token, caller_user_id=canonical.id)

    await db.refresh(canonical)
    await db.refresh(secondary)
    assert secondary.merged_into_user_id == canonical.id
    assert secondary.remnawave_numeric_id is None
    assert secondary.remnawave_username is None
    assert secondary.remnawave_short_uuid is None
    assert secondary.subscription_url is None
    assert secondary.remnawave_profile_snapshot is None
    jobs = await _jobs(db)
    assert len(jobs) == 1
    assert jobs[0].remnawave_profile_id == 62
    assert jobs[0].source_user_id == secondary.id
    assert jobs[0].canonical_user_id == canonical.id
    assert jobs[0].profile_username == "ttx-secondary"
    assert jobs[0].status == "pending"
    assert calls == []


async def test_merge_without_secondary_profile_creates_no_cleanup_job(db, make_user):
    canonical = await make_user(telegram_id=992002)
    secondary = await make_user()
    token = await _merge_challenge(db, canonical, secondary)
    await account_merge.execute_merge(db, token, caller_user_id=canonical.id)
    assert await _jobs(db) == []


async def test_merge_cleanup_intent_conflict_rolls_back_merge(db, make_user):
    canonical = await make_user(telegram_id=992004, balance=0)
    secondary = await make_user(remnawave_numeric_id=63, balance=0)
    db.add(
        RemnawaveProfileCleanupJob(
            remnawave_profile_id=63,
            source_user_id=secondary.id,
            canonical_user_id=canonical.id,
            status="blocked",
            error_code="ownership_conflict",
        )
    )
    await db.commit()
    token = await _merge_challenge(db, canonical, secondary)
    with pytest.raises(account_merge.MergeError, match="remnawave_cleanup_conflict"):
        await account_merge.execute_merge(db, token, caller_user_id=canonical.id)
    await db.rollback()
    await db.refresh(canonical)
    await db.refresh(secondary)
    assert secondary.merged_into_user_id is None
    assert secondary.remnawave_numeric_id == 63
    assert len(await _jobs(db)) == 1


async def test_merge_commit_failure_leaves_no_job_and_no_panel_call(
    db, make_user, monkeypatch
):
    calls = []

    async def no_panel(*args, **kwargs):
        calls.append(args)
        raise AssertionError("merge commit failure must not call Remnawave")

    monkeypatch.setattr(remnawave, "delete_user", no_panel)
    monkeypatch.setattr(remnawave, "delete_user_for_cleanup", no_panel)
    canonical = await make_user(telegram_id=992006)
    secondary = await make_user(remnawave_numeric_id=64)
    token = await _merge_challenge(db, canonical, secondary)
    original_commit = db.commit

    async def failing_commit():
        raise account_merge.IntegrityError("insert", {}, Exception("boom"))

    db.commit = failing_commit
    try:
        with pytest.raises(account_merge.MergeError, match="merge_failed"):
            await account_merge.execute_merge(db, token, caller_user_id=canonical.id)
    finally:
        db.commit = original_commit
    await db.rollback()
    await db.refresh(canonical)
    await db.refresh(secondary)
    assert secondary.merged_into_user_id is None
    assert secondary.remnawave_numeric_id == 64
    assert await _jobs(db) == []
    assert calls == []


async def _merged_job(db, make_user, *, profile_id=70, username="ttx70"):
    canonical = await make_user(telegram_id=992010, remnawave_numeric_id=69)
    secondary = await make_user(
        remnawave_numeric_id=profile_id,
        remnawave_username=username,
    )
    token = await _merge_challenge(db, canonical, secondary)
    await account_merge.execute_merge(db, token, caller_user_id=canonical.id)
    jobs = await _jobs(db)
    return canonical, secondary, jobs[0]


async def test_worker_deletes_exact_profile_outside_transaction_and_is_idempotent(
    db, make_user, monkeypatch, caplog
):
    canonical, secondary, job = await _merged_job(db, make_user, profile_id=71)
    await db.commit()
    factory = _factory_for(db)
    gets = []
    deletes = []
    observed_idle_in_transaction = []

    async def fake_get(profile_id):
        assert profile_id == 71
        gets.append(profile_id)
        async with factory() as observer:
            status = await observer.scalar(
                select(RemnawaveProfileCleanupJob.status).where(
                    RemnawaveProfileCleanupJob.id == job.id
                )
            )
            idle = await observer.scalar(
                text(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE datname = current_database() AND pid <> pg_backend_pid() "
                    "AND state LIKE 'idle in transaction%'"
                )
            )
            await observer.rollback()
        assert status == "dispatching"
        observed_idle_in_transaction.append(idle)
        return {"id": 71, "username": "ttx70"}

    async def fake_delete(profile_id):
        deletes.append(profile_id)
        return "deleted"

    monkeypatch.setattr(remnawave, "get_user_for_cleanup", fake_get)
    monkeypatch.setattr(remnawave, "delete_user_for_cleanup", fake_delete)
    counts = await process_remnawave_profile_cleanups(factory)
    assert counts["deleted"] == 1
    assert gets == [71] and deletes == [71]
    assert observed_idle_in_transaction == [0]
    await db.commit()
    refreshed = await db.get(RemnawaveProfileCleanupJob, job.id, populate_existing=True)
    assert refreshed.status == "completed"
    assert refreshed.resolution == "deleted"
    assert refreshed.claim_token is None
    assert refreshed.completed_at is not None
    assert "ttx70" not in caplog.text

    second = await process_remnawave_profile_cleanups(factory)
    assert second.get("deleted", 0) == 0
    assert gets == [71] and deletes == [71]


async def test_worker_recovery_after_crash_after_claim_before_delete(
    db, make_user, monkeypatch
):
    _, _, job = await _merged_job(db, make_user, profile_id=72)
    factory = _factory_for(db)
    job.status = "dispatching"
    job.attempt_count = 1
    job.claim_token = "stale-crash-token"
    await db.commit()
    deleted = []

    async def fake_get(profile_id):
        return {"id": profile_id, "username": "ttx70"}

    async def fake_delete(profile_id):
        deleted.append(profile_id)
        return "deleted"

    monkeypatch.setattr(remnawave, "get_user_for_cleanup", fake_get)
    monkeypatch.setattr(remnawave, "delete_user_for_cleanup", fake_delete)
    counts = await process_remnawave_profile_cleanups(factory)
    assert counts["deleted"] == 1
    assert deleted == [72]
    await db.commit()
    refreshed = await db.get(RemnawaveProfileCleanupJob, job.id, populate_existing=True)
    assert refreshed.status == "completed"
    assert refreshed.attempt_count == 2


async def test_worker_recovery_after_crash_after_delete_before_status(
    db, make_user, monkeypatch
):
    _, _, job = await _merged_job(db, make_user, profile_id=73)
    factory = _factory_for(db)
    job.status = "dispatching"
    job.attempt_count = 1
    job.claim_token = "crashed-after-delete"
    await db.commit()
    deleted = []

    async def fake_get(profile_id):
        return None

    async def fake_delete(profile_id):
        deleted.append(profile_id)
        return "deleted"

    monkeypatch.setattr(remnawave, "get_user_for_cleanup", fake_get)
    monkeypatch.setattr(remnawave, "delete_user_for_cleanup", fake_delete)
    counts = await process_remnawave_profile_cleanups(factory)
    assert counts["already_absent"] == 1
    assert deleted == []
    await db.commit()
    refreshed = await db.get(RemnawaveProfileCleanupJob, job.id, populate_existing=True)
    assert refreshed.status == "completed"
    assert refreshed.resolution == "already_absent"


async def test_worker_retries_transient_error_with_backoff_then_succeeds(
    db, make_user, monkeypatch
):
    _, _, job = await _merged_job(db, make_user, profile_id=74)
    factory = _factory_for(db)
    calls = {"get": 0}
    base_now = datetime.now(timezone.utc) + timedelta(seconds=1)

    async def fake_get(profile_id):
        calls["get"] += 1
        if calls["get"] == 1:
            raise remnawave.RemnawaveUnavailable("timeout", kind="timeout")
        return {"id": profile_id, "username": "ttx70"}

    async def fake_delete(profile_id):
        return "deleted"

    monkeypatch.setattr(settings, "remnawave_profile_cleanup_retry_base_seconds", 30)
    monkeypatch.setattr(settings, "remnawave_profile_cleanup_retry_max_seconds", 120)
    monkeypatch.setattr(remnawave, "get_user_for_cleanup", fake_get)
    monkeypatch.setattr(remnawave, "delete_user_for_cleanup", fake_delete)
    first = await process_remnawave_profile_cleanups(factory, now=base_now)
    assert first["retried"] == 1
    await db.commit()
    refreshed = await db.get(RemnawaveProfileCleanupJob, job.id, populate_existing=True)
    assert refreshed.status == "pending"
    assert refreshed.attempt_count == 1
    assert refreshed.error_code == "remnawave_unavailable"
    assert refreshed.next_attempt_at >= base_now + timedelta(seconds=30)
    # Not due yet: no request is made before backoff expires.
    early = await process_remnawave_profile_cleanups(factory, now=base_now + timedelta(seconds=1))
    assert early["retried"] == 0 and calls["get"] == 1
    later = await process_remnawave_profile_cleanups(factory, now=base_now + timedelta(seconds=31))
    assert later["deleted"] == 1
    assert calls["get"] == 2


async def test_worker_blocks_after_bounded_attempts(db, make_user, monkeypatch):
    _, _, job = await _merged_job(db, make_user, profile_id=75)
    factory = _factory_for(db)
    monkeypatch.setattr(settings, "remnawave_profile_cleanup_max_attempts", 2)
    base_now = datetime.now(timezone.utc) + timedelta(seconds=1)

    async def unavailable(profile_id):
        raise remnawave.RemnawaveUnavailable("down", kind="connect")

    monkeypatch.setattr(remnawave, "get_user_for_cleanup", unavailable)
    await process_remnawave_profile_cleanups(factory, now=base_now)
    await process_remnawave_profile_cleanups(factory, now=base_now + timedelta(hours=2))
    await db.commit()
    refreshed = await db.get(RemnawaveProfileCleanupJob, job.id, populate_existing=True)
    assert refreshed.status == "blocked"
    assert refreshed.error_code == "retry_exhausted"
    assert refreshed.attempt_count == 2
    third = await process_remnawave_profile_cleanups(factory, now=base_now + timedelta(hours=4))
    assert third.get("blocked", 0) == 0


async def test_crash_after_final_attempt_delete_recovers_confirmed_absence(
    db, make_user, monkeypatch,
):
    _, _, job = await _merged_job(db, make_user, profile_id=87)
    factory = _factory_for(db)
    monkeypatch.setattr(settings, "remnawave_profile_cleanup_max_attempts", 1)
    job.status = "dispatching"
    job.attempt_count = 1
    job.claim_token = "final-attempt-crash"
    await db.commit()
    deletes = []

    async def fake_get(profile_id):
        return None

    async def fake_delete(profile_id):
        deletes.append(profile_id)
        return "deleted"

    monkeypatch.setattr(remnawave, "get_user_for_cleanup", fake_get)
    monkeypatch.setattr(remnawave, "delete_user_for_cleanup", fake_delete)
    counts = await process_remnawave_profile_cleanups(factory)
    assert counts["already_absent"] == 1
    assert deletes == []
    await db.commit()
    refreshed = await db.get(RemnawaveProfileCleanupJob, job.id, populate_existing=True)
    assert refreshed.status == "completed"
    assert refreshed.resolution == "already_absent"
    assert refreshed.attempt_count == 1


async def test_crash_after_final_attempt_delete_blocks_when_profile_still_exists(
    db, make_user, monkeypatch,
):
    _, _, job = await _merged_job(db, make_user, profile_id=88)
    factory = _factory_for(db)
    monkeypatch.setattr(settings, "remnawave_profile_cleanup_max_attempts", 1)
    job.status = "dispatching"
    job.attempt_count = 1
    job.claim_token = "final-attempt-crash"
    await db.commit()
    deletes = []

    async def fake_get(profile_id):
        return {"id": profile_id, "username": "ttx70"}

    async def fake_delete(profile_id):
        deletes.append(profile_id)
        return "deleted"

    monkeypatch.setattr(remnawave, "get_user_for_cleanup", fake_get)
    monkeypatch.setattr(remnawave, "delete_user_for_cleanup", fake_delete)
    counts = await process_remnawave_profile_cleanups(factory)
    assert counts["blocked"] == 1
    assert deletes == []
    await db.commit()
    refreshed = await db.get(RemnawaveProfileCleanupJob, job.id, populate_existing=True)
    assert refreshed.status == "blocked"
    assert refreshed.error_code == "retry_exhausted"
    assert refreshed.attempt_count == 1


async def test_worker_ambiguous_delete_retries_until_confirmed_absent(
    db, make_user, monkeypatch
):
    _, _, job = await _merged_job(db, make_user, profile_id=76)
    factory = _factory_for(db)
    base_now = datetime.now(timezone.utc) + timedelta(seconds=1)
    state = {"get": 0}

    async def fake_get(profile_id):
        state["get"] += 1
        return {"id": profile_id, "username": "ttx70"}

    async def ambiguous_delete(profile_id):
        raise remnawave.RemnawaveUnavailable("timeout", kind="timeout")

    monkeypatch.setattr(remnawave, "get_user_for_cleanup", fake_get)
    monkeypatch.setattr(remnawave, "delete_user_for_cleanup", ambiguous_delete)
    first = await process_remnawave_profile_cleanups(factory, now=base_now)
    assert first["retried"] == 1
    await db.commit()
    refreshed = await db.get(RemnawaveProfileCleanupJob, job.id, populate_existing=True)
    assert refreshed.status == "pending"
    assert refreshed.error_code == "remnawave_unavailable"

    async def confirmed_absent(profile_id):
        return None

    monkeypatch.setattr(remnawave, "get_user_for_cleanup", confirmed_absent)
    second = await process_remnawave_profile_cleanups(factory, now=base_now + timedelta(hours=2))
    assert second["already_absent"] == 1
    await db.commit()
    refreshed = await db.get(RemnawaveProfileCleanupJob, job.id, populate_existing=True)
    assert refreshed.status == "completed"
    assert refreshed.resolution == "already_absent"


@pytest.mark.parametrize(
    ("side_effect", "expected_error"),
    [
        (remnawave.RemnawaveUnexpectedResponse("generic 404"), "remnawave_ambiguous_response"),
        (remnawave.RemnawaveAuthError("401"), "remnawave_auth_failed"),
        (remnawave.RemnawaveError("rejected"), "remnawave_request_failed"),
    ],
)
async def test_worker_blocks_ambiguous_auth_and_permanent_read_errors(
    db, make_user, monkeypatch, side_effect, expected_error
):
    _, _, job = await _merged_job(db, make_user, profile_id=77)
    factory = _factory_for(db)
    deletes = []

    async def fake_get(profile_id):
        raise side_effect

    async def fake_delete(profile_id):
        deletes.append(profile_id)
        return "deleted"

    monkeypatch.setattr(remnawave, "get_user_for_cleanup", fake_get)
    monkeypatch.setattr(remnawave, "delete_user_for_cleanup", fake_delete)
    counts = await process_remnawave_profile_cleanups(factory)
    assert counts["blocked"] == 1
    assert deletes == []
    await db.commit()
    refreshed = await db.get(RemnawaveProfileCleanupJob, job.id, populate_existing=True)
    assert refreshed.status == "blocked"
    assert refreshed.error_code == expected_error


async def test_worker_blocks_on_identity_mismatch_without_delete(db, make_user, monkeypatch):
    _, _, job = await _merged_job(db, make_user, profile_id=78)
    factory = _factory_for(db)
    deletes = []

    async def fake_get(profile_id):
        return {"id": profile_id, "username": "someone-else"}

    async def fake_delete(profile_id):
        deletes.append(profile_id)
        return "deleted"

    monkeypatch.setattr(remnawave, "get_user_for_cleanup", fake_get)
    monkeypatch.setattr(remnawave, "delete_user_for_cleanup", fake_delete)
    await process_remnawave_profile_cleanups(factory)
    await db.commit()
    refreshed = await db.get(RemnawaveProfileCleanupJob, job.id, populate_existing=True)
    assert refreshed.status == "blocked"
    assert refreshed.error_code == "profile_identity_mismatch"
    assert deletes == []


@pytest.mark.parametrize("owner_kind", ["canonical", "other"])
async def test_worker_blocks_when_profile_is_owned_by_an_active_account(
    db, make_user, monkeypatch, owner_kind
):
    canonical, _, job = await _merged_job(db, make_user, profile_id=79)
    factory = _factory_for(db)
    if owner_kind == "other":
        other = await make_user(telegram_id=992099, remnawave_numeric_id=79)
        owner_id = other.id
    else:
        canonical.remnawave_numeric_id = 79
        await db.commit()
        owner_id = canonical.id
    calls = []

    async def fake_get(profile_id):
        calls.append(("get", profile_id))
        return None

    async def fake_delete(profile_id):
        calls.append(("delete", profile_id))
        return "deleted"

    monkeypatch.setattr(remnawave, "get_user_for_cleanup", fake_get)
    monkeypatch.setattr(remnawave, "delete_user_for_cleanup", fake_delete)
    counts = await process_remnawave_profile_cleanups(factory)
    assert counts["blocked"] == 1
    assert calls == []
    await db.commit()
    refreshed = await db.get(RemnawaveProfileCleanupJob, job.id, populate_existing=True)
    assert refreshed.status == "blocked"
    assert refreshed.error_code == "ownership_conflict"
    assert owner_id == (canonical.id if owner_kind == "canonical" else owner_id)


async def test_owner_changed_between_read_and_delete_blocks_delete(
    db, make_user, monkeypatch
):
    _, _, job = await _merged_job(db, make_user, profile_id=80)
    factory = _factory_for(db)
    deletes = []
    other = await make_user(telegram_id=992080)

    async def fake_get(profile_id):
        async with factory() as session:
            await remnawave_profile_cleanup.lock_accounting(session)
            row = await session.get(User, other.id, populate_existing=True)
            row.remnawave_numeric_id = profile_id
            await session.commit()
        return {"id": profile_id, "username": "ttx70"}

    async def fake_delete(profile_id):
        deletes.append(profile_id)
        return "deleted"

    monkeypatch.setattr(remnawave, "get_user_for_cleanup", fake_get)
    monkeypatch.setattr(remnawave, "delete_user_for_cleanup", fake_delete)
    await process_remnawave_profile_cleanups(factory)
    assert deletes == []
    await db.commit()
    refreshed = await db.get(RemnawaveProfileCleanupJob, job.id, populate_existing=True)
    assert refreshed.status == "blocked"
    assert refreshed.error_code == "ownership_conflict"


async def test_binding_paths_are_fenced_while_cleanup_is_dispatching(
    db, make_user, monkeypatch
):
    canonical, _, job = await _merged_job(db, make_user, profile_id=81)
    factory = _factory_for(db)
    deletes = []
    restore_created = []
    active = await make_user(telegram_id=992081)

    async def fake_get(profile_id):
        return {"id": profile_id, "username": "ttx70"}

    async def fake_delete(profile_id):
        deletes.append(profile_id)
        canonical_username = f"ttx{canonical.id}"
        active_username = f"ttx{active.id}"
        canonical_raw = {
            "id": 69,
            "username": canonical_username,
            "telegramId": canonical.telegram_id,
            "status": "DISABLED",
            "shortUuid": "canon-path",
            "expireAt": remnawave_profiles.NO_PLAN_PROFILE_EXPIRE_AT.isoformat(),
            "activeInternalSquads": [],
        }
        active_raw = {
            "id": profile_id,
            "username": active_username,
            "telegramId": active.telegram_id,
            "status": "DISABLED",
            "shortUuid": "cleanup-path",
            "expireAt": remnawave_profiles.NO_PLAN_PROFILE_EXPIRE_AT.isoformat(),
            "activeInternalSquads": [],
        }
        index = {
            "id": {69: canonical_raw, profile_id: active_raw},
            "username": {canonical_username: canonical_raw, active_username: active_raw},
            "short_uuid": {},
        }
        async with factory() as session:
            created = await remnawave_profiles.restore_missing_profiles(
                session, panel_index=index
            )
            restore_created.append(created)
        return "deleted"

    monkeypatch.setattr(remnawave, "get_user_for_cleanup", fake_get)
    monkeypatch.setattr(remnawave, "delete_user_for_cleanup", fake_delete)
    counts = await process_remnawave_profile_cleanups(factory)
    assert counts["deleted"] == 1
    assert restore_created == [0]
    assert deletes == [81]
    await db.commit()
    await db.refresh(active)
    assert active.remnawave_numeric_id is None


def test_apply_profile_identity_rejects_malformed_ids():
    user = User(referral_code="MALFORMED1")
    for raw in (
        {"id": "81", "username": "ttx81", "shortUuid": "short-81"},
        {"id": 0, "username": "ttx81", "shortUuid": "short-81"},
        {"id": -1, "username": "ttx81", "shortUuid": "short-81"},
        {"id": True, "username": "ttx81", "shortUuid": "short-81"},
        {"id": {}, "username": "ttx81", "shortUuid": "short-81"},
        {"id": 1.5, "username": "ttx81", "shortUuid": "short-81"},
        {"username": "ttx81", "shortUuid": "short-81"},
    ):
        assert remnawave_profiles.apply_profile_identity(user, raw) is False
        assert user.remnawave_numeric_id is None
        assert user.remnawave_username is None
    assert remnawave_profiles.apply_profile_identity(
        user, {"id": 81, "username": "ttx81", "shortUuid": "short-81"}
    ) is True
    assert user.remnawave_numeric_id == 81


async def test_profile_identity_fence_rejects_missing_or_malformed_id(db, make_user):
    user = await make_user(telegram_id=992082, remnawave_numeric_id=81)
    for raw in ({"username": "ttx81"}, {"id": "81"}, {"id": 0}, {"id": True}, "bad"):
        assert not await remnawave_profile_cleanup.profile_identity_application_allowed(
            db, user=user, raw=raw
        )
    assert await remnawave_profile_cleanup.profile_identity_application_allowed(
        db, user=user, raw={"id": 81}
    )
    other = await make_user(telegram_id=992083)
    db.add(
        RemnawaveProfileCleanupJob(
            remnawave_profile_id=82,
            source_user_id=None,
            canonical_user_id=None,
            status="pending",
        )
    )
    await db.commit()
    assert not await remnawave_profile_cleanup.profile_identity_application_allowed(
        db, user=other, raw={"id": 82}
    )


async def test_restore_cannot_adopt_a_profile_queued_for_cleanup(
    db, make_user, monkeypatch
):
    canonical, _, job = await _merged_job(db, make_user, profile_id=82)
    canonical_id = canonical.id
    remote_username = f"ttx{canonical_id}"
    index = {
        "id": {82: {
            "id": 82,
            "username": remote_username,
            "telegramId": canonical.telegram_id,
            "status": "DISABLED",
            "shortUuid": "cleanup-path",
            "expireAt": remnawave_profiles.NO_PLAN_PROFILE_EXPIRE_AT.isoformat(),
            "activeInternalSquads": [],
        }},
        "username": {remote_username: {
            "id": 82,
            "username": remote_username,
            "telegramId": canonical.telegram_id,
            "status": "DISABLED",
            "shortUuid": "cleanup-path",
            "expireAt": remnawave_profiles.NO_PLAN_PROFILE_EXPIRE_AT.isoformat(),
            "activeInternalSquads": [],
        }},
        "short_uuid": {},
    }
    created = await remnawave_profiles.restore_missing_profiles(db, panel_index=index)
    assert created == 0
    await db.commit()
    refreshed = await db.get(User, canonical_id, populate_existing=True)
    assert refreshed.remnawave_numeric_id == 69
    assert job.status == "pending"


async def test_two_workers_are_serialized_by_profile_lock(db, make_user, monkeypatch):
    _, _, job = await _merged_job(db, make_user, profile_id=83)
    factory = _factory_for(db)
    entered = asyncio.Event()
    release = asyncio.Event()
    gets = []
    deletes = []

    async def fake_get(profile_id):
        gets.append(profile_id)
        entered.set()
        await release.wait()
        return {"id": profile_id, "username": "ttx70"}

    async def fake_delete(profile_id):
        deletes.append(profile_id)
        return "deleted"

    monkeypatch.setattr(remnawave, "get_user_for_cleanup", fake_get)
    monkeypatch.setattr(remnawave, "delete_user_for_cleanup", fake_delete)
    first = asyncio.create_task(process_remnawave_profile_cleanups(factory))
    await asyncio.wait_for(entered.wait(), timeout=5)
    second = await process_remnawave_profile_cleanups(factory)
    assert second.get("busy", 0) == 1
    assert gets == [83]
    assert deletes == []
    release.set()
    completed = await asyncio.wait_for(first, timeout=5)
    assert completed["deleted"] == 1
    assert gets == [83] and deletes == [83]
    await db.commit()
    refreshed = await db.get(RemnawaveProfileCleanupJob, job.id, populate_existing=True)
    assert refreshed.status == "completed"


async def test_stale_claim_cannot_delete_or_overwrite_newer_outcome(
    db, make_user, monkeypatch
):
    _, _, job = await _merged_job(db, make_user, profile_id=84)
    factory = _factory_for(db)
    deletes = []

    async def fake_get(profile_id):
        async with factory() as session:
            await remnawave_profile_cleanup.lock_accounting(session)
            row = await session.scalar(
                select(RemnawaveProfileCleanupJob)
                .where(RemnawaveProfileCleanupJob.id == job.id)
                .with_for_update()
            )
            row.claim_token = "replacement-claim"
            await session.commit()
        return {"id": profile_id, "username": "ttx70"}

    async def fake_delete(profile_id):
        deletes.append(profile_id)
        return "deleted"

    monkeypatch.setattr(remnawave, "get_user_for_cleanup", fake_get)
    monkeypatch.setattr(remnawave, "delete_user_for_cleanup", fake_delete)
    counts = await process_remnawave_profile_cleanups(factory)
    assert counts["stale"] == 1
    assert deletes == []
    await db.commit()
    refreshed = await db.get(RemnawaveProfileCleanupJob, job.id, populate_existing=True)
    assert refreshed.status == "dispatching"
    assert refreshed.claim_token == "replacement-claim"

    # A later legitimate worker cannot claim while fake token changed; simulate
    # recovery by clearing the token as a crashed worker would leave it.
    refreshed.claim_token = "old-crashed-token"
    await db.commit()

    async def next_get(profile_id):
        return None

    monkeypatch.setattr(remnawave, "get_user_for_cleanup", next_get)
    recovered = await process_remnawave_profile_cleanups(factory)
    assert recovered["already_absent"] == 1
    await db.commit()
    final = await db.get(RemnawaveProfileCleanupJob, job.id, populate_existing=True)
    assert final.status == "completed"
    assert final.resolution == "already_absent"


async def test_worker_logs_no_secret_exception_text(db, make_user, monkeypatch, caplog):
    _, _, job = await _merged_job(db, make_user, profile_id=85)
    factory = _factory_for(db)
    secret = "super-secret-token-value"

    async def broken_get(profile_id):
        raise RuntimeError(secret)

    monkeypatch.setattr(remnawave, "get_user_for_cleanup", broken_get)
    with caplog.at_level(logging.DEBUG):
        await process_remnawave_profile_cleanups(factory)
    assert secret not in caplog.text
    await db.commit()
    refreshed = await db.get(RemnawaveProfileCleanupJob, job.id, populate_existing=True)
    assert refreshed.status == "blocked"
    assert refreshed.error_code == "internal_error"


async def test_operator_actions_requeue_and_close_only_blocked_jobs(
    db, make_user, monkeypatch
):
    canonical, _, job = await _merged_job(db, make_user, profile_id=86)
    job.status = "blocked"
    job.error_code = "retry_exhausted"
    job.attempt_count = 4
    await db.commit()
    retried = await retry_blocked_cleanup_job(db, job.id)
    assert retried.status == "pending"
    assert retried.attempt_count == 0
    assert retried.error_code is None

    retried.status = "blocked"
    retried.error_code = "ownership_conflict"
    await db.commit()
    canonical.remnawave_numeric_id = 86
    await db.commit()
    assert await resolve_blocked_cleanup_job(
        db, job.id, resolution="operator_confirmed_absent", require_no_active_owner=True
    ) is None
    await db.refresh(canonical)
    canonical.remnawave_numeric_id = None
    await db.commit()
    await db.refresh(job)
    job.status = "blocked"
    await db.commit()
    resolved = await resolve_blocked_cleanup_job(
        db, job.id, resolution="operator_confirmed_absent", require_no_active_owner=True
    )
    assert resolved.status == "completed"
    assert resolved.resolution == "operator_confirmed_absent"
    assert await retry_blocked_cleanup_job(db, job.id) is None


async def test_create_initial_profile_race_with_merge_queues_cleanup(
    db, make_user, monkeypatch
):
    user = await make_user(telegram_id=992086)
    user_id = user.id

    async def fake_create(**kwargs):
        # Merge the shell while the panel create request is in flight.
        async with _factory_for(db)() as side:
            from app.services.subscription_segments import lock_accounting

            await lock_accounting(side)
            canonical = await side.scalar(select(User).where(User.id == user_id))
            other = User(referral_code="RACECANON86", telegram_id=992087)
            side.add(other)
            await side.flush()
            secondary = await side.scalar(
                select(User).where(User.id == user_id).with_for_update()
            )
            secondary.merged_into_user_id = other.id
            await side.commit()
        return {
            "id": 86,
            "username": kwargs["username"],
            "shortUuid": "race-short",
            "status": "DISABLED",
            "expireAt": kwargs["expire_at"].isoformat(),
            "activeInternalSquads": [],
        }

    monkeypatch.setattr(remnawave, "create_user", fake_create)
    returned = await remnawave_profiles.create_initial_disabled_profile(db, user)
    await db.commit()
    assert returned.remnawave_numeric_id is None
    jobs = await db.scalars(
        select(RemnawaveProfileCleanupJob).where(
            RemnawaveProfileCleanupJob.remnawave_profile_id == 86
        )
    )
    job = jobs.one()
    assert job.status == "pending"
    assert job.reason == "account_merge_race"


async def test_scheduler_registers_profile_cleanup_job(monkeypatch):
    from app.tasks import scheduler as scheduler_module

    captured = []
    monkeypatch.setattr(
        scheduler_module.scheduler,
        "add_job",
        lambda *args, **kwargs: captured.append((args, kwargs)),
    )
    monkeypatch.setattr(scheduler_module.scheduler, "start", lambda: None)
    scheduler_module.setup_scheduler()
    args, options = next(
        item for item in captured if item[1]["id"] == "remnawave_profile_cleanup"
    )
    from app.tasks.remnawave_profile_cleanup import run_remnawave_profile_cleanup

    assert args[1] == "interval"
    assert options["seconds"] == settings.remnawave_profile_cleanup_interval_seconds
    assert args[0].func is scheduler_module.run_singleton
    assert args[0].args == ("scheduler:remnawave_profile_cleanup", run_remnawave_profile_cleanup)


async def test_migration_128_upgrade_from_127_preserves_data_and_replays():
    import os
    import subprocess
    from pathlib import Path

    import asyncpg

    from app.config import settings as cfg

    server = cfg.database_url.rsplit("/", 1)[0]
    url = f"{server}/ttxvpn_cleanup_migration_128"
    admin_url = f"{server}/postgres"
    dsn = url.replace("postgresql+asyncpg://", "postgresql://")
    admin_dsn = admin_url.replace("postgresql+asyncpg://", "postgresql://")
    backend_root = Path(__file__).resolve().parents[1]

    async def drop():
        conn = await asyncpg.connect(admin_dsn)
        try:
            await conn.execute('DROP DATABASE IF EXISTS "ttxvpn_cleanup_migration_128" WITH (FORCE)')
        finally:
            await conn.close()

    def alembic(command: str):
        return subprocess.run(
            ["alembic", *command.split()],
            capture_output=True,
            text=True,
            env={**os.environ, "DATABASE_URL": url},
            cwd=backend_root,
            timeout=600,
        )

    await drop()
    try:
        conn = await asyncpg.connect(admin_dsn)
        try:
            await conn.execute('CREATE DATABASE "ttxvpn_cleanup_migration_128"')
        finally:
            await conn.close()
        before = alembic("upgrade 127")
        assert before.returncode == 0, before.stderr[-2000:]
        conn = await asyncpg.connect(dsn)
        try:
            user_id = await conn.fetchval(
                "INSERT INTO users (referral_code) VALUES ('CLEAN128') RETURNING id"
            )
        finally:
            await conn.close()
        upgraded = alembic("upgrade head")
        assert upgraded.returncode == 0, upgraded.stderr[-2000:]
        conn = await asyncpg.connect(dsn)
        try:
            assert await conn.fetchval("SELECT version_num FROM alembic_version") == "128"
            assert await conn.fetchval(
                "SELECT count(*) FROM users WHERE id = $1", user_id
            ) == 1
            assert await conn.fetchval(
                "SELECT count(*) FROM remnawave_profile_cleanup_jobs"
            ) == 0
        finally:
            await conn.close()
        replay = alembic("upgrade head")
        assert replay.returncode == 0, replay.stderr[-2000:]
        downgraded = alembic("downgrade 127")
        assert downgraded.returncode == 0, downgraded.stderr[-2000:]
        conn = await asyncpg.connect(dsn)
        try:
            assert await conn.fetchval("SELECT version_num FROM alembic_version") == "127"
            assert await conn.fetchval(
                "SELECT to_regclass('public.remnawave_profile_cleanup_jobs')"
            ) is None
            assert await conn.fetchval(
                "SELECT count(*) FROM users WHERE id = $1", user_id
            ) == 1
        finally:
            await conn.close()
        reupgraded = alembic("upgrade head")
        assert reupgraded.returncode == 0, reupgraded.stderr[-2000:]
    finally:
        await drop()


async def test_migration_128_fails_closed_when_conflicting_table_exists():
    import os
    import subprocess
    from pathlib import Path

    import asyncpg

    from app.config import settings as cfg

    server = cfg.database_url.rsplit("/", 1)[0]
    url = f"{server}/ttxvpn_cleanup_migration_128_conflict"
    admin_url = f"{server}/postgres"
    dsn = url.replace("postgresql+asyncpg://", "postgresql://")
    admin_dsn = admin_url.replace("postgresql+asyncpg://", "postgresql://")
    backend_root = Path(__file__).resolve().parents[1]

    conn = await asyncpg.connect(admin_dsn)
    try:
        await conn.execute(
            'DROP DATABASE IF EXISTS "ttxvpn_cleanup_migration_128_conflict" WITH (FORCE)'
        )
        await conn.execute('CREATE DATABASE "ttxvpn_cleanup_migration_128_conflict"')
    finally:
        await conn.close()
    try:
        result = subprocess.run(
            ["alembic", "upgrade", "127"],
            capture_output=True,
            text=True,
            env={**os.environ, "DATABASE_URL": url},
            cwd=backend_root,
            timeout=600,
        )
        assert result.returncode == 0, result.stderr[-2000:]
        conn = await asyncpg.connect(dsn)
        try:
            await conn.execute(
                "CREATE TABLE remnawave_profile_cleanup_jobs (id integer)"
            )
        finally:
            await conn.close()
        conflicted = subprocess.run(
            ["alembic", "upgrade", "head"],
            capture_output=True,
            text=True,
            env={**os.environ, "DATABASE_URL": url},
            cwd=backend_root,
            timeout=600,
        )
        assert conflicted.returncode != 0
        conn = await asyncpg.connect(dsn)
        try:
            assert await conn.fetchval("SELECT version_num FROM alembic_version") == "127"
        finally:
            await conn.close()
    finally:
        conn = await asyncpg.connect(admin_dsn)
        try:
            await conn.execute(
                'DROP DATABASE IF EXISTS "ttxvpn_cleanup_migration_128_conflict" WITH (FORCE)'
            )
        finally:
            await conn.close()


async def test_operator_cli_list_renders_blocked_jobs_without_secrets(db, make_user):
    import os
    import subprocess
    import sys
    from pathlib import Path

    _, _, job = await _merged_job(db, make_user, profile_id=89)
    job.status = "blocked"
    job.error_code = "ownership_conflict"
    await db.commit()
    test_url = settings.database_url.rsplit("/", 1)[0] + "/ttxvpn_test"
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "scripts.remnawave_profile_cleanup",
            "list",
            "--status",
            "blocked",
        ],
        capture_output=True,
        text=True,
        env={**os.environ, "DATABASE_URL": test_url},
        cwd=Path(__file__).resolve().parents[1],
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr
    assert f"id={job.id}" in completed.stdout
    assert "status=blocked" in completed.stdout
    assert "error=ownership_conflict" in completed.stdout
    assert "ttx70" not in completed.stdout
    assert "subscription_url" not in completed.stdout


async def test_sync_endpoint_returns_loaded_user_on_panel_errors_and_invalid_id(
    db, make_user, client, internal_auth, monkeypatch,
):
    async def quiet(*args, **kwargs):
        return False

    monkeypatch.setattr("app.middleware.maintenance.is_maintenance_active", quiet)
    user = await make_user(telegram_id=992100, remnawave_numeric_id=9100)

    async def unavailable(remnawave_id):
        raise remnawave.RemnawaveUnavailable("down", kind="connect")

    monkeypatch.setattr(remnawave, "get_user_by_id", unavailable)
    response = await client.post(
        f"/api/users/{user.telegram_id}/sync", headers=internal_auth
    )
    assert response.status_code == 200, response.text
    assert response.json()["telegram_id"] == user.telegram_id
    await db.commit()

    async def wrong_id(remnawave_id):
        return {"id": 9999, "username": "ttx-wrong", "status": "ACTIVE"}

    monkeypatch.setattr(remnawave, "get_user_by_id", wrong_id)
    response = await client.post(
        f"/api/users/{user.telegram_id}/sync", headers=internal_auth
    )
    assert response.status_code == 200, response.text
    await db.commit()
    await db.refresh(user)
    assert user.remnawave_numeric_id == 9100

    for malformed in (
        {},
        {"username": "ttx-missing", "status": "ACTIVE"},
        {"id": "9100", "username": "ttx-string", "status": "ACTIVE"},
        {"id": 0, "username": "ttx-zero", "status": "ACTIVE"},
        {"id": True, "username": "ttx-bool", "status": "ACTIVE"},
    ):
        async def malformed_panel(remnawave_id, payload=malformed):
            return payload

        monkeypatch.setattr(remnawave, "get_user_by_id", malformed_panel)
        response = await client.post(
            f"/api/users/{user.telegram_id}/sync", headers=internal_auth
        )
        assert response.status_code == 200, response.text
        await db.commit()
        await db.refresh(user)
        assert user.remnawave_numeric_id == 9100
        assert user.remnawave_username is None

    canonical = await make_user(telegram_id=992099)
    user.merged_into_user_id = canonical.id
    await db.commit()
    db.add(
        RemnawaveProfileCleanupJob(
            remnawave_profile_id=9100,
            source_user_id=user.id,
            canonical_user_id=canonical.id,
            status="pending",
        )
    )
    await db.commit()

    async def forbidden(remnawave_id):
        raise AssertionError("merged user sync must not query Remnawave")

    monkeypatch.setattr(remnawave, "get_user_by_id", forbidden)
    response = await client.post(
        f"/api/users/{user.telegram_id}/sync", headers=internal_auth
    )
    assert response.status_code == 200, response.text
    assert response.json()["telegram_id"] == user.telegram_id
    await db.commit()


async def test_bedolaga_migration_rejects_merged_target_and_cleanup_fence(
    db, make_user, monkeypatch,
):
    from datetime import datetime, timezone

    from app.models import MigrationItem, MigrationSession
    from app.services.bedolaga_migration import runner

    canonical = await make_user(telegram_id=992101)
    merged = await make_user(telegram_id=992102)
    merged.merged_into_user_id = canonical.id
    await db.commit()
    session = MigrationSession(
        file_sha256="b" * 64,
        status="running",
        stage="execute_users",
        migration_started_at=datetime.now(timezone.utc),
        config={},
    )
    db.add(session)
    await db.flush()
    merged_item = MigrationItem(
        session_id=session.id,
        source_user_id=1,
        status="pending",
        snapshot={"telegram_id": merged.telegram_id, "balance_kopeks": 0, "source_subscription": None},
        target_user_id=merged.id,
        existing_user_action="sync",
    )
    db.add(merged_item)
    await db.commit()
    await db.refresh(merged_item)

    async def must_not_call(*args, **kwargs):
        raise AssertionError("merged target must not call Remnawave")

    monkeypatch.setattr(runner.remnawave, "find_user_by_username", must_not_call)
    monkeypatch.setattr(runner.remnawave, "create_user", must_not_call)
    monkeypatch.setattr(runner.remnawave, "update_user", must_not_call)
    await runner.execute_item(db, session, merged_item)
    assert merged_item.status == "conflict"
    assert merged_item.error_code == "target_user_merged"

    target = await make_user(
        telegram_id=992103, balance=Decimal("50.00"), subscription_status="active",
        current_plan_name="legacy", autopay_enabled=True,
    )
    target_id = target.id
    db.add(
        RemnawaveProfileCleanupJob(
            remnawave_profile_id=999,
            source_user_id=None,
            canonical_user_id=None,
            status="pending",
        )
    )
    await db.commit()
    fenced_item = MigrationItem(
        session_id=session.id,
        source_user_id=2,
        status="pending",
        snapshot={
            "telegram_id": target.telegram_id,
            "google_id": "fence-google",
            "email": "fence@example.com",
            "email_verified_provider": "google",
            "balance_kopeks": 500000,
            "source_subscription": {
                "short_uuid_key": None,
                "end_date": None,
                "effective_active": False,
                "tariff_id": None,
            },
        },
        target_user_id=target.id,
        existing_user_action="sync",
    )
    db.add(fenced_item)
    await db.commit()
    await db.refresh(fenced_item)

    async def fenced_lookup(username):
        return {"id": 999, "username": username}

    monkeypatch.setattr(runner.remnawave, "find_user_by_username", fenced_lookup)
    await runner.execute_item(db, session, fenced_item)
    assert fenced_item.status == "failed"
    assert fenced_item.error_code == "remnawave_profile_cleanup_conflict"
    await db.commit()
    refreshed = await db.get(User, target_id, populate_existing=True)
    assert refreshed.remnawave_numeric_id is None
    assert refreshed.balance == Decimal("50.00")
    assert refreshed.current_plan_name == "legacy"
    assert refreshed.subscription_status == "active"
    assert refreshed.autopay_enabled is True
    identities = (await db.scalars(select(LegacyProviderIdentity).where(
        LegacyProviderIdentity.user_id == target_id,
    ))).all()
    assert identities == []


async def test_bedolaga_direct_delete_rechecks_merge_before_provisioning(
    db, make_user, monkeypatch,
):
    from datetime import datetime, timezone

    from app.models import MigrationItem, MigrationSession
    from app.services.bedolaga_migration import runner

    canonical = await make_user(telegram_id=992110)
    raw = await make_user(
        telegram_id=992111, remnawave_numeric_id=777, remnawave_username="ttx777",
        balance=Decimal("50.00"), subscription_status="active",
        current_plan_name="legacy", autopay_enabled=True,
    )
    target_id = raw.id
    canonical_id = canonical.id
    session = MigrationSession(
        file_sha256="c" * 64,
        status="running",
        stage="execute_users",
        migration_started_at=datetime.now(timezone.utc),
        config={},
    )
    db.add(session)
    await db.flush()
    item = MigrationItem(
        session_id=session.id,
        source_user_id=7,
        status="pending",
        snapshot={
            "telegram_id": raw.telegram_id,
            "google_id": "delete-race-google",
            "email": "delete-race@example.com",
            "email_verified_provider": "google",
            "balance_kopeks": 500000,
            "source_subscription": {
                "short_uuid_key": "wanted-short",
                "end_date": None,
                "effective_active": False,
                "tariff_id": None,
            },
        },
        target_user_id=target_id,
        existing_user_action="sync",
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)

    async def live_profile(profile_id):
        assert profile_id == 777
        return {"id": 777, "username": "ttx777", "shortUuid": "old-short"}

    async def no_short_owner(short_uuid):
        return None

    deletes = []

    async def delete_and_merge(profile_id):
        deletes.append(profile_id)
        async with _factory_for(db)() as side:
            from app.services.subscription_segments import lock_accounting

            await lock_accounting(side)
            row = await side.scalar(
                select(User).where(User.id == target_id).with_for_update()
            )
            row.merged_into_user_id = canonical.id
            row.remnawave_numeric_id = None
            await side.commit()
        return "deleted"

    async def must_not_provision(*args, **kwargs):
        raise AssertionError("merged target must not be provisioned")

    monkeypatch.setattr(runner.remnawave, "get_user_by_id", live_profile)
    monkeypatch.setattr(runner.remnawave, "find_user_by_short_uuid", no_short_owner)
    monkeypatch.setattr(
        runner.remnawave, "delete_user_for_cleanup", delete_and_merge
    )
    monkeypatch.setattr(runner.remnawave, "create_user", must_not_provision)
    monkeypatch.setattr(runner.remnawave, "update_user", must_not_provision)
    await runner.execute_item(db, session, item)
    assert deletes == [777]
    assert item.status == "failed"
    assert item.error_code == "remnawave_profile_cleanup_conflict"
    await db.commit()
    merged_target = await db.get(User, target_id, populate_existing=True)
    assert merged_target.merged_into_user_id == canonical_id
    assert merged_target.remnawave_numeric_id is None
    assert merged_target.balance == Decimal("50.00")
    assert merged_target.current_plan_name == "legacy"
    assert merged_target.autopay_enabled is True
    identities = (await db.scalars(select(LegacyProviderIdentity).where(
        LegacyProviderIdentity.user_id == target_id,
    ))).all()
    assert identities == []


@pytest.mark.parametrize("failure", ["legacy_duplicate", "balance_overflow"])
async def test_bedolaga_preparation_validation_precedes_profile_delete(
    db, make_user, monkeypatch, failure,
):
    from datetime import datetime, timezone

    from app.models import MigrationItem, MigrationSession
    from app.services.bedolaga_migration import runner

    target = await make_user(
        telegram_id=992117, remnawave_numeric_id=780, remnawave_username="ttx780",
        balance=Decimal("50.00"), subscription_status="active",
        current_plan_name="legacy", autopay_enabled=True,
    )
    target_id = target.id
    snapshot = {
        "telegram_id": target.telegram_id,
        "balance_kopeks": 500000,
        "source_subscription": {
            "short_uuid_key": "wanted-short",
            "end_date": None,
            "effective_active": False,
            "tariff_id": None,
        },
    }
    if failure == "legacy_duplicate":
        other = await make_user(telegram_id=992118)
        db.add(LegacyProviderIdentity(
            source="bedolaga",
            provider="google",
            legacy_subject="duplicate-legacy-subject",
            user_id=other.id,
            email="dup@example.com",
            email_verified=True,
        ))
        snapshot["google_id"] = "duplicate-legacy-subject"
        snapshot["email"] = "dup@example.com"
        snapshot["email_verified_provider"] = "google"
    else:
        snapshot["balance_kopeks"] = 10**15
    session = MigrationSession(
        file_sha256="f" * 64,
        status="running",
        stage="execute_users",
        migration_started_at=datetime.now(timezone.utc),
        config={},
    )
    db.add(session)
    await db.flush()
    item = MigrationItem(
        session_id=session.id,
        source_user_id=9,
        status="pending",
        snapshot=snapshot,
        target_user_id=target_id,
        existing_user_action="sync",
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)

    async def must_not_call(*args, **kwargs):
        raise AssertionError("profile lookup/delete must not run before validation")

    monkeypatch.setattr(runner.remnawave, "get_user_by_id", must_not_call)
    monkeypatch.setattr(runner.remnawave, "delete_user_for_cleanup", must_not_call)
    monkeypatch.setattr(runner.remnawave, "find_user_by_short_uuid", must_not_call)
    await runner.execute_item(db, session, item)
    assert item.status == "conflict"
    assert item.error_code == (
        "legacy_provider_identity_duplicate"
        if failure == "legacy_duplicate"
        else "balance_overflow"
    )
    await db.commit()
    refreshed = await db.get(User, target_id, populate_existing=True)
    assert refreshed.remnawave_numeric_id == 780
    assert refreshed.balance == Decimal("50.00")
    assert refreshed.current_plan_name == "legacy"
    assert refreshed.autopay_enabled is True


async def test_run_users_pass_continues_after_rollback_required_guard_conflict(
    db, make_user, monkeypatch,
):
    from datetime import datetime, timezone

    from app.models import MigrationItem, MigrationSession
    from app.services import sse
    from app.services.bedolaga_migration import runner

    target = await make_user(
        telegram_id=992119, balance=Decimal("50.00"), subscription_status="active",
        current_plan_name="legacy", autopay_enabled=True,
    )
    target_id = target.id
    db.add(RemnawaveProfileCleanupJob(
        remnawave_profile_id=995,
        source_user_id=None,
        canonical_user_id=None,
        status="pending",
    ))
    session = MigrationSession(
        file_sha256="e" * 64,
        status="running",
        stage="execute_users",
        migration_started_at=datetime.now(timezone.utc),
        config={},
    )
    db.add(session)
    await db.flush()
    first = MigrationItem(
        session_id=session.id,
        source_user_id=1,
        status="pending",
        snapshot={
            "telegram_id": target.telegram_id,
            "balance_kopeks": 500000,
            "source_subscription": {
                "short_uuid_key": None,
                "end_date": None,
                "effective_active": False,
                "tariff_id": None,
            },
        },
        target_user_id=target_id,
        existing_user_action="sync",
    )
    second = MigrationItem(
        session_id=session.id,
        source_user_id=2,
        status="pending",
        snapshot={
            "telegram_id": 992120,
            "balance_kopeks": 1234,
            "source_subscription": None,
        },
    )
    db.add_all([first, second])
    await db.commit()
    first_id, second_id = first.id, second.id

    async def fenced_lookup(username):
        return {"id": 995, "username": username}

    monkeypatch.setattr(runner.remnawave, "find_user_by_username", fenced_lookup)
    events: list[tuple] = []
    monkeypatch.setattr(
        sse, "publish_migration", lambda *args, **kwargs: events.append(args)
    )
    await runner.run_users_pass(db, session)
    assert session.processed == 2
    assert session.failed == 1
    assert session.successful == 1
    failed_item = await db.get(MigrationItem, first_id, populate_existing=True)
    successful_item = await db.get(MigrationItem, second_id, populate_existing=True)
    assert failed_item.status == "failed"
    assert failed_item.error_code == "remnawave_profile_cleanup_conflict"
    assert successful_item.status == "successful"
    assert [event[2]["processed"] for event in events] == [1, 2]
    assert events[-1][2]["failed"] == 1
    assert events[-1][2]["successful"] == 1
    restored = await db.get(User, target_id, populate_existing=True)
    assert restored.balance == Decimal("50.00")
    assert restored.current_plan_name == "legacy"
    assert restored.autopay_enabled is True


async def test_bedolaga_direct_delete_failure_preserves_target_baseline(
    db, make_user, monkeypatch,
):
    from datetime import datetime, timezone

    from app.models import MigrationItem, MigrationSession
    from app.services.bedolaga_migration import runner

    raw = await make_user(
        telegram_id=992116, remnawave_numeric_id=779, remnawave_username="ttx779",
        balance=Decimal("50.00"), subscription_status="active",
        current_plan_name="legacy", autopay_enabled=True,
    )
    target_id = raw.id
    session = MigrationSession(
        file_sha256="d" * 64,
        status="running",
        stage="execute_users",
        migration_started_at=datetime.now(timezone.utc),
        config={},
    )
    db.add(session)
    await db.flush()
    item = MigrationItem(
        session_id=session.id,
        source_user_id=8,
        status="pending",
        snapshot={
            "telegram_id": raw.telegram_id,
            "google_id": "delete-fail-google",
            "email": "delete-fail@example.com",
            "email_verified_provider": "google",
            "balance_kopeks": 500000,
            "source_subscription": {
                "short_uuid_key": "wanted-short",
                "end_date": None,
                "effective_active": False,
                "tariff_id": None,
            },
        },
        target_user_id=target_id,
        existing_user_action="sync",
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)

    async def live_profile(profile_id):
        assert profile_id == 779
        return {"id": 779, "username": "ttx779", "shortUuid": "old-short"}

    async def no_short_owner(short_uuid):
        return None

    async def delete_fails(profile_id):
        raise remnawave.RemnawaveError("delete rejected")

    monkeypatch.setattr(runner.remnawave, "get_user_by_id", live_profile)
    monkeypatch.setattr(runner.remnawave, "find_user_by_short_uuid", no_short_owner)
    monkeypatch.setattr(runner.remnawave, "delete_user_for_cleanup", delete_fails)
    await runner.execute_item(db, session, item)
    assert item.status == "failed"
    assert (item.error_code or "").startswith("remnawave_error:")
    await db.commit()
    target = await db.get(User, target_id, populate_existing=True)
    assert target.balance == Decimal("50.00")
    assert target.current_plan_name == "legacy"
    assert target.subscription_status == "active"
    assert target.autopay_enabled is True
    assert target.remnawave_numeric_id == 779
    assert target.remnawave_username == "ttx779"
    identities = (await db.scalars(select(LegacyProviderIdentity).where(
        LegacyProviderIdentity.user_id == target_id,
    ))).all()
    assert identities == []


async def test_contact_matched_existing_profile_race_queues_cleanup(
    db, make_user, monkeypatch,
):
    user = await make_user(telegram_id=992112)
    user_id = user.id
    canonical = await make_user(telegram_id=992113)

    async def username_taken(**kwargs):
        raise remnawave.RemnawaveUsernameTaken("taken")

    async def find_and_merge(username):
        async with _factory_for(db)() as side:
            from app.services.subscription_segments import lock_accounting

            await lock_accounting(side)
            row = await side.scalar(
                select(User).where(User.id == user_id).with_for_update()
            )
            row.merged_into_user_id = canonical.id
            await side.commit()
        return {
            "id": 90,
            "username": username,
            "telegramId": user.telegram_id,
            "status": "DISABLED",
            "shortUuid": "contact-short",
            "expireAt": remnawave_profiles.NO_PLAN_PROFILE_EXPIRE_AT.isoformat(),
            "activeInternalSquads": [],
        }

    monkeypatch.setattr(remnawave, "create_user", username_taken)
    monkeypatch.setattr(remnawave, "find_user_by_username", find_and_merge)
    returned = await remnawave_profiles.create_initial_disabled_profile(db, user)
    await db.commit()
    assert returned.remnawave_numeric_id is None
    job = await db.scalar(
        select(RemnawaveProfileCleanupJob).where(
            RemnawaveProfileCleanupJob.remnawave_profile_id == 90
        )
    )
    assert job is not None
    assert job.source_user_id == user_id
    assert job.canonical_user_id == canonical.id
    assert job.reason == "account_merge_race"


async def test_restore_contact_matched_profile_race_queues_cleanup(
    db, make_user, monkeypatch,
):
    user = await make_user(
        telegram_id=992114, remnawave_numeric_id=91, remnawave_username="ttx91"
    )
    user_id = user.id
    canonical = await make_user(
        telegram_id=992115, remnawave_numeric_id=92, remnawave_username="ttx92"
    )
    raw = {
        "id": 91,
        "username": "ttx91",
        "telegramId": user.telegram_id,
        "status": "DISABLED",
        "shortUuid": "restore-short",
        "expireAt": remnawave_profiles.NO_PLAN_PROFILE_EXPIRE_AT.isoformat(),
        "activeInternalSquads": [],
    }
    raw_canonical = {
        "id": 92,
        "username": "ttx92",
        "telegramId": canonical.telegram_id,
        "status": "DISABLED",
        "shortUuid": "canonical-short",
        "expireAt": remnawave_profiles.NO_PLAN_PROFILE_EXPIRE_AT.isoformat(),
        "activeInternalSquads": [],
    }
    index = {
        "id": {91: raw, 92: raw_canonical},
        "username": {"ttx91": raw, "ttx92": raw_canonical},
        "short_uuid": {},
    }
    original_find = remnawave_profiles._find_remote_profile

    async def find_and_merge(session, panel_index, candidate):
        found = await original_find(session, panel_index, candidate)
        if found is None or candidate.id != user_id:
            return found
        async with _factory_for(db)() as side:
            from app.services.subscription_segments import lock_accounting

            await lock_accounting(side)
            row = await side.scalar(
                select(User).where(User.id == user_id).with_for_update()
            )
            row.merged_into_user_id = canonical.id
            row.remnawave_numeric_id = None
            await side.commit()
        return found

    monkeypatch.setattr(remnawave_profiles, "_find_remote_profile", find_and_merge)
    created = await remnawave_profiles.restore_missing_profiles(
        db, panel_index=index
    )
    assert created == 0
    await db.commit()
    job = await db.scalar(
        select(RemnawaveProfileCleanupJob).where(
            RemnawaveProfileCleanupJob.remnawave_profile_id == 91
        )
    )
    assert job is not None
    assert job.source_user_id == user_id
    assert job.canonical_user_id == canonical.id
