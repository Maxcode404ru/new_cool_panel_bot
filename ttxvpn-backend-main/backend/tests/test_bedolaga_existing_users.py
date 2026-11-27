from app.services.bedolaga_migration.analyzer import match_existing_target_user
from app.services.user_service import link_external_login


def _source_user(**overrides) -> dict:
    base = {"telegram_id": None, "google_id": None, "yandex_id": None, "discord_id": None}
    base.update(overrides)
    return base


async def test_telegram_id_matches_directly(db, make_user):
    existing = await make_user(telegram_id=555000111)
    match = await match_existing_target_user(db, _source_user(telegram_id=555000111))
    assert match.target_user_id == existing.id
    assert match.matched_via == "telegram"
    assert match.conflicting_target_user_ids == []


async def test_no_match_returns_empty(db):
    match = await match_existing_target_user(db, _source_user(telegram_id=999999999))
    assert match.target_user_id is None
    assert match.conflicting_target_user_ids == []


async def test_unproven_provider_id_is_never_auto_matched_only_surfaced(db, make_user):
    existing = await make_user()
    await link_external_login(db, existing, "discord", "discord-subject-1")

    match = await match_existing_target_user(db, _source_user(discord_id="discord-subject-1"))

    assert match.target_user_id is None
    assert match.potential_legacy_provider == "discord"


async def test_no_conflict_when_only_one_distinct_target_matched_via_telegram(db, make_user):
    existing = await make_user(telegram_id=123123123)
    await link_external_login(db, existing, "google", "google-subject-1")

    match = await match_existing_target_user(db, _source_user(telegram_id=123123123, google_id="google-subject-1"))

    assert match.target_user_id == existing.id
    assert match.matched_via == "telegram"
    assert match.conflicting_target_user_ids == []
