import json
from typing import Any
from urllib.parse import urlsplit

REQUIRED_TABLES = ("tariffs", "users", "subscriptions")

EMAIL_VERIFICATION_SOURCE_TO_PROVIDER = {
    "oauth_discord": "discord",
    "oauth_google": "google",
    "oauth_yandex": "yandex",
}


class BackupParseError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def load_backup(file_path: str) -> dict:
    with open(file_path, "r", encoding="utf-8") as f:
        try:
            raw = json.load(f)
        except json.JSONDecodeError as exc:
            raise BackupParseError("invalid_json") from exc

    if not isinstance(raw, dict):
        raise BackupParseError("invalid_top_level_shape")
    data = raw.get("data")
    if not isinstance(data, dict):
        raise BackupParseError("missing_data_key")
    for table in REQUIRED_TABLES:
        if not isinstance(data.get(table), list):
            raise BackupParseError(f"missing_or_invalid_table:{table}")

    return {
        "tariffs": [_extract_tariff(row) for row in data["tariffs"] if isinstance(row, dict)],
        "users": [_extract_user(row) for row in data["users"] if isinstance(row, dict)],
        "subscriptions": [_extract_subscription(row) for row in data["subscriptions"] if isinstance(row, dict)],
    }


def normalize_provider_id(value: Any) -> str | None:
    if value is None or value == "":
        return None
    return str(value)


def _extract_tariff(row: dict) -> dict:
    period_prices: dict[str, int] = {}
    raw_period_prices = row.get("period_prices")
    if isinstance(raw_period_prices, str) and raw_period_prices:
        try:
            parsed = json.loads(raw_period_prices)
        except (json.JSONDecodeError, TypeError):
            parsed = None
        if isinstance(parsed, dict):
            period_prices = parsed
    return {
        "id": row.get("id"),
        "name": row.get("name"),
        "is_active": bool(row.get("is_active")),
        "device_limit": row.get("device_limit"),
        "traffic_limit_gb": row.get("traffic_limit_gb"),
        "period_prices": period_prices,
    }


def _extract_user(row: dict) -> dict:
    return {
        "id": row.get("id"),
        "telegram_id": row.get("telegram_id"),
        "google_id": normalize_provider_id(row.get("google_id")),
        "yandex_id": normalize_provider_id(row.get("yandex_id")),
        "discord_id": normalize_provider_id(row.get("discord_id")),
        "status": row.get("status"),
        "auth_type": row.get("auth_type"),
        "email": row.get("email") or None,
        "email_verified": bool(row.get("email_verified")),
        "email_verification_source": row.get("email_verification_source"),
        "balance_kopeks": row.get("balance_kopeks") or 0,
        "referred_by_id": row.get("referred_by_id"),
        "created_at": row.get("created_at"),
    }


def _extract_subscription(row: dict) -> dict:
    return {
        "id": row.get("id"),
        "user_id": row.get("user_id"),
        "status": row.get("status"),
        "is_trial": bool(row.get("is_trial")),
        "start_date": row.get("start_date"),
        "end_date": row.get("end_date"),
        "device_limit": row.get("device_limit"),
        "tariff_id": row.get("tariff_id"),
        "autopay_enabled": None if row.get("autopay_enabled") is None else bool(row.get("autopay_enabled")),
        "autopay_period_days": row.get("autopay_period_days"),
        "remnawave_short_uuid": row.get("remnawave_short_uuid") or None,
        "subscription_url": row.get("subscription_url") or None,
        "created_at": row.get("created_at"),
    }


def extract_verified_email_provider(user: dict) -> str | None:
    if not user.get("email") or not user.get("email_verified"):
        return None
    provider = EMAIL_VERIFICATION_SOURCE_TO_PROVIDER.get(user.get("email_verification_source") or "")
    if provider is None:
        return None
    if not user.get(f"{provider}_id"):
        return None
    return provider


def extract_short_uuid_key(subscription: dict) -> str | None:
    short_uuid = subscription.get("remnawave_short_uuid")
    if short_uuid:
        return short_uuid
    url = subscription.get("subscription_url")
    if not url:
        return None
    path = urlsplit(url).path.rstrip("/")
    if not path:
        return None
    return path.rsplit("/", 1)[-1] or None
