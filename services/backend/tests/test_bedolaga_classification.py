from datetime import datetime, timezone

from app.services.bedolaga_migration.analyzer import (
    build_analysis_snapshot,
    classify_subscription,
    in_scope,
    passes_provider_filter,
    select_canonical_subscription,
    user_provider_categories,
)

_NOW = datetime(2026, 6, 1, tzinfo=timezone.utc)


def _sub(**overrides) -> dict:
    base = {
        "id": 1, "user_id": 1, "status": "active", "end_date": "2026-12-01T00:00:00",
        "tariff_id": 10, "autopay_enabled": False,
    }
    base.update(overrides)
    return base


def test_canonical_subscription_picks_max_end_date():
    older = _sub(id=1, end_date="2026-01-01T00:00:00")
    newer = _sub(id=2, end_date="2026-12-01T00:00:00")
    assert select_canonical_subscription([older, newer]) is newer


def test_canonical_subscription_tie_break_by_highest_id():
    a = _sub(id=5, end_date="2026-06-01T00:00:00")
    b = _sub(id=9, end_date="2026-06-01T00:00:00")
    assert select_canonical_subscription([a, b]) is b


def test_canonical_subscription_single_row():
    only = _sub(id=1)
    assert select_canonical_subscription([only]) is only


def test_canonical_subscription_empty_list():
    assert select_canonical_subscription([]) is None


def test_missing_end_date_is_a_conflict_not_expired():
    result = classify_subscription(_sub(end_date=None), _NOW)
    assert result.error_code == "canonical_subscription_missing_end_date"
    assert result.effective_active is False
    assert result.effective_expired is False


def test_effective_active_when_status_active_and_future_end_date():
    result = classify_subscription(_sub(status="active", end_date="2026-12-01T00:00:00"), _NOW)
    assert result.effective_active is True
    assert result.effective_expired is False
    assert result.warning_codes == []


def test_effective_expired_when_active_status_but_past_end_date_no_warning():
    result = classify_subscription(_sub(status="active", end_date="2025-01-01T00:00:00"), _NOW)
    assert result.effective_active is False
    assert result.effective_expired is True
    assert result.warning_codes == []


def test_status_end_date_conflict_warning_when_non_active_but_future_date():
    result = classify_subscription(_sub(status="expired", end_date="2026-12-01T00:00:00"), _NOW)
    assert result.effective_active is False
    assert result.effective_expired is True
    assert result.warning_codes == ["status_end_date_conflict"]


def test_scope_all_always_true():
    assert in_scope("ALL", has_subscription=False, classification=None) is True


def test_scope_ever_subscribed_requires_subscription():
    assert in_scope("EVER_SUBSCRIBED", has_subscription=True, classification=None) is True
    assert in_scope("EVER_SUBSCRIBED", has_subscription=False, classification=None) is False


def test_scope_active_only_requires_effective_active():
    active = classify_subscription(_sub(status="active", end_date="2026-12-01T00:00:00"), _NOW)
    expired = classify_subscription(_sub(status="expired", end_date="2025-01-01T00:00:00"), _NOW)
    assert in_scope("ACTIVE_ONLY", has_subscription=True, classification=active) is True
    assert in_scope("ACTIVE_ONLY", has_subscription=True, classification=expired) is False


def test_provider_categories_multiple():
    user = {"telegram_id": 1, "google_id": None, "yandex_id": "2", "discord_id": None}
    assert set(user_provider_categories(user)) == {"telegram", "yandex"}


def test_provider_categories_other_unknown_when_none():
    user = {"telegram_id": None, "google_id": None, "yandex_id": None, "discord_id": None}
    assert user_provider_categories(user) == ["other_unknown"]


def test_provider_filter_user_in_scope_if_any_category_enabled():
    user = {"telegram_id": 1, "google_id": None, "yandex_id": "2", "discord_id": None}
    filter_ = {"telegram": False, "yandex": True}
    assert passes_provider_filter(user, filter_) is True


def test_provider_filter_excludes_when_all_their_categories_are_off():
    user = {"telegram_id": 1, "google_id": None, "yandex_id": None, "discord_id": None}
    filter_ = {"telegram": False}
    assert passes_provider_filter(user, filter_) is False


def test_analysis_snapshot_separates_raw_from_effective_counts():
    users = [
        {"id": 1, "telegram_id": 111, "google_id": None, "yandex_id": None, "discord_id": None, "status": "active", "referred_by_id": None},
        {"id": 2, "telegram_id": None, "google_id": None, "yandex_id": None, "discord_id": "999", "status": "active", "referred_by_id": 1},
    ]
    subscriptions = [
        _sub(user_id=1, status="active", end_date="2025-01-01T00:00:00", tariff_id=None, autopay_enabled=True),
        _sub(user_id=2, status="active", end_date="2026-12-01T00:00:00", tariff_id=10),
    ]
    snapshot = build_analysis_snapshot(users, subscriptions, _NOW)

    assert snapshot["raw_subscription_status_counts"] == {"active": 2}
    assert snapshot["effective_active_count"] == 1
    assert snapshot["effective_expired_count"] == 1
    assert snapshot["active_status_but_already_past_end_date"] == 1
    assert snapshot["null_tariff_count"] == 1
    assert snapshot["autopay_enabled_count"] == 1
    assert snapshot["no_telegram_id_count"] == 1
    assert snapshot["referred_by_set_count"] == 1
    assert snapshot["provider_counts"]["telegram"] == 1
    assert snapshot["provider_counts"]["discord"] == 1
