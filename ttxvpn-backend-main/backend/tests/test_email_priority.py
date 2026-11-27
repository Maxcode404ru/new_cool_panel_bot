from app.models import LegacyProviderIdentity
from app.services.user_service import get_preferred_email, link_external_login


async def _link(db, user, provider, email):
    await link_external_login(db, user, provider, f"{provider}-subject-{user.id}", email=email, email_verified=True)


async def test_google_only(db, make_user):
    user = await make_user()
    await _link(db, user, "google", "g@example.com")
    assert await get_preferred_email(db, user) == ("g@example.com", "google")


async def test_yandex_only(db, make_user):
    user = await make_user()
    await _link(db, user, "yandex", "y@example.com")
    assert await get_preferred_email(db, user) == ("y@example.com", "yandex")


async def test_discord_only(db, make_user):
    user = await make_user()
    await _link(db, user, "discord", "d@example.com")
    assert await get_preferred_email(db, user) == ("d@example.com", "discord")


async def test_google_beats_yandex(db, make_user):
    user = await make_user()
    await _link(db, user, "google", "g@example.com")
    await _link(db, user, "yandex", "y@example.com")
    assert await get_preferred_email(db, user) == ("g@example.com", "google")


async def test_google_beats_discord(db, make_user):
    user = await make_user()
    await _link(db, user, "google", "g@example.com")
    await _link(db, user, "discord", "d@example.com")
    assert await get_preferred_email(db, user) == ("g@example.com", "google")


async def test_yandex_beats_discord(db, make_user):
    user = await make_user()
    await _link(db, user, "yandex", "y@example.com")
    await _link(db, user, "discord", "d@example.com")
    assert await get_preferred_email(db, user) == ("y@example.com", "yandex")


async def test_all_three_google_wins(db, make_user):
    user = await make_user()
    await _link(db, user, "google", "g@example.com")
    await _link(db, user, "yandex", "y@example.com")
    await _link(db, user, "discord", "d@example.com")
    assert await get_preferred_email(db, user) == ("g@example.com", "google")


async def test_none_connected_returns_null(db, make_user):
    user = await make_user()
    assert await get_preferred_email(db, user) == (None, None)


async def test_unverified_external_login_email_is_ignored(db, make_user):
    user = await make_user()
    await link_external_login(db, user, "google", "g-subj", email="g@example.com", email_verified=False)
    assert await get_preferred_email(db, user) == (None, None)


async def test_legacy_provider_identity_fallback_same_priority(db, make_user):
    user = await make_user()
    db.add(LegacyProviderIdentity(
        source="bedolaga", provider="discord", legacy_subject="legacy-1",
        user_id=user.id, email="legacy-discord@example.com", email_verified=True,
    ))
    await db.commit()
    assert await get_preferred_email(db, user) == ("legacy-discord@example.com", "discord")


async def test_real_external_login_beats_legacy_fallback(db, make_user):
    user = await make_user()
    db.add(LegacyProviderIdentity(
        source="bedolaga", provider="google", legacy_subject="legacy-1",
        user_id=user.id, email="legacy-google@example.com", email_verified=True,
    ))
    await db.commit()
    await _link(db, user, "yandex", "y@example.com")
    result = await get_preferred_email(db, user)
    assert result == ("y@example.com", "yandex")


async def test_unverified_legacy_identity_is_never_used(db, make_user):
    user = await make_user()
    db.add(LegacyProviderIdentity(
        source="bedolaga", provider="discord", legacy_subject="legacy-2",
        user_id=user.id, email="unverified@example.com", email_verified=False,
    ))
    await db.commit()
    assert await get_preferred_email(db, user) == (None, None)
