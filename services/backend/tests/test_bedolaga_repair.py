from app.models import MigrationItem
from app.services.bedolaga_migration import runner
from app.services.bedolaga_migration import repair
from tests.test_bedolaga_runner import _make_session


def _item(session_id, source_user_id, **overrides) -> MigrationItem:
    defaults = dict(session_id=session_id, source_user_id=source_user_id, status="pending", snapshot={})
    defaults.update(overrides)
    return MigrationItem(**defaults)


async def _seed_session7_shape(db, make_user):
    session = await _make_session(db)
    u1 = await make_user(telegram_id=910000001)
    u2 = await make_user(telegram_id=910000002)
    u3 = await make_user(telegram_id=910000003)
    items = [
        _item(session.id, 1, status="successful", target_user_id=u1.id),
        _item(session.id, 2, status="merged", target_user_id=u2.id, existing_user_action="sync"),
        _item(session.id, 3, status="skipped", target_user_id=u3.id,
              conflict_resolution={"code": "renewal_period_unresolved", "action": "skip"}),
        _item(session.id, 4, status="skipped", existing_user_action="skip"),
        _item(session.id, 5, status="excluded"),
        _item(session.id, 6, status="conflict", error_code="source_short_uuid_owned_by_other_user"),
        _item(session.id, 7, status="pending"),
    ]
    db.add_all(items)
    await db.commit()
    for item in items:
        await db.refresh(item)
    return session, items


async def test_classification_buckets_are_precise(db, make_user):
    session, items = await _seed_session7_shape(db, make_user)
    successful, merged, workaround_skip, other_skip, excluded, conflict, pending = items

    classification = await repair.classify_session_for_repair(db, session)

    assert classification.bucket_a_ids == [successful.id, merged.id]
    assert classification.bucket_b_ids == [workaround_skip.id]
    assert classification.bucket_c_ids == [excluded.id]
    assert classification.bucket_d_ids == [conflict.id]
    assert set(classification.other_ids) == {other_skip.id, pending.id}
    assert classification.reopen_ids == [successful.id, merged.id, workaround_skip.id]


async def test_apply_repair_reopens_only_bucket_a_and_b(db, make_user):
    session, items = await _seed_session7_shape(db, make_user)
    successful, merged, workaround_skip, other_skip, excluded, conflict, pending = items

    await repair.apply_repair(db, session)

    for item in (successful, merged, workaround_skip):
        await db.refresh(item)
        assert item.status == "pending"
        assert item.conflict_resolution is None
        assert item.error_code is None

    for item, expected_status in (
        (other_skip, "skipped"), (excluded, "excluded"), (conflict, "conflict"), (pending, "pending"),
    ):
        await db.refresh(item)
        assert item.status == expected_status


async def test_apply_repair_preserves_target_user_id_for_reuse(db, make_user):
    session, items = await _seed_session7_shape(db, make_user)
    successful = items[0]
    original_target_id = successful.target_user_id

    await repair.apply_repair(db, session)

    await db.refresh(successful)
    assert successful.target_user_id == original_target_id


async def test_apply_repair_is_idempotent_when_called_twice_without_a_run(db, make_user):
    session, _ = await _seed_session7_shape(db, make_user)

    first = await repair.apply_repair(db, session)
    second = await repair.apply_repair(db, session)

    assert first.reopen_ids != []
    assert second.reopen_ids == []


async def test_dry_run_never_mutates(db, make_user):
    session, items = await _seed_session7_shape(db, make_user)
    successful = items[0]

    await repair.classify_session_for_repair(db, session)

    await db.refresh(successful)
    assert successful.status == "successful"


async def test_repair_replay_does_not_reclassify_a_fresh_create_as_merged(db):
    session = await _make_session(db)
    item = MigrationItem(
        session_id=session.id, source_user_id=1, status="pending", existing_user_match=False,
        snapshot={
            "telegram_id": 920000001, "google_id": None, "yandex_id": None, "discord_id": None,
            "balance_kopeks": 0, "referred_by_id": None, "email_verified_provider": None,
            "source_subscription": None,
        },
    )
    db.add(item)
    await db.commit()

    await runner.run_users_pass(db, session)
    await db.refresh(item)
    assert item.status == "successful"
    first_target_id = item.target_user_id
    assert first_target_id is not None
    assert item.existing_user_action is None

    item.status = "pending"
    item.completed_at = None
    item.started_at = None
    await db.commit()

    await runner.run_users_pass(db, session)
    await db.refresh(item)
    assert item.status == "successful"
    assert item.target_user_id == first_target_id
    assert item.existing_user_action is None


async def test_repair_replay_keeps_a_genuine_match_merged(db, make_user):
    existing = await make_user(telegram_id=920000002)
    session = await _make_session(db)
    item = MigrationItem(
        session_id=session.id, source_user_id=2, status="pending",
        target_user_id=existing.id, existing_user_match=True,
        snapshot={
            "telegram_id": 920000002, "google_id": None, "yandex_id": None, "discord_id": None,
            "balance_kopeks": 0, "referred_by_id": None, "email_verified_provider": None,
            "source_subscription": None,
        },
    )
    db.add(item)
    await db.commit()

    await runner.run_users_pass(db, session)
    await db.refresh(item)
    assert item.status == "merged"
    assert item.existing_user_action == "sync"

    item.status = "pending"
    item.completed_at = None
    item.started_at = None
    await db.commit()

    await runner.run_users_pass(db, session)
    await db.refresh(item)
    assert item.status == "merged"
    assert item.target_user_id == existing.id


async def test_reopen_items_only_touches_the_given_ids(db, make_user):
    session, items = await _seed_session7_shape(db, make_user)
    successful, merged, workaround_skip, other_skip, excluded, conflict, pending = items

    reopened_count = await repair.reopen_items(db, session, [successful.id])

    assert reopened_count == 1
    await db.refresh(successful)
    assert successful.status == "pending"
    assert successful.conflict_resolution is None

    for item, expected_status in (
        (merged, "merged"), (workaround_skip, "skipped"), (other_skip, "skipped"),
        (excluded, "excluded"), (conflict, "conflict"), (pending, "pending"),
    ):
        await db.refresh(item)
        assert item.status == expected_status


async def test_reopen_items_is_idempotent_when_called_twice_without_a_run(db, make_user):
    session, items = await _seed_session7_shape(db, make_user)
    successful = items[0]

    first = await repair.reopen_items(db, session, [successful.id])
    second = await repair.reopen_items(db, session, [successful.id])

    assert first == 1
    assert second == 0


async def test_reopen_items_preserves_target_user_id_existing_user_match_and_snapshot(db, make_user):
    session, items = await _seed_session7_shape(db, make_user)
    successful = items[0]
    successful.existing_user_match = False
    successful.snapshot = {"telegram_id": 1}
    await db.commit()
    original_target_id = successful.target_user_id

    await repair.reopen_items(db, session, [successful.id])

    await db.refresh(successful)
    assert successful.target_user_id == original_target_id
    assert successful.existing_user_match is False
    assert successful.snapshot == {"telegram_id": 1}


async def test_reopen_items_can_reopen_an_explicit_conflict_item(db, make_user):
    session, items = await _seed_session7_shape(db, make_user)
    successful, merged, workaround_skip, other_skip, excluded, conflict, pending = items

    reopened_count = await repair.reopen_items(db, session, [conflict.id])

    assert reopened_count == 1
    await db.refresh(conflict)
    assert conflict.status == "pending"
    assert conflict.error_code is None
    assert conflict.conflict_resolution is None

    for item, expected_status in (
        (successful, "successful"), (merged, "merged"),
        (workaround_skip, "skipped"), (other_skip, "skipped"),
        (excluded, "excluded"), (pending, "pending"),
    ):
        await db.refresh(item)
        assert item.status == expected_status
