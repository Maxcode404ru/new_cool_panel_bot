from datetime import datetime, timedelta, timezone

from app.config import settings
from app.models import User
from app.schemas.user import UserCreate
from app.services import ban, user_service
from app.services.user_service import CannotBanOwner


async def test_ban_user_sets_fields_and_persistent_record(db, make_user):
    user = await make_user(telegram_id=920000001)
    until = datetime.now(timezone.utc) + timedelta(days=1)

    await user_service.ban_user(db, user, reason="spam", until=until)

    assert user.is_banned is True
    assert user.ban_reason == "spam"
    assert user.ban_until == until

    entry = await ban.get_active_ban(db, 920000001)
    assert entry is not None
    assert entry.reason == "spam"


async def test_unban_clears_user_and_persistent_record(db, make_user):
    user = await make_user(telegram_id=920000002)
    await user_service.ban_user(db, user, reason="spam")

    await user_service.unban_user(db, user)

    assert user.is_banned is False
    assert user.ban_reason is None
    assert user.ban_until is None
    assert await ban.get_active_ban(db, 920000002) is None


async def test_cannot_ban_owner(db, make_user, monkeypatch):
    monkeypatch.setattr(settings, "owner_id", "920000099")
    user = await make_user(telegram_id=920000099)

    try:
        await user_service.ban_user(db, user, reason="test")
        assert False, "expected CannotBanOwner"
    except CannotBanOwner:
        pass

    assert user.is_banned is False


async def test_expired_ban_treated_as_inactive_and_cleaned_up(db, make_user):
    user = await make_user(telegram_id=920000003)
    past = datetime.now(timezone.utc) - timedelta(hours=1)
    await user_service.ban_user(db, user, reason="temp", until=past)

    entry = await ban.get_active_ban(db, 920000003)
    assert entry is None


async def test_refresh_ban_state_auto_unbans_when_expired(db, make_user):
    user = await make_user(telegram_id=920000004)
    past = datetime.now(timezone.utc) - timedelta(hours=1)
    await user_service.ban_user(db, user, reason="temp", until=past)

    still_banned = await user_service.refresh_ban_state(db, user)

    assert still_banned is False
    assert user.is_banned is False


async def test_ban_survives_user_deletion_and_reapplies_on_reregister(db, make_user):
    user = await make_user(telegram_id=920000005)
    await user_service.ban_user(db, user, reason="evader")

    await db.delete(user)
    await db.commit()

    new_user, is_new = await user_service.get_or_create_user(
        db, UserCreate(telegram_id=920000005, username="newaccount")
    )

    assert is_new is True
    assert new_user.is_banned is True
    assert new_user.ban_reason == "evader"


def test_ban_detail_string_encoding():
    plain = User(telegram_id=1, is_banned=True)
    assert user_service.ban_detail(plain) == "banned"

    with_reason = User(telegram_id=1, is_banned=True, ban_reason="spam & abuse")
    detail = user_service.ban_detail(with_reason)
    assert detail.startswith("banned:")
    assert "reason=spam" in detail
