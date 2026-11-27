from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ExternalLogin, User
from app.services.bedolaga_migration.parser import extract_verified_email_provider
from app.services.external_auth.providers import PROVEN_LEGACY_EQUIVALENCE_PROVIDERS

SUPPORTED_PROVIDER_FIELDS = ("google_id", "yandex_id", "discord_id")
CANONICAL_SUBSCRIPTION_MISSING_END_DATE = "canonical_subscription_missing_end_date"


def parse_iso_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except (ValueError, TypeError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def select_canonical_subscription(subscriptions_for_user: list[dict]) -> dict | None:
    if not subscriptions_for_user:
        return None
    if len(subscriptions_for_user) == 1:
        return subscriptions_for_user[0]

    def sort_key(sub: dict) -> tuple:
        parsed = parse_iso_datetime(sub.get("end_date"))
        return (parsed is not None, parsed or datetime.min.replace(tzinfo=timezone.utc), sub.get("id") or 0)

    return max(subscriptions_for_user, key=sort_key)


@dataclass
class SubscriptionClassification:
    effective_active: bool
    effective_expired: bool
    warning_codes: list[str] = field(default_factory=list)
    error_code: str | None = None


def classify_subscription(subscription: dict, migration_started_at: datetime) -> SubscriptionClassification:
    end_date = parse_iso_datetime(subscription.get("end_date"))
    if end_date is None:
        return SubscriptionClassification(
            effective_active=False, effective_expired=False,
            error_code=CANONICAL_SUBSCRIPTION_MISSING_END_DATE,
        )

    active_like = subscription.get("status") == "active"
    effective_active = active_like and end_date > migration_started_at
    effective_expired = not effective_active

    warnings = []
    if not active_like and end_date > migration_started_at:
        warnings.append("status_end_date_conflict")

    return SubscriptionClassification(effective_active=effective_active, effective_expired=effective_expired, warning_codes=warnings)


def in_scope(user_scope: str, has_subscription: bool, classification: SubscriptionClassification | None) -> bool:
    if user_scope == "ALL":
        return True
    if user_scope == "EVER_SUBSCRIBED":
        return has_subscription
    if user_scope == "ACTIVE_ONLY":
        return bool(classification and classification.effective_active)
    return False


def user_provider_categories(user: dict) -> list[str]:
    categories = []
    if user.get("telegram_id") is not None:
        categories.append("telegram")
    if user.get("google_id"):
        categories.append("google")
    if user.get("yandex_id"):
        categories.append("yandex")
    if user.get("discord_id"):
        categories.append("discord")
    if not categories:
        categories.append("other_unknown")
    return categories


def passes_provider_filter(user: dict, provider_filter: dict[str, bool]) -> bool:
    return any(provider_filter.get(category, True) for category in user_provider_categories(user))


def compute_item_scope(snapshot: dict, config: dict) -> bool:
    user_scope = config.get("user_scope") or "ALL"
    provider_filter = config.get("provider_filter") or {}
    sub = snapshot.get("source_subscription")
    has_subscription = sub is not None
    effective_active = bool(sub.get("effective_active")) if sub else False
    classification = SubscriptionClassification(
        effective_active=effective_active, effective_expired=not effective_active,
    ) if sub else None
    if not in_scope(user_scope, has_subscription, classification):
        return False
    return passes_provider_filter(snapshot, provider_filter)


def build_selection_preview(items: list[dict], config: dict) -> dict:
    selected = active = expired = never_subscribed = existing_users = new_users = 0
    provider_counts = {"telegram": 0, "google": 0, "yandex": 0, "discord": 0, "other_unknown": 0}
    source_status_counts: dict[str, int] = {}

    for item in items:
        if item["status"] == "conflict":
            continue
        snapshot = item["snapshot"]
        if not compute_item_scope(snapshot, config):
            continue
        selected += 1
        sub = snapshot.get("source_subscription")
        if sub is None:
            never_subscribed += 1
        elif sub.get("effective_active"):
            active += 1
        else:
            expired += 1
        if item.get("target_user_id") is not None:
            existing_users += 1
        else:
            new_users += 1
        for category in user_provider_categories(snapshot):
            provider_counts[category] = provider_counts.get(category, 0) + 1
        source_status = snapshot.get("user_status") or "unknown"
        source_status_counts[source_status] = source_status_counts.get(source_status, 0) + 1

    return {
        "selected": selected, "active": active, "expired": expired, "never_subscribed": never_subscribed,
        "existing_users": existing_users, "new_users": new_users,
        "provider_counts": provider_counts, "source_status_counts": source_status_counts,
    }


@dataclass
class ExistingUserMatch:
    target_user_id: int | None = None
    matched_via: str | None = None
    potential_legacy_provider: str | None = None
    conflicting_target_user_ids: list[int] = field(default_factory=list)


async def match_existing_target_user(db: AsyncSession, source_user: dict) -> ExistingUserMatch:
    matched_ids: dict[int, str] = {}
    potential_legacy_provider: str | None = None

    telegram_id = source_user.get("telegram_id")
    if telegram_id is not None:
        result = await db.execute(select(User.id).where(User.telegram_id == telegram_id))
        row = result.scalar_one_or_none()
        if row is not None:
            matched_ids[row] = "telegram"

    for field_name in SUPPORTED_PROVIDER_FIELDS:
        provider = field_name.removesuffix("_id")
        subject = source_user.get(field_name)
        if not subject:
            continue
        if provider not in PROVEN_LEGACY_EQUIVALENCE_PROVIDERS:
            result = await db.execute(
                select(ExternalLogin.user_id).where(ExternalLogin.provider == provider, ExternalLogin.provider_subject == subject)
            )
            if result.scalar_one_or_none() is not None:
                potential_legacy_provider = provider
            continue
        result = await db.execute(
            select(ExternalLogin.user_id).where(ExternalLogin.provider == provider, ExternalLogin.provider_subject == subject)
        )
        row = result.scalar_one_or_none()
        if row is not None:
            matched_ids.setdefault(row, provider)

    distinct_ids = list(matched_ids.keys())
    if len(distinct_ids) > 1:
        return ExistingUserMatch(conflicting_target_user_ids=distinct_ids, potential_legacy_provider=potential_legacy_provider)
    if distinct_ids:
        return ExistingUserMatch(
            target_user_id=distinct_ids[0], matched_via=matched_ids[distinct_ids[0]],
            potential_legacy_provider=potential_legacy_provider,
        )
    return ExistingUserMatch(potential_legacy_provider=potential_legacy_provider)


def build_analysis_snapshot(users: list[dict], subscriptions: list[dict], migration_started_at: datetime) -> dict:
    subs_by_user: dict[int, list[dict]] = {}
    for sub in subscriptions:
        subs_by_user.setdefault(sub["user_id"], []).append(sub)

    raw_status_counts: dict[str, int] = {}
    effective_active_count = 0
    effective_expired_count = 0
    active_status_but_already_past_end_date = 0
    missing_end_date_count = 0
    null_tariff_count = 0
    autopay_enabled_count = 0
    provider_counts = {"telegram": 0, "google": 0, "yandex": 0, "discord": 0, "other_unknown": 0}
    no_telegram_id_count = 0
    referred_count = 0
    source_status_counts: dict[str, int] = {}

    for user in users:
        for category in user_provider_categories(user):
            provider_counts[category] = provider_counts.get(category, 0) + 1
        if user.get("telegram_id") is None:
            no_telegram_id_count += 1
        if user.get("referred_by_id") is not None:
            referred_count += 1
        status = user.get("status") or "unknown"
        source_status_counts[status] = source_status_counts.get(status, 0) + 1

    for sub in subscriptions:
        status = sub.get("status") or "unknown"
        raw_status_counts[status] = raw_status_counts.get(status, 0) + 1
        if sub.get("tariff_id") is None:
            null_tariff_count += 1
        if sub.get("autopay_enabled"):
            autopay_enabled_count += 1

    for user_id, user_subs in subs_by_user.items():
        canonical = select_canonical_subscription(user_subs)
        if canonical is None:
            continue
        classification = classify_subscription(canonical, migration_started_at)
        if classification.error_code:
            missing_end_date_count += 1
            continue
        if classification.effective_active:
            effective_active_count += 1
        else:
            effective_expired_count += 1
        if canonical.get("status") == "active" and classification.effective_expired:
            active_status_but_already_past_end_date += 1

    return {
        "total_users": len(users),
        "total_subscriptions": len(subscriptions),
        "total_tariffs": None,
        "raw_subscription_status_counts": raw_status_counts,
        "source_user_status_counts": source_status_counts,
        "effective_active_count": effective_active_count,
        "effective_expired_count": effective_expired_count,
        "active_status_but_already_past_end_date": active_status_but_already_past_end_date,
        "canonical_subscription_missing_end_date_count": missing_end_date_count,
        "null_tariff_count": null_tariff_count,
        "autopay_enabled_count": autopay_enabled_count,
        "provider_counts": provider_counts,
        "no_telegram_id_count": no_telegram_id_count,
        "referred_by_set_count": referred_count,
    }
