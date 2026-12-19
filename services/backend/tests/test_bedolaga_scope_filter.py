from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select

from app.api.v1.admin_migrations import ConfigUpdate, update_config
from app.models import LegacyProviderIdentity, MigrationItem, MigrationSession, Plan
from app.services.bedolaga_migration import runner
from tests.test_bedolaga_runner import _patch_remnawave_create, _patch_remnawave_find_by_username

_next_id = [900800001]


def _tid() -> int:
    _next_id[0] += 1
    return _next_id[0]


async def _make_plan(db) -> Plan:
    plan = Plan(
        name="pro", short_name="pro", price=Decimal("299.00"), duration_days=30,
        plan_type="periodic", name_ru="Pro", name_en="Pro", device_limit_default=3,
    )
    db.add(plan)
    await db.commit()
    await db.refresh(plan)
    return plan


async def _make_ready_session(db, config=None) -> MigrationSession:
    session = MigrationSession(
        file_sha256="scope" + "0" * 59, status="ready", stage="analyze",
        migration_started_at=datetime.now(timezone.utc), config=config or {},
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return session


async def _run_directly(db, session: MigrationSession) -> None:
    session.status = "running"
    await db.commit()
    await runner.run_migration(db, session)
    await db.refresh(session)


async def _count_selected(db, session: MigrationSession) -> int:
    result = await db.execute(
        select(MigrationItem).where(
            MigrationItem.session_id == session.id, MigrationItem.status.not_in(("conflict", "excluded"))
        )
    )
    return len(result.scalars().all())


async def test_provider_filter_excludes_disabled_category(db):
    session = await _make_ready_session(db, config={"provider_filter": {"google": False}})
    telegram_item = MigrationItem(
        session_id=session.id, source_user_id=1, status="pending",
        snapshot={"telegram_id": _tid(), "google_id": None, "yandex_id": None, "discord_id": None,
                  "balance_kopeks": 0, "referred_by_id": None, "source_subscription": None},
    )
    google_only_item = MigrationItem(
        session_id=session.id, source_user_id=2, status="pending",
        snapshot={"telegram_id": None, "google_id": "g-1", "yandex_id": None, "discord_id": None,
                  "balance_kopeks": 0, "referred_by_id": None, "source_subscription": None},
    )
    db.add_all([telegram_item, google_only_item])
    await db.commit()

    await _run_directly(db, session)
    await db.refresh(telegram_item)
    await db.refresh(google_only_item)

    assert telegram_item.status == "successful"
    assert google_only_item.status == "excluded"
    assert session.successful == 1
    assert session.processed == 1
    assert session.status == "completed"
    assert await _count_selected(db, session) == 1


async def test_active_only_scope_excludes_never_subscribed_and_expired_users(db, monkeypatch):
    _patch_remnawave_create(monkeypatch)
    _patch_remnawave_find_by_username(monkeypatch, None)
    plan = await _make_plan(db)
    session = await _make_ready_session(
        db, config={"user_scope": "ACTIVE_ONLY", "tariff_mapping": {"null": {"plan_id": plan.id}}},
    )
    never_subscribed = MigrationItem(
        session_id=session.id, source_user_id=1, status="pending",
        snapshot={"telegram_id": _tid(), "balance_kopeks": 0, "referred_by_id": None, "source_subscription": None},
    )
    expired = MigrationItem(
        session_id=session.id, source_user_id=2, status="pending",
        snapshot={
            "telegram_id": _tid(), "balance_kopeks": 0, "referred_by_id": None,
            "source_subscription": {
                "id": 1, "status": "expired", "tariff_id": None, "device_limit": None,
                "autopay_enabled": False, "end_date": "2020-01-01T00:00:00+00:00",
                "effective_active": False, "effective_expired": True, "short_uuid_key": None,
            },
        },
    )
    active = MigrationItem(
        session_id=session.id, source_user_id=3, status="pending",
        snapshot={
            "telegram_id": _tid(), "balance_kopeks": 0, "referred_by_id": None,
            "source_subscription": {
                "id": 2, "status": "active", "tariff_id": None, "device_limit": None,
                "autopay_enabled": False,
                "end_date": (datetime.now(timezone.utc) + timedelta(days=30)).isoformat(),
                "effective_active": True, "effective_expired": False, "short_uuid_key": None,
            },
        },
    )
    db.add_all([never_subscribed, expired, active])
    await db.commit()

    await _run_directly(db, session)
    await db.refresh(never_subscribed)
    await db.refresh(expired)
    await db.refresh(active)

    assert never_subscribed.status == "excluded"
    assert expired.status == "excluded"
    assert active.status == "successful"
    assert await _count_selected(db, session) == 1


async def test_config_patch_returns_live_recomputed_preview(db):
    session = await _make_ready_session(db)
    telegram_item = MigrationItem(
        session_id=session.id, source_user_id=1, status="pending",
        snapshot={"telegram_id": _tid(), "google_id": None, "yandex_id": None, "discord_id": None,
                  "user_status": "active", "balance_kopeks": 0, "referred_by_id": None, "source_subscription": None},
    )
    google_item = MigrationItem(
        session_id=session.id, source_user_id=2, status="pending",
        snapshot={"telegram_id": None, "google_id": "g-1", "yandex_id": None, "discord_id": None,
                  "user_status": "active", "balance_kopeks": 0, "referred_by_id": None, "source_subscription": None},
    )
    db.add_all([telegram_item, google_item])
    await db.commit()

    out_before = await update_config(session.id, ConfigUpdate(), db=db)
    assert out_before.selection_preview["selected"] == 2
    assert out_before.selection_preview["provider_counts"]["google"] == 1

    out_after = await update_config(session.id, ConfigUpdate(provider_filter={"google": False}), db=db)
    assert out_after.selection_preview["selected"] == 1
    assert out_after.selection_preview["provider_counts"]["google"] == 0
    await db.refresh(google_item)
    assert google_item.status == "pending"


async def test_provider_filter_never_strips_other_identity_of_selected_user(db):
    session = await _make_ready_session(db, config={"provider_filter": {"yandex": False}})
    item = MigrationItem(
        session_id=session.id, source_user_id=1, status="pending",
        snapshot={"telegram_id": _tid(), "google_id": None, "yandex_id": "y-42", "discord_id": None,
                  "balance_kopeks": 0, "referred_by_id": None, "source_subscription": None},
    )
    db.add(item)
    await db.commit()

    await _run_directly(db, session)
    await db.refresh(item)
    assert item.status == "successful"

    legacy = await db.execute(
        select(LegacyProviderIdentity).where(LegacyProviderIdentity.legacy_subject == "y-42")
    )
    assert legacy.scalar_one_or_none() is not None
