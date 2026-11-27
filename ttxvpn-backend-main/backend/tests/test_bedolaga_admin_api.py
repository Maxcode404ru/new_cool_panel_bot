import hashlib
import json

from sqlalchemy import select

from app.models import MigrationItem, MigrationSession
from app.services.bedolaga_migration import analyzer
from app.services.bedolaga_migration.parser import extract_short_uuid_key, extract_verified_email_provider, load_backup

_SYNTHETIC_BACKUP = {
    "data": {
        "tariffs": [{"id": 10, "name": "Pro", "is_active": True, "device_limit": 3, "traffic_limit_gb": 100, "period_prices": "{}"}],
        "users": [
            {"id": 1, "telegram_id": 900000001, "google_id": None, "yandex_id": None, "discord_id": None, "status": "active",
             "auth_type": "telegram", "email": None, "email_verified": False, "email_verification_source": None,
             "balance_kopeks": 10000, "referred_by_id": None, "created_at": "2025-01-01T00:00:00"},
            {"id": 2, "telegram_id": None, "google_id": None, "yandex_id": None, "discord_id": "72672444", "status": "active",
             "auth_type": "discord", "email": "vkvity101@gmail.com", "email_verified": True,
             "email_verification_source": "oauth_discord", "balance_kopeks": 0, "referred_by_id": 1,
             "created_at": "2025-01-01T00:00:00"},
        ],
        "subscriptions": [
            {"id": 100, "user_id": 1, "status": "active", "is_trial": False, "start_date": "2025-01-01T00:00:00",
             "end_date": "2027-01-01T00:00:00", "device_limit": 3, "tariff_id": 10, "autopay_enabled": True,
             "autopay_period_days": None, "remnawave_short_uuid": "abc123",
             "subscription_url": "https://sub.example.com/get/abc123", "created_at": "2025-01-01T00:00:00"},
        ],
    }
}


async def _build_session_and_items(db, tmp_path, migration_started_at):
    path = tmp_path / "backup.json"
    path.write_text(json.dumps(_SYNTHETIC_BACKUP), encoding="utf-8")
    file_sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    parsed = load_backup(str(path))

    session = MigrationSession(file_sha256=file_sha256, status="analyzing", stage="analyze", migration_started_at=migration_started_at)
    db.add(session)
    await db.flush()

    subs_by_user: dict[int, list[dict]] = {}
    for sub in parsed["subscriptions"]:
        subs_by_user.setdefault(sub["user_id"], []).append(sub)

    for user in parsed["users"]:
        canonical = analyzer.select_canonical_subscription(subs_by_user.get(user["id"], []))
        source_subscription = None
        item_status = "pending"
        if canonical is not None:
            classification = analyzer.classify_subscription(canonical, migration_started_at)
            source_subscription = {
                "tariff_id": canonical.get("tariff_id"),
                "effective_active": classification.effective_active,
                "short_uuid_key": extract_short_uuid_key(canonical),
            }
            if classification.error_code:
                item_status = "conflict"

        match = await analyzer.match_existing_target_user(db, user)
        verified_email_provider = extract_verified_email_provider(user)
        db.add(MigrationItem(
            session_id=session.id, source_user_id=user["id"],
            source_subscription_id=canonical.get("id") if canonical else None,
            target_user_id=match.target_user_id, status=item_status,
            existing_user_match=match.target_user_id is not None,
            snapshot={
                "telegram_id": user.get("telegram_id"), "discord_id": user.get("discord_id"),
                "email_verified_provider": verified_email_provider,
                "source_subscription": source_subscription,
            },
        ))

    analysis_snapshot = analyzer.build_analysis_snapshot(parsed["users"], parsed["subscriptions"], migration_started_at)
    analysis_snapshot["total_tariffs"] = len(parsed["tariffs"])
    session.analysis_snapshot = analysis_snapshot
    session.status = "ready"
    await db.commit()
    await db.refresh(session)
    return session


async def test_analyze_pipeline_produces_expected_snapshot(db, tmp_path):
    from datetime import datetime, timezone

    session = await _build_session_and_items(db, tmp_path, datetime(2026, 1, 1, tzinfo=timezone.utc))

    assert session.analysis_snapshot["total_users"] == 2
    assert session.analysis_snapshot["total_tariffs"] == 1
    assert session.analysis_snapshot["no_telegram_id_count"] == 1
    assert session.analysis_snapshot["provider_counts"]["discord"] == 1
    assert session.analysis_snapshot["effective_active_count"] == 1

    result = await db.execute(select(MigrationItem).where(MigrationItem.session_id == session.id).order_by(MigrationItem.source_user_id))
    items = result.scalars().all()
    assert len(items) == 2
    assert items[0].snapshot["source_subscription"]["short_uuid_key"] == "abc123"
    assert items[1].snapshot["email_verified_provider"] == "discord"


async def test_duplicate_upload_is_detected_by_sha256(db, tmp_path):
    from datetime import datetime, timezone

    first = await _build_session_and_items(db, tmp_path, datetime(2026, 1, 1, tzinfo=timezone.utc))
    second = await _build_session_and_items(db, tmp_path, datetime(2026, 1, 2, tzinfo=timezone.utc))
    assert first.file_sha256 == second.file_sha256
    assert first.id != second.id

    result = await db.execute(select(MigrationSession).where(MigrationSession.file_sha256 == first.file_sha256))
    matches = result.scalars().all()
    assert len(matches) == 2
