"""Freshness guard for Remnawave profile sync before backups.

The backup sync reads a page of users, then re-reads each row under the
accounting and user locks.  A concurrent link regeneration between those two
reads must win over the older panel snapshot.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from sqlalchemy import DateTime, func, literal, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.config import settings
from app.models import (
    RemnawaveProfileCleanupJob,
    User,
)
from app.services import remnawave, remnawave_profiles
from app.tasks import backup_worker, database_backup


def _profile(
    user_id: int,
    *,
    remote_id: int,
    telegram_id: int,
    short_uuid: str,
    url: str,
    description: str = "panel-profile",
) -> dict:
    return {
        "id": remote_id,
        "username": f"ttx{user_id}",
        "telegramId": telegram_id,
        "shortUuid": short_uuid,
        "subscriptionUrl": url,
        "vlessUuid": f"vless-{short_uuid}",
        "trojanPassword": f"trojan-{short_uuid}",
        "ssPassword": f"ss-{short_uuid}",
        "status": "ACTIVE",
        "expireAt": "2099-01-01T00:00:00+00:00",
        "activeInternalSquads": [],
        "description": description,
    }


def _install_panel(monkeypatch, raws: list[dict]) -> None:
    async def fake_iter_all_users(size=500):
        yield list(raws)

    monkeypatch.setattr(remnawave, "iter_all_users", fake_iter_all_users)


def _factory_for(db):
    return async_sessionmaker(db.bind, expire_on_commit=False)


async def _age_rows(db, *user_ids: int) -> None:
    await db.execute(
        text(
            "UPDATE users SET updated_at = clock_timestamp() - interval '1 hour' "
            "WHERE id = ANY(:ids)"
        ),
        {"ids": list(user_ids)},
    )
    await db.commit()


async def test_backup_sync_skips_concurrently_regenerated_link_and_handles_next_row(
    db, make_user, monkeypatch,
):
    raced = await make_user(
        telegram_id=993001,
        remnawave_numeric_id=7001,
        remnawave_short_uuid="old-short",
        subscription_url="https://sub.example.test/get/old-short",
        remnawave_profile_snapshot={
            "short_uuid": "old-short",
            "subscription_url": "https://sub.example.test/get/old-short",
            "username": f"ttx{1}",
        },
    )
    following = await make_user(telegram_id=993002, remnawave_numeric_id=7002)
    await _age_rows(db, raced.id, following.id)
    old_raw = _profile(
        raced.id,
        remote_id=7001,
        telegram_id=993001,
        short_uuid="old-short",
        url="https://sub.example.test/get/old-short",
        description="stale-panel-description",
    )
    next_raw = _profile(
        following.id,
        remote_id=7002,
        telegram_id=993002,
        short_uuid="next-short",
        url="https://sub.example.test/get/next-short",
        description="fresh-next-description",
    )
    _install_panel(monkeypatch, [old_raw, next_raw])

    factory = _factory_for(db)
    page_read = asyncio.Event()
    updated = asyncio.Event()
    original_find = remnawave_profiles._find_remote_profile
    marker: list[datetime] = []
    second_read: list[datetime] = []

    async def gated_find(sync_db, index, user):
        remote = await original_find(sync_db, index, user)
        if user.id == raced.id:
            marker.append(await sync_db.scalar(select(func.clock_timestamp())))
            page_read.set()
            await asyncio.wait_for(updated.wait(), timeout=5)
        return remote

    monkeypatch.setattr(remnawave_profiles, "_find_remote_profile", gated_find)

    new_snapshot = {
        "short_uuid": "new-short",
        "subscription_url": "https://sub.example.test/get/new-short",
        "vless_uuid": "vless-new-short",
        "trojan_password": "trojan-new-short",
        "ss_password": "ss-new-short",
        "description": "regenerated-by-user",
    }

    async def regenerate_link() -> None:
        await asyncio.wait_for(page_read.wait(), timeout=5)
        async with factory() as second:
            await second.execute(
                text(
                    "UPDATE users SET subscription_url = :url, "
                    "remnawave_short_uuid = :short_uuid, "
                    "remnawave_profile_snapshot = CAST(:snapshot AS jsonb), "
                    "updated_at = clock_timestamp() "
                    "WHERE id = :user_id"
                ),
                {
                    "url": new_snapshot["subscription_url"],
                    "short_uuid": new_snapshot["short_uuid"],
                    "snapshot": __import__("json").dumps(new_snapshot),
                    "user_id": raced.id,
                },
            )
            fresh_updated_at = await second.scalar(
                select(User.updated_at).where(User.id == raced.id)
            )
            assert fresh_updated_at is not None
            second_read.append(fresh_updated_at)
            await second.commit()
        updated.set()

    async def run_sync() -> int:
        async with factory() as sync_session:
            return await remnawave_profiles.sync_remnawave_profiles_for_backup(sync_session)

    updater = asyncio.create_task(regenerate_link())
    try:
        sync_task = asyncio.create_task(run_sync())
        count = await asyncio.wait_for(sync_task, timeout=10)
        await asyncio.wait_for(updater, timeout=5)
    finally:
        updated.set()
        if not updater.done():
            await asyncio.gather(updater, return_exceptions=True)

    assert marker and second_read
    # The regenerated row is fresh relative to the snapshot taken before the
    # panel index was fetched.
    assert second_read[0] >= marker[0]
    assert count == 1  # stale raced row skipped; next row still synchronized

    async with factory() as reader:
        fresh_raced = await reader.scalar(
            select(User).where(User.id == raced.id).execution_options(populate_existing=True)
        )
        fresh_following = await reader.scalar(
            select(User)
            .where(User.id == following.id)
            .execution_options(populate_existing=True)
        )
    assert fresh_raced is not None and fresh_following is not None
    # Separate read proves the newer subscription link and snapshot survived.
    assert fresh_raced.subscription_url == new_snapshot["subscription_url"]
    assert fresh_raced.remnawave_short_uuid == new_snapshot["short_uuid"]
    assert fresh_raced.remnawave_profile_snapshot["short_uuid"] == "new-short"
    assert fresh_raced.remnawave_profile_snapshot["subscription_url"] == new_snapshot["subscription_url"]
    assert fresh_raced.remnawave_profile_snapshot["trojan_password"] == "trojan-new-short"
    assert fresh_raced.remnawave_profile_snapshot["description"] == "regenerated-by-user"
    assert fresh_raced.updated_at == second_read[0]

    # The following row was still updated from the same panel snapshot.
    assert fresh_following.subscription_url == "https://sub.example.test/get/next-short"
    assert fresh_following.remnawave_short_uuid == "next-short"
    assert fresh_following.remnawave_profile_snapshot["short_uuid"] == "next-short"
    assert fresh_following.remnawave_profile_snapshot["description"] == "fresh-next-description"


async def test_backup_sync_equality_boundary_is_treated_as_fresh(
    db, make_user, monkeypatch,
):
    fixed_now = datetime.now(timezone.utc) + timedelta(minutes=5)

    class FixedFunc:
        def clock_timestamp(self):
            return literal(fixed_now, type_=DateTime(timezone=True))

    monkeypatch.setattr(remnawave_profiles, "func", FixedFunc())

    user = await make_user(
        telegram_id=993010,
        remnawave_numeric_id=7010,
        remnawave_short_uuid="old-short",
        subscription_url="https://sub.example.test/get/old-short",
        remnawave_profile_snapshot={
            "short_uuid": "old-short",
            "subscription_url": "https://sub.example.test/get/old-short",
        },
    )
    await _age_rows(db, user.id)
    raw = _profile(
        user.id,
        remote_id=7010,
        telegram_id=993010,
        short_uuid="old-short",
        url="https://sub.example.test/get/old-short",
        description="stale-boundary",
    )
    _install_panel(monkeypatch, [raw])
    factory = _factory_for(db)
    page_read = asyncio.Event()
    updated = asyncio.Event()
    original_find = remnawave_profiles._find_remote_profile

    async def gated_find(sync_db, index, target):
        remote = await original_find(sync_db, index, target)
        if target.id == user.id:
            page_read.set()
            await asyncio.wait_for(updated.wait(), timeout=5)
        return remote

    monkeypatch.setattr(remnawave_profiles, "_find_remote_profile", gated_find)

    async def set_boundary_timestamp() -> None:
        await asyncio.wait_for(page_read.wait(), timeout=5)
        async with factory() as second:
            await second.execute(
                text(
                    "UPDATE users SET subscription_url = :url, "
                    "remnawave_short_uuid = :short_uuid, updated_at = :ts "
                    "WHERE id = :user_id"
                ),
                {
                    "url": "https://sub.example.test/get/equal-new",
                    "short_uuid": "equal-new",
                    "ts": fixed_now,
                    "user_id": user.id,
                },
            )
            await second.commit()
        updated.set()

    async def run_sync() -> int:
        async with factory() as sync_session:
            return await remnawave_profiles.sync_remnawave_profiles_for_backup(sync_session)

    second_task = asyncio.create_task(set_boundary_timestamp())
    try:
        count = await asyncio.wait_for(run_sync(), timeout=10)
        await asyncio.wait_for(second_task, timeout=5)
    finally:
        updated.set()
        if not second_task.done():
            await asyncio.gather(second_task, return_exceptions=True)
    assert count == 0
    async with factory() as reader:
        fresh = await reader.scalar(
            select(User).where(User.id == user.id).execution_options(populate_existing=True)
        )
    assert fresh.subscription_url == "https://sub.example.test/get/equal-new"
    assert fresh.remnawave_short_uuid == "equal-new"
    assert fresh.updated_at == fixed_now


async def test_backup_sync_missing_snapshot_timestamp_does_not_skip(
    db, make_user, monkeypatch,
):
    class MissingClock:
        def clock_timestamp(self):
            return literal(None, type_=DateTime(timezone=True))

    monkeypatch.setattr(remnawave_profiles, "func", MissingClock())
    user = await make_user(
        telegram_id=993011,
        remnawave_numeric_id=7011,
        remnawave_short_uuid="old-short",
        subscription_url="https://sub.example.test/get/old-short",
        remnawave_profile_snapshot={"short_uuid": "old-short"},
    )
    await _age_rows(db, user.id)
    raw = _profile(
        user.id,
        remote_id=7011,
        telegram_id=993011,
        short_uuid="updated-short",
        url="https://sub.example.test/get/updated-short",
        description="missing-clock",
    )
    _install_panel(monkeypatch, [raw])
    factory = _factory_for(db)
    async with factory() as sync_session:
        count = await remnawave_profiles.sync_remnawave_profiles_for_backup(sync_session)
    assert count == 1
    async with factory() as reader:
        fresh = await reader.scalar(
            select(User).where(User.id == user.id).execution_options(populate_existing=True)
        )
    assert fresh.subscription_url == "https://sub.example.test/get/updated-short"
    assert fresh.remnawave_short_uuid == "updated-short"


def test_freshness_helper_matches_missing_value_semantics():
    now = datetime.now(timezone.utc)
    assert remnawave_profiles.snapshot_row_is_fresh(now, now) is True
    assert remnawave_profiles.snapshot_row_is_fresh(now, now - timedelta(seconds=1)) is True
    assert remnawave_profiles.snapshot_row_is_fresh(now - timedelta(seconds=1), now) is False
    assert remnawave_profiles.snapshot_row_is_fresh(None, now) is False
    assert remnawave_profiles.snapshot_row_is_fresh(now, None) is False
    assert remnawave_profiles.snapshot_row_is_fresh(None, None) is False


async def test_backup_sync_skips_merged_row_and_binding_fenced_profile(
    db, make_user, monkeypatch,
):
    canonical = await make_user(telegram_id=993020, remnawave_numeric_id=7020)
    merged = await make_user(
        telegram_id=993021,
        remnawave_numeric_id=7021,
        remnawave_short_uuid="merged-old",
        subscription_url="https://sub.example.test/get/merged-old",
    )
    fenced = await make_user(telegram_id=993022, remnawave_numeric_id=None)
    await _age_rows(db, merged.id, canonical.id, fenced.id)
    merged_raw = _profile(
        merged.id,
        remote_id=7021,
        telegram_id=993021,
        short_uuid="merged-new",
        url="https://sub.example.test/get/merged-new",
    )
    fenced_raw = _profile(
        fenced.id,
        remote_id=7022,
        telegram_id=993022,
        short_uuid="fenced-new",
        url="https://sub.example.test/get/fenced-new",
    )
    db.add(
        RemnawaveProfileCleanupJob(
            remnawave_profile_id=7022,
            source_user_id=canonical.id,
            canonical_user_id=canonical.id,
            reason="account_merge",
            status="pending",
        )
    )
    await db.commit()

    factory = _factory_for(db)
    page_read = asyncio.Event()
    updated = asyncio.Event()
    original_find = remnawave_profiles._find_remote_profile

    async def gated_find(sync_db, index, user):
        remote = await original_find(sync_db, index, user)
        if user.id == merged.id:
            page_read.set()
            await asyncio.wait_for(updated.wait(), timeout=5)
        return remote

    monkeypatch.setattr(remnawave_profiles, "_find_remote_profile", gated_find)
    _install_panel(monkeypatch, [merged_raw, fenced_raw])

    async def merge_between_reads() -> None:
        await asyncio.wait_for(page_read.wait(), timeout=5)
        async with factory() as second:
            await second.execute(
                text(
                    "UPDATE users SET merged_into_user_id = :canonical "
                    "WHERE id = :user_id"
                ),
                {"canonical": canonical.id, "user_id": merged.id},
            )
            await second.commit()
        updated.set()

    async def run_sync() -> int:
        async with factory() as sync_session:
            return await remnawave_profiles.sync_remnawave_profiles_for_backup(sync_session)

    merger = asyncio.create_task(merge_between_reads())
    try:
        count = await asyncio.wait_for(run_sync(), timeout=10)
        await asyncio.wait_for(merger, timeout=5)
    finally:
        updated.set()
        if not merger.done():
            await asyncio.gather(merger, return_exceptions=True)

    assert count == 0
    async with factory() as reader:
        fresh_merged = await reader.scalar(
            select(User).where(User.id == merged.id).execution_options(populate_existing=True)
        )
        fresh_fenced = await reader.scalar(
            select(User).where(User.id == fenced.id).execution_options(populate_existing=True)
        )
    assert fresh_merged.merged_into_user_id == canonical.id
    assert fresh_merged.subscription_url == "https://sub.example.test/get/merged-old"
    assert fresh_fenced.remnawave_numeric_id is None
    assert fresh_fenced.subscription_url is None
    assert fresh_fenced.remnawave_short_uuid is None


async def test_backup_worker_recovery_path_syncs_with_real_freshness_guard(
    db, tmp_path, make_user, monkeypatch,
):
    user = await make_user(
        telegram_id=993030,
        remnawave_numeric_id=7030,
        subscription_url="https://sub.example.test/get/worker-old",
    )
    await _age_rows(db, user.id)
    raw = _profile(
        user.id,
        remote_id=7030,
        telegram_id=993030,
        short_uuid="worker-new",
        url="https://sub.example.test/get/worker-new",
        description="worker-recovery",
    )
    _install_panel(monkeypatch, [raw])
    factory = _factory_for(db)
    recovery = tmp_path / "backups"
    logs = tmp_path / "logs"
    staging = tmp_path / "staging"
    staging.mkdir()
    logs.mkdir()
    monkeypatch.setattr(backup_worker, "RECOVERY_DIR", recovery)
    monkeypatch.setattr(backup_worker, "LOG_DIR", logs)
    monkeypatch.setattr(backup_worker, "LOG_ARCHIVE_DIR", logs / "archive")
    monkeypatch.setattr(backup_worker, "STAGING_DIR", staging)
    monkeypatch.setattr(backup_worker, "AsyncSessionFactory", factory)

    async def configuration():
        return backup_worker.Configuration(3, 6, False, False, "", "password", ())

    monkeypatch.setattr(backup_worker, "_configuration", configuration)

    def create_backup(**kwargs):
        kwargs["destination"].write_bytes(b"synthetic")

    monkeypatch.setattr(backup_worker, "create_recovery_backup", create_backup)
    _filename, results = await backup_worker._execute("f" * 32, "recovery")
    assert results["remnawave_sync"] == {"ok": True, "profiles": 1}
    async with factory() as reader:
        fresh = await reader.scalar(
            select(User).where(User.id == user.id).execution_options(populate_existing=True)
        )
    assert fresh.subscription_url == "https://sub.example.test/get/worker-new"
    assert fresh.remnawave_short_uuid == "worker-new"


async def test_database_backup_path_syncs_before_dump(
    db, tmp_path, make_user, monkeypatch,
):
    user = await make_user(
        telegram_id=993031,
        remnawave_numeric_id=7031,
        subscription_url="https://sub.example.test/get/db-old",
    )
    await _age_rows(db, user.id)
    raw = _profile(
        user.id,
        remote_id=7031,
        telegram_id=993031,
        short_uuid="db-new",
        url="https://sub.example.test/get/db-new",
        description="database-backup",
    )
    _install_panel(monkeypatch, [raw])
    factory = _factory_for(db)
    monkeypatch.setattr("app.database.AsyncSessionFactory", factory)
    monkeypatch.setattr(settings, "database_backup_enabled", True)
    monkeypatch.setattr(settings, "database_backup_dir", str(tmp_path))
    monkeypatch.setattr(settings, "database_backup_compress", False)
    monkeypatch.setattr(settings, "database_backup_password", "")
    monkeypatch.setattr(settings, "database_backup_send_telegram", False)
    monkeypatch.setattr(settings, "s3_backup_enabled", False)
    monkeypatch.setattr(settings, "database_backup_keep_days", 7)
    order: list[str] = []

    def fake_create_backup(backup_dir, filename, db_url, **kwargs):
        order.append("dump")
        backup_dir.mkdir(parents=True, exist_ok=True)
        path = backup_dir / filename
        path.write_bytes(b"-- synthetic database dump")
        return path

    monkeypatch.setattr(database_backup, "_create_backup", fake_create_backup)
    original_sync = remnawave_profiles.sync_remnawave_profiles_for_backup

    async def observed_sync(session):
        order.append("sync")
        return await original_sync(session)

    monkeypatch.setattr(
        remnawave_profiles, "sync_remnawave_profiles_for_backup", observed_sync
    )
    await database_backup.run_database_backup()
    assert order == ["sync", "dump"]
    async with factory() as reader:
        fresh = await reader.scalar(
            select(User).where(User.id == user.id).execution_options(populate_existing=True)
        )
    assert fresh.subscription_url == "https://sub.example.test/get/db-new"
    assert fresh.remnawave_short_uuid == "db-new"
