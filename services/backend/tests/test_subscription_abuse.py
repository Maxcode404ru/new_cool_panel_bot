from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.config import settings
from app.models import Plan, RemnawaveUserIp, SubscriptionAbuseAlert, User
from app.services import remnawave, subscription_abuse


def now():
    return datetime(2026, 10, 9, 12, tzinfo=timezone.utc)


def _plan(limit=3):
    return Plan(
        name="pro", name_ru="Pro", name_en="Pro", price=Decimal("100.00"), duration_days=30,
        plan_type="periodic", device_limit_default=limit, traffic_reset_mode="billing_cycle_monthly",
    )


async def _ips(db, remnawave_id, count, last_seen=None):
    for index in range(count):
        db.add(RemnawaveUserIp(
            remnawave_user_id=remnawave_id,
            ip=f"198.51.100.{index + 1}",
            last_seen=last_seen or now(),
        ))
    await db.commit()


@pytest.fixture
def delivered(monkeypatch):
    calls = []

    async def _notify(**kwargs):
        calls.append(kwargs)
        return True

    monkeypatch.setattr(subscription_abuse.notify, "notify_subscription_abuse", _notify)
    return calls


async def test_multi_ip_user_creates_one_open_alert_and_one_notification(db, make_user, delivered):
    db.add(_plan(3))
    await db.commit()
    user = await make_user(
        telegram_id=830000001, remnawave_numeric_id=9301, first_name="Abuse",
        subscription_status="active", subscription_expires_at=now() + timedelta(days=30),
        current_plan_name="pro",
    )
    await _ips(db, 9301, 5)

    assert await subscription_abuse.check_subscription_abuse(db, now()) == (1, 0, 1)
    row = (await db.execute(SubscriptionAbuseAlert.__table__.select())).one()
    assert row.ip_count == 5 and row.device_limit == 3 and row.status == "open"
    assert len(delivered) == 1
    assert delivered[0]["alert_id"] == row.id

    assert await subscription_abuse.check_subscription_abuse(db, now() + timedelta(hours=1)) == (0, 0, 0)
    assert len(delivered) == 1


async def test_failed_notification_is_retried_and_not_marked_notified(db, make_user, monkeypatch):
    db.add(_plan(3))
    await db.commit()
    await make_user(
        telegram_id=830000005, remnawave_numeric_id=9305, subscription_status="active",
        subscription_expires_at=now() + timedelta(days=30), current_plan_name="pro",
    )
    await _ips(db, 9305, 5)

    responses = [False, True]
    calls = []

    async def _notify(**kwargs):
        calls.append(kwargs)
        return responses.pop(0)

    monkeypatch.setattr(subscription_abuse.notify, "notify_subscription_abuse", _notify)

    assert await subscription_abuse.check_subscription_abuse(db, now()) == (1, 0, 0)
    alert = await db.scalar(select(SubscriptionAbuseAlert))
    assert alert.notified_at is None

    assert await subscription_abuse.check_subscription_abuse(db, now() + timedelta(hours=1)) == (0, 0, 1)
    await db.refresh(alert)
    assert alert.notified_at is not None
    assert len(calls) == 2


async def test_ip_count_within_limit_resolves_the_open_alert(db, make_user, delivered):
    db.add(_plan(10))
    await db.commit()
    user = await make_user(
        telegram_id=830000002, remnawave_numeric_id=9302, subscription_status="active",
        subscription_expires_at=now() + timedelta(days=30), current_plan_name="pro",
    )
    db.add(SubscriptionAbuseAlert(
        user_id=user.id, detected_at=now() - timedelta(hours=1), ip_count=20, device_limit=10,
        status="open",
    ))
    await db.commit()
    await _ips(db, 9302, 2)

    assert await subscription_abuse.check_subscription_abuse(db, now()) == (0, 1, 0)
    alert = await db.scalar(select(SubscriptionAbuseAlert))
    assert alert.status == "resolved" and alert.resolved_at == now()


async def test_old_ips_outside_the_window_are_not_counted(db, make_user, delivered):
    db.add(_plan(3))
    await db.commit()
    await make_user(
        telegram_id=830000003, remnawave_numeric_id=9303, subscription_status="active",
        subscription_expires_at=now() + timedelta(days=30), current_plan_name="pro",
    )
    await _ips(db, 9303, 8, last_seen=now() - timedelta(hours=4))

    assert await subscription_abuse.check_subscription_abuse(db, now()) == (0, 0, 0)


async def test_ban_action_blocks_the_user_and_closes_the_alert(db, make_user, delivered, monkeypatch):
    db.add(_plan(3))
    await db.commit()
    user = await make_user(
        telegram_id=830000004, remnawave_numeric_id=9304, subscription_status="active",
        subscription_expires_at=now() + timedelta(days=30), current_plan_name="pro",
    )
    await _ips(db, 9304, 5)
    await subscription_abuse.check_subscription_abuse(db, now())
    alert = await db.scalar(select(SubscriptionAbuseAlert))
    calls = []

    async def _update_user(**kwargs):
        calls.append(kwargs)
        return {"id": kwargs["remnawave_id"]}

    monkeypatch.setattr("app.services.user.moderation.remnawave.update_user", _update_user)
    result = await subscription_abuse.apply_alert_action(db, alert.id, "ban", actor_telegram_id=1)

    await db.refresh(user)
    assert user.is_banned is True
    assert result.status == "blocked" and result.action == "ban"
    assert calls == [{"remnawave_id": 9304, "status": "DISABLED", "active_internal_squads": []}]


async def test_reissue_action_replaces_the_link_and_clears_cached_ips(db, make_user, delivered, monkeypatch):
    db.add(_plan(3))
    await db.commit()
    user = await make_user(
        telegram_id=830000005, remnawave_numeric_id=9305, subscription_status="active",
        subscription_expires_at=now() + timedelta(days=30), current_plan_name="pro",
        subscription_url="https://old.example/sub",
    )
    await _ips(db, 9305, 5)
    await subscription_abuse.check_subscription_abuse(db, now())
    alert = await db.scalar(select(SubscriptionAbuseAlert))

    async def _revoke(remnawave_id):
        return {
            "id": remnawave_id,
            "shortUuid": "new-short-key",
            "subscriptionUrl": "https://new.example/sub",
            "vlessUuid": "55555555-5555-4555-8555-555555555555",
            "trojanPassword": "new-trojan",
            "ssPassword": "new-ss",
        }

    monkeypatch.setattr(subscription_abuse.remnawave, "revoke_subscription", _revoke)
    result = await subscription_abuse.apply_alert_action(db, alert.id, "reissue", actor_telegram_id=1)

    await db.refresh(user)
    assert result.status == "reissued"
    assert user.subscription_url == "https://new.example/sub"
    assert user.remnawave_short_uuid == "new-short-key"
    assert user.remnawave_profile_snapshot["short_uuid"] == "new-short-key"
    assert user.remnawave_profile_snapshot["vless_uuid"] == "55555555-5555-4555-8555-555555555555"
    assert (await db.execute(RemnawaveUserIp.__table__.select())).all() == []


async def test_dismiss_action_does_not_touch_the_user(db, make_user, delivered):
    db.add(_plan(3))
    await db.commit()
    user = await make_user(
        telegram_id=830000006, remnawave_numeric_id=9306, subscription_status="active",
        subscription_expires_at=now() + timedelta(days=30), current_plan_name="pro",
    )
    await _ips(db, 9306, 5)
    await subscription_abuse.check_subscription_abuse(db, now())
    alert = await db.scalar(select(SubscriptionAbuseAlert))

    result = await subscription_abuse.apply_alert_action(db, alert.id, "dismiss", actor_telegram_id=1)

    await db.refresh(user)
    assert result.status == "dismissed"
    assert user.is_banned is False


async def test_closed_alert_cannot_be_actioned_twice(db, make_user, delivered):
    db.add(_plan(3))
    await db.commit()
    user = await make_user(
        telegram_id=830000007, remnawave_numeric_id=9307, subscription_status="active",
        subscription_expires_at=now() + timedelta(days=30), current_plan_name="pro",
    )
    alert = SubscriptionAbuseAlert(
        user_id=user.id, detected_at=now(), ip_count=5, device_limit=3, status="dismissed",
    )
    db.add(alert)
    await db.commit()

    with pytest.raises(ValueError, match="abuse_alert_not_open"):
        await subscription_abuse.apply_alert_action(db, alert.id, "dismiss")


async def test_admin_list_filters_and_paginates_alerts(
    client, db, make_user, cabinet_auth, monkeypatch
):
    admin = await make_user(telegram_id=830000008)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    users = [await make_user(telegram_id=830000009 + index) for index in range(3)]
    db.add_all([
        SubscriptionAbuseAlert(
            user_id=users[0].id, detected_at=now(), ip_count=5, device_limit=3, status="open",
        ),
        SubscriptionAbuseAlert(
            user_id=users[1].id, detected_at=now() + timedelta(minutes=1),
            ip_count=6, device_limit=3, status="open",
        ),
        SubscriptionAbuseAlert(
            user_id=users[2].id, detected_at=now(), ip_count=5, device_limit=3, status="dismissed",
        ),
    ])
    await db.commit()

    unauthenticated = await client.get(
        "/api/admin/subscription-abuse?status_filter=open&page=2&page_size=1"
    )
    response = await client.get(
        "/api/admin/subscription-abuse?status_filter=open&page=2&page_size=1",
        headers=cabinet_auth(admin),
    )

    assert unauthenticated.status_code == 401
    assert response.status_code == 200
    assert response.json()["total"] == 2
    assert response.json()["page"] == 2
    assert response.json()["page_size"] == 1
    assert [item["user_id"] for item in response.json()["items"]] == [users[0].id]


async def test_admin_action_records_authenticated_operator(
    client, db, make_user, cabinet_auth, monkeypatch
):
    admin = await make_user(telegram_id=830000012)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    target = await make_user(telegram_id=830000013)
    alert = SubscriptionAbuseAlert(
        user_id=target.id, detected_at=now(), ip_count=5, device_limit=3, status="open",
    )
    db.add(alert)
    await db.commit()

    response = await client.post(
        f"/api/admin/subscription-abuse/{alert.id}/action",
        json={"action": "dismiss"},
        headers=cabinet_auth(admin),
    )

    assert response.status_code == 200
    await db.refresh(alert)
    assert alert.status == "dismissed"
    assert alert.action_by_telegram_id == admin.telegram_id


async def test_bot_action_validates_owner_and_closed_alerts(
    client, db, make_user, internal_auth, monkeypatch
):
    owner = await make_user(telegram_id=830000014)
    non_owner = await make_user(telegram_id=830000015)
    target = await make_user(telegram_id=830000016)
    monkeypatch.setattr(settings, "owner_id", str(owner.telegram_id))
    open_alert = SubscriptionAbuseAlert(
        user_id=target.id, detected_at=now(), ip_count=5, device_limit=3, status="open",
    )
    closed_alert = SubscriptionAbuseAlert(
        user_id=target.id, detected_at=now(), ip_count=5, device_limit=3, status="dismissed",
    )
    db.add_all([open_alert, closed_alert])
    await db.commit()

    missing_key = await client.post(
        f"/api/users/abuse/{open_alert.id}/action",
        json={"actor_telegram_id": owner.telegram_id, "action": "dismiss"},
    )
    non_owner_response = await client.post(
        f"/api/users/abuse/{open_alert.id}/action",
        json={"actor_telegram_id": non_owner.telegram_id, "action": "dismiss"},
        headers=internal_auth,
    )
    invalid_action = await client.post(
        f"/api/users/abuse/{open_alert.id}/action",
        json={"actor_telegram_id": owner.telegram_id, "action": "ignore"},
        headers=internal_auth,
    )
    closed_action = await client.post(
        f"/api/users/abuse/{closed_alert.id}/action",
        json={"actor_telegram_id": owner.telegram_id, "action": "dismiss"},
        headers=internal_auth,
    )
    valid_action = await client.post(
        f"/api/users/abuse/{open_alert.id}/action",
        json={"actor_telegram_id": owner.telegram_id, "action": "dismiss"},
        headers=internal_auth,
    )

    assert missing_key.status_code == 403
    assert non_owner_response.status_code == 403
    assert invalid_action.status_code == 422
    assert closed_action.status_code == 409
    assert valid_action.status_code == 200
    await db.refresh(open_alert)
    assert open_alert.status == "dismissed"
    assert open_alert.action_by_telegram_id == owner.telegram_id
