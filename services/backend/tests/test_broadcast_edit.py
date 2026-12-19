from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from app.models import Broadcast, BroadcastDelivery, MediaAsset, Notification
from app.services import telegram_auth, telegram_user_messages, worker_lock
from app.services.broadcast import claim_due_broadcasts, dispatch_claimed_broadcast
from app.services.broadcast_sync import DELETED_PLACEHOLDER, sync_broadcast_deliveries
from app.services.telegram_user_messages import MessageResult, _classify


@pytest.fixture
def sync_calls(monkeypatch):
    calls = []
    monkeypatch.setattr(
        "app.api.v1.admin_broadcasts.sync_broadcast_telegram_standalone",
        lambda: calls.append(1),
    )
    return calls


@pytest.fixture
def telegram(monkeypatch):
    calls = []
    outcomes = {}

    def _stub(name):
        async def _call(*args, **kwargs):
            calls.append((name, args, kwargs))
            result = outcomes.get(name, MessageResult("ok"))
            return result(args, kwargs) if callable(result) else result
        monkeypatch.setattr(telegram_user_messages, name, _call)

    for name in ("edit_text", "edit_caption", "edit_media", "delete_message"):
        _stub(name)
    return calls, outcomes


async def _admin_headers(make_user, cabinet_auth, monkeypatch):
    admin = await make_user(telegram_id=500100200)
    monkeypatch.setattr(telegram_auth, "is_admin_telegram_id", lambda _: True)
    return cabinet_auth(admin)


async def _media(db, kind="image") -> MediaAsset:
    asset = MediaAsset(kind=kind, data=b"bytes", content_type="image/png", size_bytes=5)
    db.add(asset)
    await db.commit()
    await db.refresh(asset)
    return asset


async def _broadcast(db, **overrides) -> Broadcast:
    defaults = dict(body_markdown="Hello", target_category="all", silent=False, status="sent",
                    sent_at=datetime.now(timezone.utc))
    defaults.update(overrides)
    broadcast = Broadcast(**defaults)
    db.add(broadcast)
    await db.commit()
    await db.refresh(broadcast)
    return broadcast


async def _delivery(db, broadcast, chat_id, *, age=timedelta(0), media_asset_id=None) -> BroadcastDelivery:
    delivery = BroadcastDelivery(
        broadcast_id=broadcast.id, chat_id=chat_id, message_id=chat_id * 10,
        has_media=media_asset_id is not None, media_asset_id=media_asset_id,
        revision=broadcast.revision, created_at=datetime.now(timezone.utc) - age,
    )
    db.add(delivery)
    await db.commit()
    await db.refresh(delivery)
    return delivery


def _future(hours=2) -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat()


# ─── Scheduled broadcasts ───────────────────────────────────────────────────


async def test_scheduled_broadcast_accepts_every_field(client, db, make_user, cabinet_auth, monkeypatch, sync_calls):
    headers = await _admin_headers(make_user, cabinet_auth, monkeypatch)
    old_media = await _media(db)
    new_media = await _media(db, "video")
    broadcast = await _broadcast(db, status="scheduled", sent_at=None, media_asset_id=old_media.id,
                                 scheduled_at=datetime.now(timezone.utc) + timedelta(hours=1))
    new_time = _future(5)

    response = await client.patch(f"/api/admin/broadcasts/{broadcast.id}", headers=headers, json={
        "body_markdown": "**New**", "media_asset_id": new_media.id, "target_category": "privilege",
        "target_ref_id": 1, "silent": True, "scheduled_at": new_time,
    })

    assert response.status_code == 200
    body = response.json()
    assert body["body_markdown"] == "**New**"
    assert body["media_asset_id"] == new_media.id
    assert (body["target_category"], body["target_ref_id"], body["silent"]) == ("privilege", 1, True)
    assert datetime.fromisoformat(body["scheduled_at"]) == datetime.fromisoformat(new_time)
    assert body["edited_at"] is not None and body["status"] == "scheduled"
    assert await db.get(MediaAsset, old_media.id) is None
    assert sync_calls == []

    removed = await client.patch(f"/api/admin/broadcasts/{broadcast.id}", headers=headers,
                                 json={"media_asset_id": None, "target_category": "all"})
    assert removed.status_code == 200
    assert removed.json()["media_asset_id"] is None
    assert removed.json()["target_ref_id"] is None


@pytest.mark.parametrize(("payload", "code"), [
    ({"scheduled_at": "2020-01-01T00:00:00+00:00"}, "scheduled_at_in_past"),
    ({"scheduled_at": "2099-01-01T00:00:00"}, "scheduled_at_timezone_required"),
    ({"scheduled_at": None}, "scheduled_at_required"),
    ({"body_markdown": None}, "body_markdown_required"),
    ({"body_markdown": "   "}, "broadcast_body_required"),
    ({"target_category": "campaign"}, "broadcast_target_ref_required"),
    ({"media_asset_id": 999}, "media_asset_not_found"),
])
async def test_scheduled_broadcast_rejects_invalid_updates(
    client, db, make_user, cabinet_auth, monkeypatch, payload, code,
):
    headers = await _admin_headers(make_user, cabinet_auth, monkeypatch)
    broadcast = await _broadcast(db, status="scheduled", sent_at=None,
                                 scheduled_at=datetime.now(timezone.utc) + timedelta(hours=1))

    response = await client.patch(f"/api/admin/broadcasts/{broadcast.id}", headers=headers, json=payload)

    assert response.status_code == 422
    assert response.json()["detail"] == code


async def test_body_length_follows_telegram_text_and_caption_limits(client, db, make_user, cabinet_auth, monkeypatch):
    headers = await _admin_headers(make_user, cabinet_auth, monkeypatch)
    media = await _media(db)
    broadcast = await _broadcast(db, status="scheduled", sent_at=None,
                                 scheduled_at=datetime.now(timezone.utc) + timedelta(hours=1))

    ok = await client.patch(f"/api/admin/broadcasts/{broadcast.id}", headers=headers,
                            json={"body_markdown": "**" + "a" * 4096 + "**"})
    too_long_caption = await client.patch(f"/api/admin/broadcasts/{broadcast.id}", headers=headers,
                                          json={"media_asset_id": media.id})
    create = await client.post("/api/admin/broadcasts", headers=headers,
                               json={"body_markdown": "a" * 4097, "target_category": "all"})

    assert ok.status_code == 200
    assert too_long_caption.status_code == 422
    assert too_long_caption.json()["detail"] == {"code": "broadcast_body_too_long", "max_length": 1024}
    assert create.status_code == 422
    assert create.json()["detail"] == {"code": "broadcast_body_too_long", "max_length": 4096}


async def test_deleting_scheduled_broadcast_removes_it_and_its_media(client, db, make_user, cabinet_auth, monkeypatch):
    headers = await _admin_headers(make_user, cabinet_auth, monkeypatch)
    media = await _media(db)
    broadcast = await _broadcast(db, status="scheduled", sent_at=None, media_asset_id=media.id,
                                 scheduled_at=datetime.now(timezone.utc) + timedelta(hours=1))

    response = await client.delete(f"/api/admin/broadcasts/{broadcast.id}", headers=headers)

    assert response.status_code == 204
    db.expire_all()
    assert await db.get(Broadcast, broadcast.id) is None
    assert await db.get(MediaAsset, media.id) is None
    missing = await client.delete(f"/api/admin/broadcasts/{broadcast.id}", headers=headers)
    assert missing.status_code == 404
    assert missing.json()["detail"] == "broadcast_not_found"


async def test_due_claim_skips_moved_and_deleted_broadcasts(db):
    now = datetime.now(timezone.utc)
    due = await _broadcast(db, status="scheduled", sent_at=None, scheduled_at=now - timedelta(minutes=1))
    await _broadcast(db, status="scheduled", sent_at=None, scheduled_at=now + timedelta(hours=1))
    await _broadcast(db, status="scheduled", sent_at=None, scheduled_at=now - timedelta(minutes=1), deleted_at=now)

    assert await claim_due_broadcasts(db, now) == [due.id]
    await db.refresh(due)
    assert due.status == "sending"
    assert await claim_due_broadcasts(db, now) == []


# ─── Sent broadcasts ────────────────────────────────────────────────────────


async def test_sent_broadcast_edit_bumps_revision_and_updates_news_feed(
    client, db, make_user, cabinet_auth, monkeypatch, sync_calls,
):
    headers = await _admin_headers(make_user, cabinet_auth, monkeypatch)
    broadcast = await _broadcast(db)
    await _delivery(db, broadcast, 1)

    response = await client.patch(f"/api/admin/broadcasts/{broadcast.id}", headers=headers,
                                  json={"body_markdown": "Updated"})

    assert response.status_code == 200
    assert response.json()["telegram_pending_count"] == 1
    assert sync_calls == [1]
    await db.refresh(broadcast)
    assert broadcast.revision == 2
    news = await client.get(f"/api/information/news/{broadcast.id}")
    assert news.json()["body_markdown"] == "Updated"
    assert news.json()["edited_at"] is not None

    unchanged = await client.patch(f"/api/admin/broadcasts/{broadcast.id}", headers=headers,
                                   json={"body_markdown": "Updated"})
    assert unchanged.status_code == 200
    assert sync_calls == [1]


@pytest.mark.parametrize(("payload", "code"), [
    ({"scheduled_at": "2099-01-01T00:00:00+00:00"}, "broadcast_field_locked"),
    ({"silent": True}, "broadcast_field_locked"),
    ({"target_category": "active"}, "broadcast_field_locked"),
    ({"media_asset_id": "MEDIA"}, "broadcast_media_presence_locked"),
])
async def test_sent_broadcast_rejects_locked_changes(client, db, make_user, cabinet_auth, monkeypatch, payload, code):
    headers = await _admin_headers(make_user, cabinet_auth, monkeypatch)
    media = await _media(db)
    broadcast = await _broadcast(db)
    if payload.get("media_asset_id") == "MEDIA":
        payload = {"media_asset_id": media.id}

    response = await client.patch(f"/api/admin/broadcasts/{broadcast.id}", headers=headers, json=payload)

    assert response.status_code == 409
    assert response.json()["detail"] == code


async def test_sent_media_broadcast_can_swap_media_but_not_drop_it(
    client, db, make_user, cabinet_auth, monkeypatch, sync_calls,
):
    headers = await _admin_headers(make_user, cabinet_auth, monkeypatch)
    old_media = await _media(db)
    new_media = await _media(db, "gif")
    broadcast = await _broadcast(db, media_asset_id=old_media.id)
    broadcast_id, old_media_id, new_media_id = broadcast.id, old_media.id, new_media.id

    dropped = await client.patch(f"/api/admin/broadcasts/{broadcast_id}", headers=headers,
                                 json={"media_asset_id": None})
    swapped = await client.patch(f"/api/admin/broadcasts/{broadcast_id}", headers=headers,
                                 json={"media_asset_id": new_media_id})

    assert dropped.status_code == 409
    assert swapped.status_code == 200
    assert swapped.json()["media_asset_id"] == new_media_id
    assert await db.get(MediaAsset, old_media_id) is None


async def test_sending_broadcast_cannot_be_edited_or_deleted(client, db, make_user, cabinet_auth, monkeypatch):
    headers = await _admin_headers(make_user, cabinet_auth, monkeypatch)
    broadcast_id = (await _broadcast(db, status="sending", sent_at=None)).id

    patched = await client.patch(f"/api/admin/broadcasts/{broadcast_id}", headers=headers, json={"body_markdown": "x"})
    deleted = await client.delete(f"/api/admin/broadcasts/{broadcast_id}", headers=headers)

    assert patched.status_code == deleted.status_code == 409
    assert patched.json()["detail"] == deleted.json()["detail"] == "broadcast_not_editable"


async def test_admin_closes_interrupted_broadcast_and_keeps_deliveries(
    client, db, make_user, cabinet_auth, monkeypatch, sync_calls,
):
    headers = await _admin_headers(make_user, cabinet_auth, monkeypatch)
    broadcast = await _broadcast(db, status="sending", sent_at=None)
    broadcast_id = broadcast.id
    delivery_id = (await _delivery(db, broadcast, 1)).id
    url = f"/api/admin/broadcasts/{broadcast_id}/close-interrupted"

    async def unexpected_send(*args, **kwargs):
        pytest.fail("An interrupted broadcast must not be dispatched again")

    monkeypatch.setattr("app.services.broadcast.dispatch_broadcast", unexpected_send)
    try:
        async with worker_lock.singleton_lock(f"broadcast:{broadcast_id}") as acquired:
            assert acquired
            active = await client.post(url, headers=headers)
        assert active.status_code == 409
        assert active.json()["detail"] == "broadcast_dispatch_active"

        closed = await client.post(url, headers=headers)
        assert closed.status_code == 200, closed.text
        assert closed.json()["status"] == "failed"
        assert closed.json()["sent_count"] == 1
        await dispatch_claimed_broadcast(db, broadcast_id)
        assert await db.get(BroadcastDelivery, delivery_id) is not None

        edited = await client.patch(
            f"/api/admin/broadcasts/{broadcast_id}", headers=headers, json={"body_markdown": "Edited"},
        )
        assert edited.status_code == 200, edited.text
        assert sync_calls == [1]
    finally:
        await worker_lock.close_pool()


async def test_deleting_sent_broadcast_hides_it_and_removes_notifications(
    client, db, make_user, cabinet_auth, monkeypatch, sync_calls,
):
    headers = await _admin_headers(make_user, cabinet_auth, monkeypatch)
    user = await make_user(telegram_id=1)
    broadcast = await _broadcast(db)
    await _delivery(db, broadcast, 1)
    db.add(Notification(user_id=user.id, type="broadcast", broadcast_id=broadcast.id))
    await db.commit()

    response = await client.delete(f"/api/admin/broadcasts/{broadcast.id}", headers=headers)

    assert response.status_code == 204
    assert sync_calls == [1]
    assert (await client.get(f"/api/information/news/{broadcast.id}")).status_code == 404
    assert (await client.get("/api/information/news")).json() == []
    assert await db.scalar(select(func.count()).select_from(Notification)) == 0
    listed = (await client.get("/api/admin/broadcasts", headers=headers)).json()
    assert listed[0]["deleted_at"] is not None and listed[0]["telegram_pending_count"] == 1
    broadcast_id = broadcast.id
    assert (await client.patch(f"/api/admin/broadcasts/{broadcast_id}", headers=headers,
                               json={"body_markdown": "x"})).status_code == 409
    assert (await client.delete(f"/api/admin/broadcasts/{broadcast_id}", headers=headers)).status_code == 204


async def test_deleting_sent_broadcast_without_deliveries_removes_it_at_once(
    client, db, make_user, cabinet_auth, monkeypatch, sync_calls,
):
    headers = await _admin_headers(make_user, cabinet_auth, monkeypatch)
    broadcast = await _broadcast(db)

    response = await client.delete(f"/api/admin/broadcasts/{broadcast.id}", headers=headers)

    assert response.status_code == 204
    assert sync_calls == []
    db.expire_all()
    assert await db.get(Broadcast, broadcast.id) is None


# ─── Telegram sync ──────────────────────────────────────────────────────────


async def test_sync_edits_text_caption_and_media(db, telegram):
    calls, outcomes = telegram
    old_media = await _media(db)
    new_media = await _media(db, "video")
    text_broadcast = await _broadcast(db, body_markdown="**Text**", revision=2)
    media_broadcast = await _broadcast(db, body_markdown="Caption", media_asset_id=old_media.id, revision=2)
    swapped_broadcast = await _broadcast(db, body_markdown="Swap", media_asset_id=new_media.id, revision=2)
    await _delivery(db, text_broadcast, 1)
    await _delivery(db, media_broadcast, 2, media_asset_id=old_media.id)
    first = await _delivery(db, swapped_broadcast, 3, media_asset_id=old_media.id)
    second = await _delivery(db, swapped_broadcast, 4, media_asset_id=old_media.id)
    for delivery in await db.scalars(select(BroadcastDelivery)):
        delivery.revision = 1
    await db.commit()
    outcomes["edit_media"] = MessageResult("ok", file_id="file-1")

    await sync_broadcast_deliveries(db)

    by_name = [(name, args) for name, args, _ in calls]
    assert by_name[0] == ("edit_text", (1, 10, "<b>Text</b>"))
    assert by_name[1] == ("edit_caption", (2, 20, "Caption"))
    assert calls[2][0] == "edit_media" and calls[2][2]["data"] == b"bytes"
    assert calls[3][0] == "edit_media" and calls[3][2]["file_id"] == "file-1"
    db.expire_all()
    deliveries = (await db.scalars(select(BroadcastDelivery).order_by(BroadcastDelivery.id))).all()
    assert all(d.revision == 2 for d in deliveries)
    assert (await db.get(BroadcastDelivery, first.id)).media_asset_id == new_media.id
    assert (await db.get(BroadcastDelivery, second.id)).media_asset_id == new_media.id

    calls.clear()
    await sync_broadcast_deliveries(db)
    assert calls == []


async def test_sync_deletes_recent_messages_and_replaces_old_ones(db, telegram):
    calls, outcomes = telegram
    media = await _media(db)
    broadcast = await _broadcast(db, media_asset_id=media.id, deleted_at=datetime.now(timezone.utc))
    text_broadcast = await _broadcast(db, deleted_at=datetime.now(timezone.utc))
    await _delivery(db, broadcast, 1, media_asset_id=media.id)
    await _delivery(db, broadcast, 2, age=timedelta(days=3), media_asset_id=media.id)
    await _delivery(db, text_broadcast, 3)
    outcomes["delete_message"] = lambda args, kwargs: (
        MessageResult("not_deletable") if args[0] == 3 else MessageResult("ok")
    )

    await sync_broadcast_deliveries(db)

    assert [(name, args) for name, args, _ in calls] == [
        ("delete_message", (1, 10)),
        ("edit_caption", (2, 20, DELETED_PLACEHOLDER)),
        ("delete_message", (3, 30)),
        ("edit_text", (3, 30, DELETED_PLACEHOLDER)),
    ]
    db.expire_all()
    assert await db.scalar(select(func.count()).select_from(BroadcastDelivery)) == 0
    assert await db.scalar(select(func.count()).select_from(Broadcast)) == 0
    assert await db.get(MediaAsset, media.id) is None


async def test_sync_pauses_on_telegram_outage_and_resumes(db, telegram):
    calls, outcomes = telegram
    broadcast = await _broadcast(db, revision=2)
    await _delivery(db, broadcast, 1)
    await _delivery(db, broadcast, 2)
    for delivery in await db.scalars(select(BroadcastDelivery)):
        delivery.revision = 1
    await db.commit()
    outcomes["edit_text"] = MessageResult("retry", detail="ConnectError")

    await sync_broadcast_deliveries(db)

    assert len(calls) == 1
    db.expire_all()
    assert all(d.revision == 1 for d in await db.scalars(select(BroadcastDelivery)))

    outcomes["edit_text"] = MessageResult("gone", detail="Forbidden: bot was blocked by the user")
    await sync_broadcast_deliveries(db)
    db.expire_all()
    assert all(d.revision == 2 for d in await db.scalars(select(BroadcastDelivery)))


# ─── Telegram error classification ──────────────────────────────────────────


@pytest.mark.parametrize(("status_code", "body", "outcome"), [
    (200, {"ok": True, "result": {"message_id": 5, "photo": [{"file_id": "a"}, {"file_id": "b"}]}}, "ok"),
    (400, {"ok": False, "description": "Bad Request: message is not modified: specified new message content"}, "ok"),
    (400, {"ok": False, "description": "Bad Request: message can't be deleted for everyone"}, "not_deletable"),
    (400, {"ok": False, "description": "Bad Request: message to delete not found"}, "gone"),
    (403, {"ok": False, "description": "Forbidden: bot was blocked by the user"}, "gone"),
    (429, {"ok": False, "description": "Too Many Requests", "parameters": {"retry_after": 3}}, "retry"),
    (502, {}, "retry"),
    (400, {"ok": False, "description": "Bad Request: message caption is too long"}, "failed"),
])
def test_telegram_errors_are_classified(status_code, body, outcome):
    result = _classify(status_code, body, "")
    assert result.outcome == outcome
    if status_code == 200:
        assert (result.message_id, result.file_id) == (5, "b")
    if status_code == 429:
        assert result.retry_after == 3.0


async def test_rate_limit_retry_waits_and_retries(monkeypatch):
    results = [MessageResult("retry", retry_after=0.0), MessageResult("ok", message_id=1)]
    sleeps = []

    async def _sleep(seconds):
        sleeps.append(seconds)

    monkeypatch.setattr("app.services.telegram_user_messages.asyncio.sleep", _sleep)

    async def _call():
        return results.pop(0)

    result = await telegram_user_messages.with_rate_limit_retry(_call)

    assert result.outcome == "ok" and sleeps == [0.0]
