from sqlalchemy import func, select

from app.models import Notification, TelegramCommunityDiscountSettings
from app.services import community_discount, sse, user_notify

CHAT_ID = "-1001234567890"


async def _notify(db, user, notification_type: str, *, read: bool = False) -> Notification:
    notification = Notification(user_id=user.id, type=notification_type, read=read)
    db.add(notification)
    await db.commit()
    return notification


async def test_community_notifications_are_hidden_from_cabinet(db, client, make_user, cabinet_auth):
    user = await make_user(telegram_id=907001)
    for _ in range(25):
        await _notify(db, user, "community_discount")
    visible = await _notify(db, user, "broadcast")

    response = await client.get("/api/me/notifications", headers=cabinet_auth(user))

    assert response.status_code == 200, response.text
    body = response.json()
    assert [item["id"] for item in body["items"]] == [visible.id]
    assert body["unread_count"] == 1

    read_all = await client.post("/api/me/notifications/read-all", headers=cabinet_auth(user))
    assert read_all.json()["unread_count"] == 0
    await client.delete("/api/me/notifications", headers=cabinet_auth(user))
    stored = await db.scalar(
        select(func.count()).select_from(Notification).where(Notification.type == "community_discount")
    )
    assert stored == 25


async def test_unread_count_covers_full_visible_set(db, make_user):
    user = await make_user(telegram_id=907002)
    for _ in range(23):
        await _notify(db, user, "broadcast")
    await _notify(db, user, "community_discount")

    assert await user_notify.count_unread_notifications(db, user.id) == 23


async def test_hidden_notification_type_is_not_streamed(db, make_user, monkeypatch):
    user = await make_user(telegram_id=907003)
    published = []
    monkeypatch.setattr(sse, "publish_to_user", lambda *args: published.append(args))

    await user_notify.push_notification(db, user, "community_discount", message="hidden")
    await user_notify.push_notification(db, user, "broadcast", message="shown")

    assert [args[2]["type"] for args in published] == ["broadcast"]
    assert published[0][2]["unread_count"] == 1


async def test_membership_change_sends_no_notification(db, make_user, monkeypatch):
    user = await make_user(telegram_id=907004)
    db.add(TelegramCommunityDiscountSettings(
        id=1, enabled=True, chat_id=CHAT_ID, discount_percent=10, plan_ids=[1],
    ))
    await db.commit()
    sent = []

    async def _send(*args, **kwargs):
        sent.append(args)

    monkeypatch.setattr("app.services.telegram_notify.send_to_user", _send)

    joined = await community_discount.apply_membership_update(user.telegram_id, CHAT_ID, True, 10)
    left = await community_discount.apply_membership_update(user.telegram_id, CHAT_ID, False, 11)

    assert joined.is_member is True and left.is_member is False
    assert sent == []
    assert await db.scalar(select(func.count()).select_from(Notification)) == 0


async def test_cabinet_community_check_route_is_removed(client, make_user, cabinet_auth):
    user = await make_user(telegram_id=907005)

    response = await client.post("/api/me/promo/telegram-community/check", headers=cabinet_auth(user))

    assert response.status_code in (404, 405)
