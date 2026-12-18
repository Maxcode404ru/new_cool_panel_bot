from app.services.external_auth.state import consume_state, create_state, validate_return_path


def test_relative_path_is_accepted():
    assert validate_return_path("/cabinet/integrations") == "/cabinet/integrations"


def test_none_and_empty_are_accepted_as_no_redirect():
    assert validate_return_path(None) is None
    assert validate_return_path("") is None


def test_absolute_external_url_is_rejected():
    assert validate_return_path("https://evil.example.com/phish") is None


def test_protocol_relative_url_is_rejected():
    assert validate_return_path("//evil.example.com/phish") is None


def test_path_not_starting_with_slash_is_rejected():
    assert validate_return_path("cabinet/integrations") is None


async def test_state_row_persists_only_the_validated_path(db):
    raw_state = await create_state(
        db, provider="google", mode="login", ttl_seconds=600,
        return_path="https://evil.example.com/phish",
    )
    row = await consume_state(db, raw_state, "google")
    assert row is not None
    assert row.return_path is None


async def test_state_can_never_be_consumed_twice(db):
    raw_state = await create_state(db, provider="discord", mode="login", ttl_seconds=600)
    first = await consume_state(db, raw_state, "discord")
    assert first is not None
    second = await consume_state(db, raw_state, "discord")
    assert second is None


async def test_state_consumption_checks_provider_match(db):
    raw_state = await create_state(db, provider="google", mode="login", ttl_seconds=600)
    wrong_provider = await consume_state(db, raw_state, "discord")
    assert wrong_provider is None
    still_valid = await consume_state(db, raw_state, "google")
    assert still_valid is not None


async def test_unknown_state_is_rejected(db):
    assert await consume_state(db, "not-a-real-state", "google") is None
