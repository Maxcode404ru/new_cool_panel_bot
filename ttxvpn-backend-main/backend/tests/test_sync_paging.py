from uuid import uuid4

import pytest

from app.models.remnawave_sync_stage import RemnawavePanelUserStage, RemnawaveSyncRun
from app.services import remnawave, sse
from app.tasks import remnawave_sync
from app.tasks.remnawave_sync import _compact_panel_user, _iter_linked_users


async def _stage_linked_users(db, users):
    run_id = uuid4()
    db.add(RemnawaveSyncRun(id=run_id))
    await db.flush()
    db.add_all([
        RemnawavePanelUserStage(
            run_id=run_id,
            remnawave_user_id=user.remnawave_numeric_id,
            payload={"id": user.remnawave_numeric_id},
        )
        for user in users
    ])
    await db.commit()
    return run_id


async def test_iter_all_users_walks_every_page(monkeypatch):
    pages = {0: [{"id": n} for n in range(500)], 500: [{"id": n} for n in range(500, 700)]}
    requested = []

    async def fake_batch(start=0, size=500):
        requested.append((start, size))
        return pages.get(start, [])

    monkeypatch.setattr(remnawave, "get_all_users_batch", fake_batch)

    seen = [user["id"] async for page in remnawave.iter_all_users(size=500) for user in page]

    assert seen == list(range(700))
    assert requested == [(0, 500), (500, 500)]


async def test_iter_all_users_stops_on_a_short_page(monkeypatch):
    calls = []

    async def fake_batch(start=0, size=500):
        calls.append(start)
        return [{"id": 1}] if start == 0 else []

    monkeypatch.setattr(remnawave, "get_all_users_batch", fake_batch)

    pages = [page async for page in remnawave.iter_all_users(size=500)]

    assert pages == [[{"id": 1}]]
    assert calls == [0]


async def test_iter_all_users_handles_an_empty_panel(monkeypatch):
    async def fake_batch(start=0, size=500):
        return []

    monkeypatch.setattr(remnawave, "get_all_users_batch", fake_batch)

    assert [page async for page in remnawave.iter_all_users()] == []


async def test_linked_users_beyond_one_page_are_still_visited(db, make_user, monkeypatch):
    monkeypatch.setattr(remnawave_sync, "SYNC_PAGE_SIZE", 2)
    created = [
        await make_user(telegram_id=920100000 + n, remnawave_numeric_id=6000 + n)
        for n in range(5)
    ]
    run_id = await _stage_linked_users(db, created)

    seen = [user.id async for user, _payload in _iter_linked_users(db, run_id)]

    assert sorted(seen) == sorted(user.id for user in created)


async def test_pages_are_read_in_bounded_queries(db, make_user, monkeypatch):
    monkeypatch.setattr(remnawave_sync, "SYNC_PAGE_SIZE", 2)
    users = [
        await make_user(telegram_id=920200000 + n, remnawave_numeric_id=6100 + n)
        for n in range(5)
    ]
    run_id = await _stage_linked_users(db, users)

    queries = []
    original = db.execute

    async def _counting(statement, *args, **kwargs):
        queries.append(statement)
        return await original(statement, *args, **kwargs)

    db.execute = _counting
    try:
        collected = [user async for user, _payload in _iter_linked_users(db, run_id)]
    finally:
        db.execute = original

    assert len(collected) == 5
    assert len(queries) == 4


async def test_users_without_a_plan_are_excluded_when_requested(db, make_user, monkeypatch):
    monkeypatch.setattr(remnawave_sync, "SYNC_PAGE_SIZE", 10)
    without_plan = await make_user(
        telegram_id=920300001, remnawave_numeric_id=6200, current_plan_name=None,
    )
    with_plan = await make_user(
        telegram_id=920300002, remnawave_numeric_id=6201, current_plan_name="pro",
    )
    run_id = await _stage_linked_users(db, [without_plan, with_plan])

    seen = [
        user.id
        async for user, _payload in _iter_linked_users(db, run_id, require_plan=True)
    ]

    assert seen == [with_plan.id]


def test_the_panel_index_keeps_only_the_fields_the_sync_reads():
    raw = {
        "id": 1,
        "description": "d",
        "trafficLimitBytes": 10,
        "unrelatedHugeBlob": "x" * 10_000,
        "anotherField": [1, 2, 3],
    }

    compact = _compact_panel_user(raw)

    assert compact == {"id": 1, "description": "d", "trafficLimitBytes": 10}


def test_a_missing_field_is_simply_absent_from_the_index():
    assert _compact_panel_user({"id": 7}) == {"id": 7}


# ─── NOTIFY payload guard ────────────────────────────────────────────────────


def test_an_oversized_notify_payload_is_detected():
    assert sse.payload_too_large("x" * (sse.NOTIFY_PAYLOAD_LIMIT_BYTES + 1))
    assert not sse.payload_too_large("x" * 100)


def test_the_payload_limit_is_measured_in_bytes_not_characters():
    payload = "я" * (sse.NOTIFY_PAYLOAD_LIMIT_BYTES // 2)

    assert len(payload) < sse.NOTIFY_PAYLOAD_LIMIT_BYTES
    assert sse.payload_too_large(payload)


@pytest.mark.parametrize("size", [0, 10, 7999])
def test_ordinary_payloads_are_published(size):
    assert not sse.payload_too_large("x" * size)
