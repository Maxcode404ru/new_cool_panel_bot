from datetime import datetime, timezone

from sqlalchemy import select

from app.models import Broadcast, BroadcastDelivery, Notification, Privilege
from app.services import broadcast as broadcast_service
from app.services.telegram_user_messages import MessageResult


async def _make_broadcast(db, **overrides) -> Broadcast:
    defaults = dict(
        body_markdown="**Hello** _world_", target_category="all", silent=False, status="sending",
    )
    defaults.update(overrides)
    b = Broadcast(**defaults)
    db.add(b)
    await db.commit()
    await db.refresh(b)
    return b


def test_markdown_to_telegram_html_basic():
    html = broadcast_service.markdown_to_telegram_html("**bold** and _italic_ and `code` and <script>")
    assert "<b>bold</b>" in html
    assert "<i>italic</i>" in html
    assert "<code>code</code>" in html
    assert "&lt;script&gt;" in html


async def test_dispatch_sends_to_all_and_creates_notifications(db, make_user, monkeypatch):
    sent = []

    async def fake_send(telegram_id, text, **kwargs):
        sent.append((telegram_id, kwargs.get("disable_notification", False)))
        return MessageResult("ok", message_id=100 + telegram_id)

    monkeypatch.setattr("app.services.telegram_user_messages.send_text", fake_send)

    u1 = await make_user(telegram_id=1, notifications_muted=False)
    u2 = await make_user(telegram_id=2, notifications_muted=True)

    b = await _make_broadcast(db)
    await broadcast_service.dispatch_broadcast(db, b)
    await db.refresh(b)

    assert b.status == "sent"
    assert b.total_recipients == 2
    assert b.sent_count == 2
    assert b.dnd_count == 1
    assert b.blocked_count == 0
    assert b.error_count == 0
    assert {t for t, _ in sent} == {1, 2}
    assert all(disabled is False for _, disabled in sent)

    notifications = (await db.execute(Notification.__table__.select())).fetchall()
    assert len(notifications) == 2
    assert all(n.type == "broadcast" and n.broadcast_id == b.id for n in notifications)

    deliveries = (await db.execute(select(BroadcastDelivery).order_by(BroadcastDelivery.chat_id))).scalars().all()
    assert [(d.chat_id, d.message_id, d.has_media, d.revision) for d in deliveries] == [
        (1, 101, False, 1), (2, 102, False, 1),
    ]


async def test_dispatch_skips_banned_users(db, make_user, monkeypatch):
    sent = []

    async def fake_send(telegram_id, text, **kwargs):
        sent.append(telegram_id)
        return MessageResult("ok", message_id=1)

    monkeypatch.setattr("app.services.telegram_user_messages.send_text", fake_send)

    allowed = await make_user(telegram_id=1)
    await make_user(telegram_id=2, is_banned=True)

    b = await _make_broadcast(db)
    await broadcast_service.dispatch_broadcast(db, b)
    await db.refresh(b)

    assert b.total_recipients == 1
    assert b.sent_count == 1
    assert sent == [1]
    notifications = (await db.execute(Notification.__table__.select())).fetchall()
    assert [n.user_id for n in notifications] == [allowed.id]


async def test_dispatch_silent_overrides_every_recipients_own_dnd_flag(db, make_user, monkeypatch):
    sent = []

    async def fake_send(telegram_id, text, **kwargs):
        sent.append(kwargs.get("disable_notification", False))
        return MessageResult("ok", message_id=1)

    monkeypatch.setattr("app.services.telegram_user_messages.send_text", fake_send)

    await make_user(telegram_id=1, notifications_muted=False)
    b = await _make_broadcast(db, silent=True)
    await broadcast_service.dispatch_broadcast(db, b)

    assert sent == [True]


async def test_dispatch_counts_blocked_bot_users_and_skips_sending(db, make_user, monkeypatch):
    calls = []

    async def fake_send(*a, **k):
        calls.append(1)
        return MessageResult("ok", message_id=1)

    monkeypatch.setattr("app.services.telegram_user_messages.send_text", fake_send)

    now = datetime.now(timezone.utc)
    await make_user(telegram_id=1, bot_blocked_at=now)

    b = await _make_broadcast(db)
    await broadcast_service.dispatch_broadcast(db, b)
    await db.refresh(b)

    assert b.blocked_count == 1
    assert b.sent_count == 0
    assert calls == []


async def test_dispatch_counts_send_errors(db, make_user, monkeypatch):
    async def failing_send(*a, **k):
        return MessageResult("failed", detail="Bad Request: chat not found")

    monkeypatch.setattr("app.services.telegram_user_messages.send_text", failing_send)

    await make_user(telegram_id=1)
    b = await _make_broadcast(db)
    await broadcast_service.dispatch_broadcast(db, b)
    await db.refresh(b)

    assert b.error_count == 1
    assert b.sent_count == 0
    assert (await db.execute(select(BroadcastDelivery))).scalars().all() == []


async def test_dispatch_targets_only_matching_privilege(db, make_user, monkeypatch):
    async def fake_send(*a, **k):
        return MessageResult("ok", message_id=1)

    monkeypatch.setattr("app.services.telegram_user_messages.send_text", fake_send)

    gold = Privilege(name="Gold", is_default=False)
    db.add(gold)
    await db.commit()
    await db.refresh(gold)

    gold_user = await make_user(telegram_id=1, privilege_id=gold.id)
    await make_user(telegram_id=2)

    b = await _make_broadcast(db, target_category="privilege", target_ref_id=gold.id)
    await broadcast_service.dispatch_broadcast(db, b)
    await db.refresh(b)

    assert b.total_recipients == 1
    notifications = (await db.execute(Notification.__table__.select())).fetchall()
    assert len(notifications) == 1
    assert notifications[0].user_id == gold_user.id
