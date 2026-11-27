import json

import pytest

from app.services.bedolaga_migration.parser import (
    BackupParseError,
    extract_short_uuid_key,
    extract_verified_email_provider,
    load_backup,
    normalize_provider_id,
)

_VALID_BACKUP = {
    "metadata": {"exported_at": "2026-01-01"},
    "data": {
        "tariffs": [
            {
                "id": 10, "name": "🚀 Pro", "is_active": True, "device_limit": 3,
                "traffic_limit_gb": 100, "period_prices": '{"360": 896900}',
                "allowed_squads": ["ignored"], "external_squad_uuid": "ignored",
            }
        ],
        "users": [
            {
                "id": 1, "telegram_id": 555000111, "google_id": None, "yandex_id": None,
                "discord_id": None, "status": "active", "auth_type": "telegram",
                "email": None, "email_verified": False, "email_verification_source": None,
                "balance_kopeks": 12345, "referred_by_id": None, "created_at": "2025-01-01T00:00:00",
                "password_hash": "should-never-be-read", "referral_code": "should-never-be-read",
            },
            {
                "id": 1195, "telegram_id": None, "google_id": None, "yandex_id": None,
                "discord_id": 72672444, "status": "active", "auth_type": "discord",
                "email": "vkvity101@gmail.com", "email_verified": True,
                "email_verification_source": "oauth_discord",
                "balance_kopeks": 0, "referred_by_id": None, "created_at": "2025-01-01T00:00:00",
            },
        ],
        "subscriptions": [
            {
                "id": 100, "user_id": 1, "status": "active", "is_trial": False,
                "start_date": "2025-01-01T00:00:00", "end_date": "2026-01-01T00:00:00",
                "device_limit": 3, "tariff_id": 10, "autopay_enabled": True,
                "autopay_period_days": None, "remnawave_short_uuid": "abc123",
                "subscription_url": "https://sub.example.com/get/abc123",
                "created_at": "2025-01-01T00:00:00", "traffic_used_gb": 999,
            }
        ],
        "payments": [{"irrelevant": "table"}],
    },
}


def _write_backup(tmp_path, payload) -> str:
    path = tmp_path / "backup.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return str(path)


def test_loads_only_whitelisted_fields(tmp_path):
    result = load_backup(_write_backup(tmp_path, _VALID_BACKUP))

    assert len(result["tariffs"]) == 1
    tariff = result["tariffs"][0]
    assert tariff["id"] == 10
    assert tariff["period_prices"] == {"360": 896900}
    assert "allowed_squads" not in tariff
    assert "external_squad_uuid" not in tariff

    assert len(result["users"]) == 2
    telegram_user = result["users"][0]
    assert "password_hash" not in telegram_user
    assert "referral_code" not in telegram_user

    assert len(result["subscriptions"]) == 1
    assert "traffic_used_gb" not in result["subscriptions"][0]
    assert "payments" not in result


def test_missing_data_key_is_rejected(tmp_path):
    with pytest.raises(BackupParseError) as exc_info:
        load_backup(_write_backup(tmp_path, {"metadata": {}}))
    assert exc_info.value.code == "missing_data_key"


def test_missing_required_table_is_rejected(tmp_path):
    payload = {"data": {"tariffs": [], "users": []}}
    with pytest.raises(BackupParseError):
        load_backup(_write_backup(tmp_path, payload))


def test_wrong_type_for_table_is_rejected(tmp_path):
    payload = {"data": {"tariffs": {}, "users": [], "subscriptions": []}}
    with pytest.raises(BackupParseError):
        load_backup(_write_backup(tmp_path, payload))


def test_invalid_json_is_rejected(tmp_path):
    path = tmp_path / "backup.json"
    path.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(BackupParseError) as exc_info:
        load_backup(str(path))
    assert exc_info.value.code == "invalid_json"


def test_empty_tables_are_valid(tmp_path):
    payload = {"data": {"tariffs": [], "users": [], "subscriptions": []}}
    result = load_backup(_write_backup(tmp_path, payload))
    assert result == {"tariffs": [], "users": [], "subscriptions": []}


def test_provider_id_normalized_to_string_regardless_of_source_type():
    assert normalize_provider_id("72672444") == "72672444"
    assert normalize_provider_id(72672444) == "72672444"
    assert normalize_provider_id(None) is None
    assert normalize_provider_id("") is None


def test_verified_email_binds_to_the_one_named_provider():
    user = {
        "email": "vkvity101@gmail.com", "email_verified": True,
        "email_verification_source": "oauth_discord", "discord_id": "72672444",
    }
    assert extract_verified_email_provider(user) == "discord"


def test_verified_email_mismatch_provider_has_no_id_is_not_trusted():
    user = {
        "email": "x@example.com", "email_verified": True,
        "email_verification_source": "oauth_discord", "discord_id": None,
    }
    assert extract_verified_email_provider(user) is None


def test_unverified_email_is_never_trusted_regardless_of_auth_type():
    user = {
        "email": "x@example.com", "email_verified": False,
        "email_verification_source": "oauth_discord", "discord_id": "72672444",
    }
    assert extract_verified_email_provider(user) is None


def test_unknown_verification_source_literal_is_not_guessed():
    user = {
        "email": "x@example.com", "email_verified": True,
        "email_verification_source": "some_future_provider", "discord_id": "1",
    }
    assert extract_verified_email_provider(user) is None


def test_short_uuid_prefers_explicit_field_over_url():
    subscription = {"remnawave_short_uuid": "explicit-key", "subscription_url": "https://x.com/get/url-derived"}
    assert extract_short_uuid_key(subscription) == "explicit-key"


def test_short_uuid_falls_back_to_url_last_segment():
    subscription = {"remnawave_short_uuid": None, "subscription_url": "https://sub.example.com/get/abc123/"}
    assert extract_short_uuid_key(subscription) == "abc123"


def test_short_uuid_none_when_neither_present():
    assert extract_short_uuid_key({"remnawave_short_uuid": None, "subscription_url": None}) is None
