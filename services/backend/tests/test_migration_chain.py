import json
import os
import subprocess
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import urlsplit

import asyncpg
import pytest
import pytest_asyncio
from asyncpg.exceptions import UniqueViolationError
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import settings
from app.database import Base

_SERVER = settings.database_url.rsplit("/", 1)[0]
_MIGRATED_URL = f"{_SERVER}/ttxvpn_chain_migrated"
_MODELLED_URL = f"{_SERVER}/ttxvpn_chain_modelled"
_PROVIDER_UPGRADE_URL = f"{_SERVER}/ttxvpn_chain_provider_upgrade"
_CAMPAIGN_UPGRADE_URL = f"{_SERVER}/ttxvpn_chain_campaign_upgrade"
_SUPPORT_IMAGES_URL = f"{_SERVER}/ttxvpn_chain_support_images"
_PLAN_LOCATIONS_URL = f"{_SERVER}/ttxvpn_chain_plan_locations"
_UNLINKED_BOT_BLOCKS_URL = f"{_SERVER}/ttxvpn_chain_unlinked_bot_blocks"
_MOXIN_LABEL_UPGRADE_URL = f"{_SERVER}/ttxvpn_chain_moxin_labels"
_CISPAY_LABEL_UPGRADE_URL = f"{_SERVER}/ttxvpn_chain_cispay_labels"
_ENGLISH_LABEL_UPGRADE_URL = f"{_SERVER}/ttxvpn_chain_english_labels"
_CANONICAL_KEY_UPGRADE_URL = f"{_SERVER}/ttxvpn_chain_canonical_keys"
_CARD_BRAND_UPGRADE_URL = f"{_SERVER}/ttxvpn_chain_card_brands"
_MIR_ONLY_CARD_UPGRADE_URL = f"{_SERVER}/ttxvpn_chain_mir_only_cards"
_PLAN_NAME_UNIQUE_URL = f"{_SERVER}/ttxvpn_chain_plan_name_unique"
_PLAN_KEY_DERIVATION_URL = f"{_SERVER}/ttxvpn_chain_plan_key_derivation"
_PLAN_KEY_CONFLICT_URL = f"{_SERVER}/ttxvpn_chain_plan_key_conflict"
_SYNC_STAGE_UPGRADE_URL = f"{_SERVER}/ttxvpn_chain_sync_stage"
_PROVIDER_ID_RENAME_URL = f"{_SERVER}/ttxvpn_chain_2328pay_rename"
_MOXIN_PROVIDER_RENAME_URL = f"{_SERVER}/ttxvpn_chain_moxin_rename"
_PAYMENT_WORDING_URL = f"{_SERVER}/ttxvpn_chain_payment_wording"
_BRANDING_APPEARANCE_URL = f"{_SERVER}/ttxvpn_chain_branding_appearance"
_PROVIDER_RUB_AMOUNT_URL = f"{_SERVER}/ttxvpn_chain_provider_rub_amount"
_SQUAD_DISPLAY_ORDER_URL = f"{_SERVER}/ttxvpn_chain_squad_display_order"
_BACKUP_SETTINGS_URL = f"{_SERVER}/ttxvpn_chain_backup_settings"
_CAMPAIGN_LINK_URL = f"{_SERVER}/ttxvpn_chain_campaign_links"
_ADMIN_URL = f"{_SERVER}/postgres"

_IGNORED_TABLES = {"alembic_version"}


def _dsn(async_url: str) -> str:
    return async_url.replace("postgresql+asyncpg://", "postgresql://")


async def _recreate(url: str) -> None:
    name = urlsplit(url).path.lstrip("/")
    conn = await asyncpg.connect(_dsn(_ADMIN_URL))
    try:
        await conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        await conn.execute(f'CREATE DATABASE "{name}"')
    finally:
        await conn.close()


async def _drop(url: str) -> None:
    name = urlsplit(url).path.lstrip("/")
    conn = await asyncpg.connect(_dsn(_ADMIN_URL))
    try:
        await conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    finally:
        await conn.close()


def _alembic(command: str, url: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["alembic", *command.split()],
        capture_output=True,
        text=True,
        env={**os.environ, "DATABASE_URL": url},
        cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    )


async def _columns(url: str) -> dict[tuple[str, str], tuple[str, str]]:
    conn = await asyncpg.connect(_dsn(url))
    try:
        rows = await conn.fetch(
            """
            SELECT table_name, column_name, data_type, is_nullable
            FROM information_schema.columns
            WHERE table_schema = 'public'
            """
        )
    finally:
        await conn.close()
    return {
        (r["table_name"], r["column_name"]): (r["data_type"], r["is_nullable"])
        for r in rows
        if r["table_name"] not in _IGNORED_TABLES
    }


async def _tables(url: str) -> set[str]:
    conn = await asyncpg.connect(_dsn(url))
    try:
        rows = await conn.fetch(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        )
    finally:
        await conn.close()
    return {r["tablename"] for r in rows} - _IGNORED_TABLES


@pytest_asyncio.fixture(scope="module")
async def migrated_schema():
    await _recreate(_MIGRATED_URL)
    result = _alembic("upgrade head", _MIGRATED_URL)
    if result.returncode != 0:
        await _drop(_MIGRATED_URL)
        pytest.fail(f"alembic upgrade head failed:\n{result.stderr[-2000:]}")
    yield _MIGRATED_URL
    await _drop(_MIGRATED_URL)


@pytest_asyncio.fixture(scope="module")
async def modelled_schema():
    await _recreate(_MODELLED_URL)
    engine = create_async_engine(_MODELLED_URL)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await engine.dispose()
    yield _MODELLED_URL
    await _drop(_MODELLED_URL)


async def test_migrations_and_models_declare_the_same_tables(migrated_schema, modelled_schema):
    migrated = await _tables(migrated_schema)
    modelled = await _tables(modelled_schema)

    assert not modelled - migrated, (
        "tables the models declare but no migration creates: "
        f"{sorted(modelled - migrated)} — production would be missing them"
    )
    assert not migrated - modelled, (
        "tables a migration creates but no model declares: "
        f"{sorted(migrated - modelled)} — a dropped model, or a table left behind"
    )


async def test_backup_settings_migration_preserves_existing_s3_for_pitr():
    await _recreate(_BACKUP_SETTINGS_URL)
    try:
        before = _alembic("upgrade 113", _BACKUP_SETTINGS_URL)
        assert before.returncode == 0, before.stderr[-2000:]
        conn = await asyncpg.connect(_dsn(_BACKUP_SETTINGS_URL))
        try:
            await conn.execute("""
                INSERT INTO admin_integration_settings
                    (id, s3_enabled, s3_url, s3_bucket, s3_bucket_dir, s3_region)
                VALUES (1, true, 'https://storage.invalid', 'test-bucket', 'old-prefix', 'test-region')
                ON CONFLICT (id) DO UPDATE SET s3_enabled = EXCLUDED.s3_enabled,
                    s3_url = EXCLUDED.s3_url, s3_bucket = EXCLUDED.s3_bucket,
                    s3_bucket_dir = EXCLUDED.s3_bucket_dir, s3_region = EXCLUDED.s3_region
            """)
        finally:
            await conn.close()
        result = _alembic("upgrade head", _BACKUP_SETTINGS_URL)
        assert result.returncode == 0, result.stderr[-2000:]
        conn = await asyncpg.connect(_dsn(_BACKUP_SETTINGS_URL))
        try:
            row = await conn.fetchrow("""
                SELECT s.*, p.database_time, p.local_retention_days
                FROM backup_settings p JOIN backup_storages s ON s.id = p.pitr_storage_id
            """)
            assert row["bucket"] == "test-bucket"
            assert row["prefix"] == "old-prefix"
            assert row["retention_days"] == 0  # Old S3 objects were never expired by the backend.
            assert row["access_secret_name"] == "s3_backup_access"
            assert row["secret_secret_name"] == "s3_backup_secret"
            assert row["database_time"] == "04:00"
            assert row["local_retention_days"] == 3
            assert await conn.fetchval("SELECT s3_enabled FROM admin_integration_settings WHERE id = 1")
        finally:
            await conn.close()
    finally:
        await _drop(_BACKUP_SETTINGS_URL)


async def test_fresh_migration_does_not_seed_payment_methods(migrated_schema):
    conn = await asyncpg.connect(_dsn(migrated_schema))
    try:
        count = await conn.fetchval("SELECT count(*) FROM payment_methods")
    finally:
        await conn.close()

    assert count == 0


async def test_project_branding_is_seeded_with_the_current_default(migrated_schema):
    conn = await asyncpg.connect(_dsn(migrated_schema))
    try:
        row = await conn.fetchrow(
            "SELECT id, name, logo_source_url, logo_data, logo_revision_counter, "
            "theme, background, accent_color, accent_mid_color, accent_bright_color, "
            "font, custom_font_data, custom_font_revision_counter, custom_font_name, updated_at "
            "FROM project_branding"
        )
    finally:
        await conn.close()

    assert dict(row) == {
        "id": 1,
        "name": "VPN PROJECT",
        "logo_source_url": None,
        "logo_data": None,
        "logo_revision_counter": 0,
        "theme": "auto",
        "background": "off",
        "accent_color": "#7f1d1d",
        "accent_mid_color": "#670000",
        "accent_bright_color": "#dc2626",
        "font": "geist-sans",
        "custom_font_data": None,
        "custom_font_revision_counter": 0,
        "custom_font_name": None,
        "updated_at": None,
    }


async def test_branding_appearance_migration_preserves_rows_and_renames_only_the_legacy_default():
    await _recreate(_BRANDING_APPEARANCE_URL)
    try:
        old_schema = _alembic("upgrade 101", _BRANDING_APPEARANCE_URL)
        assert old_schema.returncode == 0, f"upgrade to 101 failed:\n{old_schema.stderr[-2000:]}"

        logo = b"\x89PNG\r\n\x1a\nlegacy-logo"
        conn = await asyncpg.connect(_dsn(_BRANDING_APPEARANCE_URL))
        try:
            await conn.execute(
                "UPDATE project_branding SET name = 'Custom Brand', logo_source_url = $1, "
                "logo_data = $2, logo_revision_counter = 7, updated_at = now()",
                "https://images.example/logo.png",
                logo,
            )
        finally:
            await conn.close()

        upgraded = _alembic("upgrade head", _BRANDING_APPEARANCE_URL)
        assert upgraded.returncode == 0, f"upgrade to head failed:\n{upgraded.stderr[-2000:]}"

        conn = await asyncpg.connect(_dsn(_BRANDING_APPEARANCE_URL))
        try:
            row = await conn.fetchrow(
                "SELECT name, logo_source_url, logo_data, logo_revision_counter, "
                "theme, background, accent_color, accent_mid_color, accent_bright_color, "
                "font, custom_font_revision_counter, custom_font_name "
                "FROM project_branding WHERE id = 1"
            )
            assert row["name"] == "Custom Brand"
            assert row["logo_source_url"] == "https://images.example/logo.png"
            assert row["logo_data"] == logo
            assert row["logo_revision_counter"] == 7
            assert row["theme"] == "auto"
            assert row["background"] == "off"
            assert row["accent_color"] == "#7f1d1d"
            assert row["accent_mid_color"] == "#670000"
            assert row["accent_bright_color"] == "#dc2626"
            assert row["font"] == "geist-sans"
            assert row["custom_font_revision_counter"] == 0
            assert row["custom_font_name"] is None

            await conn.execute(
                "UPDATE project_branding SET name = 'TWENTUR VPN' WHERE id = 1"
            )
        finally:
            await conn.close()

        downgraded = _alembic("downgrade 101", _BRANDING_APPEARANCE_URL)
        assert downgraded.returncode == 0, f"downgrade to 101 failed:\n{downgraded.stderr[-2000:]}"
        upgraded = _alembic("upgrade head", _BRANDING_APPEARANCE_URL)
        assert upgraded.returncode == 0, f"second upgrade failed:\n{upgraded.stderr[-2000:]}"

        conn = await asyncpg.connect(_dsn(_BRANDING_APPEARANCE_URL))
        try:
            name = await conn.fetchval("SELECT name FROM project_branding WHERE id = 1")
        finally:
            await conn.close()
        assert name == "VPN PROJECT"
    finally:
        await _drop(_BRANDING_APPEARANCE_URL)


async def test_payment_subscription_wording_migration_updates_only_untouched_defaults():
    await _recreate(_PAYMENT_WORDING_URL)
    try:
        old_schema = _alembic("upgrade 089", _PAYMENT_WORDING_URL)
        assert old_schema.returncode == 0, f"upgrade to 089 failed:\n{old_schema.stderr[-2000:]}"

        conn = await asyncpg.connect(_dsn(_PAYMENT_WORDING_URL))
        try:
            admin_id = await conn.fetchval(
                "INSERT INTO users (telegram_id, referral_code) "
                "VALUES (900200001, 'PAYWORD001') RETURNING id"
            )
            await conn.execute(
                "UPDATE payment_provider_settings "
                "SET description_subscription_ru = 'Оплата подписки аккаунта: {db_number}' "
                "WHERE provider = 'platega'"
            )
            await conn.execute(
                "UPDATE payment_provider_settings "
                "SET description_subscription_ru = 'Оплата подписки аккаунта: {db_number}', "
                "updated_by_user_id = $1 WHERE provider = 'datagio'",
                admin_id,
            )
        finally:
            await conn.close()

        upgraded = _alembic("upgrade head", _PAYMENT_WORDING_URL)
        assert upgraded.returncode == 0, f"upgrade from 089 failed:\n{upgraded.stderr[-2000:]}"

        conn = await asyncpg.connect(_dsn(_PAYMENT_WORDING_URL))
        try:
            descriptions = dict(
                await conn.fetch(
                    "SELECT provider, description_subscription_ru FROM payment_provider_settings "
                    "WHERE provider IN ('platega', 'moxin')"
                )
            )
        finally:
            await conn.close()

        assert descriptions == {
            "platega": "Оплата тарифа аккаунта: {db_number}",
            "moxin": "Оплата подписки аккаунта: {db_number}",
        }
    finally:
        await _drop(_PAYMENT_WORDING_URL)


async def test_payment_provider_enablement_migration_preserves_existing_rows_as_enabled():
    await _recreate(_PROVIDER_UPGRADE_URL)
    try:
        old_schema = _alembic("upgrade 076", _PROVIDER_UPGRADE_URL)
        assert old_schema.returncode == 0, f"upgrade to 076 failed:\n{old_schema.stderr[-2000:]}"

        conn = await asyncpg.connect(_dsn(_PROVIDER_UPGRADE_URL))
        try:
            await conn.execute(
                "INSERT INTO payment_provider_settings (provider, webhook_path) "
                "VALUES ('custom', '/api/custom')"
            )
        finally:
            await conn.close()

        upgraded = _alembic("upgrade head", _PROVIDER_UPGRADE_URL)
        assert upgraded.returncode == 0, f"upgrade from 076 failed:\n{upgraded.stderr[-2000:]}"

        conn = await asyncpg.connect(_dsn(_PROVIDER_UPGRADE_URL))
        try:
            enabled = await conn.fetchval(
                "SELECT enabled FROM payment_provider_settings WHERE provider = 'custom'"
            )
        finally:
            await conn.close()
        assert enabled is True
    finally:
        await _drop(_PROVIDER_UPGRADE_URL)


async def test_campaign_migration_backfills_legacy_labels_bonuses_and_attribution():
    await _recreate(_CAMPAIGN_UPGRADE_URL)
    try:
        old_schema = _alembic("upgrade 077", _CAMPAIGN_UPGRADE_URL)
        assert old_schema.returncode == 0, f"upgrade to 077 failed:\n{old_schema.stderr[-2000:]}"

        conn = await asyncpg.connect(_dsn(_CAMPAIGN_UPGRADE_URL))
        try:
            campaign_id = await conn.fetchval(
                "INSERT INTO campaigns (name) VALUES ('legacy campaign') RETURNING id"
            )
            await conn.execute(
                "INSERT INTO users (telegram_id, referral_code, campaign_id) VALUES (1234567, 'LEGACY01', $1)",
                campaign_id,
            )
        finally:
            await conn.close()

        upgraded = _alembic("upgrade head", _CAMPAIGN_UPGRADE_URL)
        assert upgraded.returncode == 0, f"upgrade from 077 failed:\n{upgraded.stderr[-2000:]}"

        conn = await asyncpg.connect(_dsn(_CAMPAIGN_UPGRADE_URL))
        try:
            campaign = await conn.fetchrow(
                "SELECT label, bonuses FROM campaigns WHERE id = $1", campaign_id
            )
            attribution = await conn.fetchrow(
                "SELECT campaign_id, registration_method, bonus_snapshot "
                "FROM campaign_attributions WHERE user_id = "
                "(SELECT id FROM users WHERE telegram_id = 1234567)"
            )
            benefits = await conn.fetchval(
                "SELECT benefits FROM telegram_community_discount_settings WHERE id = 1"
            )
        finally:
            await conn.close()

        assert campaign["label"] == f"legacy-{campaign_id}"
        campaign_bonuses = (
            json.loads(campaign["bonuses"])
            if isinstance(campaign["bonuses"], str)
            else campaign["bonuses"]
        )
        attribution_snapshot = (
            json.loads(attribution["bonus_snapshot"])
            if isinstance(attribution["bonus_snapshot"], str)
            else attribution["bonus_snapshot"]
        )
        benefit_data = json.loads(benefits) if isinstance(benefits, str) else benefits
        assert campaign_bonuses == [{"type": "none"}]
        assert attribution["campaign_id"] == campaign_id
        assert attribution["registration_method"] is None
        assert attribution_snapshot == [{"type": "none"}]
        assert benefit_data["discount_enabled"] is True
        assert benefit_data["free_subscription"] is None
    finally:
        await _drop(_CAMPAIGN_UPGRADE_URL)


async def test_turnstile_mini_app_setting_defaults_to_false(migrated_schema):
    conn = await asyncpg.connect(_dsn(migrated_schema))
    try:
        value = await conn.fetchval(
            "SELECT telegram_mini_app_enabled FROM admin_turnstile_settings WHERE id = 1"
        )
    finally:
        await conn.close()

    assert value is False


async def test_commerce_settings_are_seeded_with_safe_defaults(migrated_schema):
    conn = await asyncpg.connect(_dsn(migrated_schema))
    try:
        payment = await conn.fetchrow(
            "SELECT webhook_base_url, check_interval_minutes, check_max_hours, "
            "check_cooldown_seconds, recreate_cooldown_seconds, balance_topup_max_amount "
            "FROM admin_payment_settings WHERE id = 1"
        )
        referral = await conn.fetchrow(
            "SELECT cashback_percent, bonus_min_topup, referrer_bonus, referred_bonus "
            "FROM admin_referral_settings WHERE id = 1"
        )
    finally:
        await conn.close()

    assert tuple(payment) == ("https://payment.example.com", 10, 24, 60, 60, 1_000_000)
    assert tuple(referral) == (Decimal("10.00"), 100, 30, 30)


async def test_bot_runtime_settings_are_seeded_with_safe_defaults(migrated_schema):
    conn = await asyncpg.connect(_dsn(migrated_schema))
    try:
        row = await conn.fetchrow(
            "SELECT stars_min_amount, heartbeat_interval_seconds, updated_by_user_id "
            "FROM admin_bot_runtime_settings WHERE id = 1"
        )
    finally:
        await conn.close()

    assert tuple(row) == (1, 30, None)


async def test_provider_rub_amount_migration_adds_and_removes_the_audit_column():
    await _recreate(_PROVIDER_RUB_AMOUNT_URL)
    try:
        before = _alembic("upgrade 108", _PROVIDER_RUB_AMOUNT_URL)
        assert before.returncode == 0, f"upgrade to 108 failed:\n{before.stderr[-2000:]}"

        async def rub_column_exists() -> tuple[bool, str | None, str | None]:
            conn = await asyncpg.connect(_dsn(_PROVIDER_RUB_AMOUNT_URL))
            try:
                row = await conn.fetchrow(
                    "SELECT data_type, is_nullable FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = 'payments' "
                    "AND column_name = 'provider_rub_amount'"
                )
            finally:
                await conn.close()
            if row is None:
                return False, None, None
            return True, row["data_type"], row["is_nullable"]

        exists, data_type, is_nullable = await rub_column_exists()
        assert not exists

        head = _alembic("upgrade head", _PROVIDER_RUB_AMOUNT_URL)
        assert head.returncode == 0, f"upgrade to head failed:\n{head.stderr[-2000:]}"
        exists, data_type, is_nullable = await rub_column_exists()
        assert exists
        assert data_type == "numeric"
        assert is_nullable == "YES"

        down = _alembic("downgrade 108", _PROVIDER_RUB_AMOUNT_URL)
        assert down.returncode == 0, f"downgrade to 108 failed:\n{down.stderr[-2000:]}"
        exists, _, _ = await rub_column_exists()
        assert not exists
    finally:
        await _drop(_PROVIDER_RUB_AMOUNT_URL)


async def test_auth_consent_columns_default_to_false(migrated_schema):
    conn = await asyncpg.connect(_dsn(migrated_schema))
    try:
        rows = await conn.fetch(
            "SELECT table_name, column_default, is_nullable "
            "FROM information_schema.columns "
            "WHERE table_schema = 'public' AND column_name = 'terms_accepted' "
            "AND table_name IN ('external_auth_states', 'telegram_login_codes') "
            "ORDER BY table_name"
        )
    finally:
        await conn.close()

    assert [row["table_name"] for row in rows] == [
        "external_auth_states",
        "telegram_login_codes",
    ]
    assert all(row["column_default"] == "false" for row in rows)
    assert all(row["is_nullable"] == "NO" for row in rows)


async def test_migrations_and_models_declare_the_same_columns(migrated_schema, modelled_schema):
    migrated = await _columns(migrated_schema)
    modelled = await _columns(modelled_schema)

    assert not sorted(set(modelled) - set(migrated)), (
        "columns the models declare but no migration adds: "
        f"{sorted(set(modelled) - set(migrated))}"
    )
    assert not sorted(set(migrated) - set(modelled)), (
        "columns a migration adds but no model declares: "
        f"{sorted(set(migrated) - set(modelled))}"
    )

    mismatched = {
        key: {"migrations": migrated[key], "models": modelled[key]}
        for key in sorted(set(migrated) & set(modelled))
        if migrated[key] != modelled[key]
    }
    assert not mismatched, (
        "type or nullability differs between the migrated schema and the "
        f"models (data_type, is_nullable): {mismatched}"
    )


async def test_squad_display_order_migration_seeds_existing_squads():
    await _recreate(_SQUAD_DISPLAY_ORDER_URL)
    try:
        before = _alembic("upgrade 112", _SQUAD_DISPLAY_ORDER_URL)
        assert before.returncode == 0, f"upgrade to 112 failed:\n{before.stderr[-2000:]}"
        conn = await asyncpg.connect(_dsn(_SQUAD_DISPLAY_ORDER_URL))
        try:
            await conn.execute(
                """
                INSERT INTO squad_locations (squad_id, name, country_code, sort_order)
                VALUES ('b', 'B', 'de', 0), ('a', 'A', 'fr', 0), ('b', 'B2', 'us', 1)
                """
            )
        finally:
            await conn.close()

        upgraded = _alembic("upgrade head", _SQUAD_DISPLAY_ORDER_URL)
        assert upgraded.returncode == 0, f"upgrade to head failed:\n{upgraded.stderr[-2000:]}"
        conn = await asyncpg.connect(_dsn(_SQUAD_DISPLAY_ORDER_URL))
        try:
            rows = await conn.fetch(
                "SELECT squad_id, name, sort_order FROM squad_display_order "
                "ORDER BY sort_order"
            )
        finally:
            await conn.close()
        assert [(row["squad_id"], row["name"], row["sort_order"]) for row in rows] == [
            ("a", "a", 0),
            ("b", "b", 1),
        ]
    finally:
        await _drop(_SQUAD_DISPLAY_ORDER_URL)


async def test_remnawave_staging_migration_preserves_live_cache_across_rollback():
    stage_tables = {
        "remnawave_sync_runs",
        "remnawave_panel_user_stage",
        "remnawave_hwid_device_stage",
        "remnawave_user_ip_stage",
    }
    await _recreate(_SYNC_STAGE_UPGRADE_URL)
    try:
        old_schema = _alembic("upgrade 083", _SYNC_STAGE_UPGRADE_URL)
        assert old_schema.returncode == 0, f"upgrade to 083 failed:\n{old_schema.stderr[-2000:]}"

        observed_at = datetime.now(timezone.utc)
        conn = await asyncpg.connect(_dsn(_SYNC_STAGE_UPGRADE_URL))
        try:
            user_id = await conn.fetchval(
                "INSERT INTO users (telegram_id, referral_code, remnawave_numeric_id, balance) "
                "VALUES (900100001, 'SYNCSTAGE01', 990001, $1) RETURNING id",
                Decimal("123.45"),
            )
            await conn.execute(
                "INSERT INTO remnawave_user_devices "
                "(remnawave_user_id, hwid, created_at, updated_at) "
                "VALUES (990001, 'preserved-device', $1, $1)",
                observed_at,
            )
            await conn.execute(
                "INSERT INTO remnawave_user_ips (remnawave_user_id, ip, last_seen) "
                "VALUES (990001, '198.51.100.19', $1)",
                observed_at,
            )
        finally:
            await conn.close()

        upgraded = _alembic("upgrade head", _SYNC_STAGE_UPGRADE_URL)
        assert upgraded.returncode == 0, f"upgrade from 083 failed:\n{upgraded.stderr[-2000:]}"

        conn = await asyncpg.connect(_dsn(_SYNC_STAGE_UPGRADE_URL))
        try:
            persistence = await conn.fetch(
                "SELECT relname, relpersistence::text AS relpersistence FROM pg_class "
                "WHERE relnamespace = 'public'::regnamespace AND relname = ANY($1::text[])",
                list(stage_tables | {"remnawave_user_devices", "remnawave_user_ips"}),
            )
            assert {row["relname"]: row["relpersistence"] for row in persistence} == {
                **{table: "u" for table in stage_tables},
                "remnawave_user_devices": "p",
                "remnawave_user_ips": "p",
            }
            user_before_downgrade = await conn.fetchrow(
                "SELECT balance, remnawave_numeric_id FROM users WHERE id = $1", user_id
            )
            devices_before_downgrade = await conn.fetch(
                "SELECT remnawave_user_id, hwid, created_at, updated_at "
                "FROM remnawave_user_devices ORDER BY id"
            )
            ips_before_downgrade = await conn.fetch(
                "SELECT remnawave_user_id, ip, last_seen FROM remnawave_user_ips ORDER BY id"
            )
        finally:
            await conn.close()

        assert user_before_downgrade["balance"] == Decimal("123.45")
        assert user_before_downgrade["remnawave_numeric_id"] == 990001
        assert len(devices_before_downgrade) == 1
        assert devices_before_downgrade[0]["hwid"] == "preserved-device"
        assert len(ips_before_downgrade) == 1
        assert ips_before_downgrade[0]["ip"] == "198.51.100.19"

        downgraded = _alembic("downgrade 083", _SYNC_STAGE_UPGRADE_URL)
        assert downgraded.returncode == 0, f"downgrade to 083 failed:\n{downgraded.stderr[-2000:]}"
        assert not (stage_tables & await _tables(_SYNC_STAGE_UPGRADE_URL))

        conn = await asyncpg.connect(_dsn(_SYNC_STAGE_UPGRADE_URL))
        try:
            user_after_downgrade = await conn.fetchrow(
                "SELECT balance, remnawave_numeric_id FROM users WHERE id = $1", user_id
            )
            devices_after_downgrade = await conn.fetch(
                "SELECT remnawave_user_id, hwid, created_at, updated_at "
                "FROM remnawave_user_devices ORDER BY id"
            )
            ips_after_downgrade = await conn.fetch(
                "SELECT remnawave_user_id, ip, last_seen FROM remnawave_user_ips ORDER BY id"
            )
        finally:
            await conn.close()

        assert user_after_downgrade == user_before_downgrade
        assert devices_after_downgrade == devices_before_downgrade
        assert ips_after_downgrade == ips_before_downgrade

        replay = _alembic("upgrade 084", _SYNC_STAGE_UPGRADE_URL)
        assert replay.returncode == 0, f"re-upgrade to 084 failed:\n{replay.stderr[-2000:]}"
        assert stage_tables <= await _tables(_SYNC_STAGE_UPGRADE_URL)
    finally:
        await _drop(_SYNC_STAGE_UPGRADE_URL)


async def test_the_chain_reverses_and_replays(migrated_schema):
    before = await _columns(migrated_schema)

    down = _alembic("downgrade base", migrated_schema)
    assert down.returncode == 0, f"alembic downgrade base failed:\n{down.stderr[-2000:]}"
    assert not await _tables(migrated_schema), (
        "downgrade base left tables behind: "
        f"{sorted(await _tables(migrated_schema))}"
    )

    up = _alembic("upgrade head", migrated_schema)
    assert up.returncode == 0, f"replaying the chain failed:\n{up.stderr[-2000:]}"
    assert await _columns(migrated_schema) == before, (
        "replaying the chain produced a different schema than the first run"
    )


async def test_fresh_migration_leaves_rate_limit_rules_to_code_defaults(migrated_schema):
    conn = await asyncpg.connect(_dsn(migrated_schema))
    try:
        count = await conn.fetchval("SELECT count(*) FROM admin_rate_limit_rules")
    finally:
        await conn.close()

    assert count == 0


async def test_seed_cleanup_keeps_administrator_rate_limit_values(migrated_schema):
    down = _alembic("downgrade 061", migrated_schema)
    assert down.returncode == 0, f"alembic downgrade 061 failed:\n{down.stderr[-2000:]}"

    conn = await asyncpg.connect(_dsn(migrated_schema))
    try:
        await conn.execute("DELETE FROM admin_rate_limit_rules")
        await conn.execute(
            "INSERT INTO admin_rate_limit_rules "
            "(key, enabled, identity, window_seconds, requests, burst, client_types) VALUES "
            "('public', true, 'ip', 60, 60, 15, 'both'), "
            "('auth', true, 'ip', 60, 99, 1, 'both')"
        )
    finally:
        await conn.close()

    up = _alembic("upgrade head", migrated_schema)
    assert up.returncode == 0, f"alembic upgrade head failed:\n{up.stderr[-2000:]}"

    conn = await asyncpg.connect(_dsn(migrated_schema))
    try:
        rows = await conn.fetch("SELECT key, requests FROM admin_rate_limit_rules")
    finally:
        await conn.close()

    assert {row["key"]: row["requests"] for row in rows} == {"auth": 99}


async def test_plan_migration_entitlements_follow_the_mapped_plan(migrated_schema):
    down = _alembic("downgrade 068", migrated_schema)
    assert down.returncode == 0, f"alembic downgrade 068 failed:\n{down.stderr[-2000:]}"

    conn = await asyncpg.connect(_dsn(migrated_schema))
    try:
        await conn.execute("DELETE FROM plan_sync_jobs")
        await conn.execute("DELETE FROM users")
        await conn.execute("DELETE FROM plans")
        plan_id = await conn.fetchval(
            "INSERT INTO plans (name, name_ru, name_en, price, duration_days, device_limit_default, "
            "traffic_limit_bytes, config_revision) "
            "VALUES ('chain-plan', 'chain-plan', 'chain-plan', 100, 30, 3, 3298534883328, 4) RETURNING id"
        )
        await conn.execute(
            "INSERT INTO plan_sync_jobs (plan_id, target_revision, status) VALUES ($1, 4, 'completed')",
            plan_id,
        )
        await conn.execute(
            """
            INSERT INTO users (
                id, referral_code, current_plan_name, remnawave_numeric_id, plan_config_revision,
                subscription_status, subscription_expires_at,
                device_limit_override, device_limit_override_permanent, device_limit_override_source,
                device_addon_count, device_addon_expires_at,
                traffic_limit_override_bytes, traffic_limit_override_permanent,
                traffic_limit_override_source, planless_migration_pending
            ) VALUES
            (9101, 'CHAIN01', 'chain-plan', 91, 4, 'active', now() + interval '20 days',
             5, true, 'migration', 1, now() + interval '20 days',
             1099511627776, true, 'migration', false),
            (9102, 'CHAIN02', 'chain-plan', 92, 4, 'active', now() + interval '20 days',
             2, true, 'migration', 0, NULL, NULL, false, NULL, false),
            (9103, 'CHAIN03', 'chain-plan', 93, 4, 'active', now() + interval '20 days',
             8, false, 'admin', 0, NULL, 1099511627776, true, 'admin', false),
            (9104, 'CHAIN04', NULL, 94, 0, 'active', now() + interval '20 days',
             30, true, 'migration', 0, NULL, 32212254720, true, 'migration', true)
            """
        )
    finally:
        await conn.close()

    up = _alembic("upgrade head", migrated_schema)
    assert up.returncode == 0, f"alembic upgrade head failed:\n{up.stderr[-2000:]}"

    conn = await asyncpg.connect(_dsn(migrated_schema))
    try:
        rows = {
            row["id"]: row
            for row in await conn.fetch(
                "SELECT id, device_limit_override, device_limit_override_source, device_addon_count, "
                "device_addon_expires_at = subscription_expires_at AS addon_until_subscription_end, "
                "traffic_limit_override_bytes, traffic_limit_override_source, plan_config_revision "
                "FROM users"
            )
        }
        jobs = await conn.fetch(
            "SELECT plan_id, target_revision FROM plan_sync_jobs WHERE status = 'pending'"
        )
    finally:
        await conn.close()

    mapped = rows[9101]
    assert mapped["device_limit_override"] is None
    assert mapped["device_addon_count"] == 1 + 2
    assert mapped["addon_until_subscription_end"] is True
    assert mapped["traffic_limit_override_bytes"] is None
    assert mapped["plan_config_revision"] == 0

    below_default = rows[9102]
    assert below_default["device_limit_override"] is None
    assert below_default["device_addon_count"] == 0

    admin = rows[9103]
    assert admin["device_limit_override_source"] == "admin"
    assert admin["traffic_limit_override_source"] == "admin"
    assert admin["plan_config_revision"] == 4

    planless = rows[9104]
    assert planless["device_limit_override_source"] == "migration"
    assert planless["traffic_limit_override_source"] == "migration"

    assert [(job["plan_id"], job["target_revision"]) for job in jobs] == [(plan_id, 4)]


async def test_support_image_migration_moves_legacy_images_and_reverses():
    await _recreate(_SUPPORT_IMAGES_URL)
    try:
        old_schema = _alembic("upgrade 079", _SUPPORT_IMAGES_URL)
        assert old_schema.returncode == 0, f"upgrade to 079 failed:\n{old_schema.stderr[-2000:]}"
        conn = await asyncpg.connect(_dsn(_SUPPORT_IMAGES_URL))
        try:
            ticket_id = await conn.fetchval(
                "INSERT INTO support_tickets (category, status) VALUES ('other', 'open') RETURNING id"
            )
            with_image = await conn.fetchval(
                "INSERT INTO support_ticket_messages (ticket_id, sender_type, image_data, image_content_type, "
                "image_size_bytes) VALUES ($1, 'user', $2, 'image/png', 3) RETURNING id",
                ticket_id, b"png",
            )
            text_only = await conn.fetchval(
                "INSERT INTO support_ticket_messages (ticket_id, sender_type, text) "
                "VALUES ($1, 'user', 'hi') RETURNING id",
                ticket_id,
            )
        finally:
            await conn.close()

        upgraded = _alembic("upgrade 080", _SUPPORT_IMAGES_URL)
        assert upgraded.returncode == 0, f"upgrade to 080 failed:\n{upgraded.stderr[-2000:]}"
        conn = await asyncpg.connect(_dsn(_SUPPORT_IMAGES_URL))
        try:
            images = await conn.fetch(
                "SELECT message_id, position, data, content_type, size_bytes FROM support_ticket_message_images"
            )
            legacy = await conn.fetchval(
                "SELECT count(*) FROM support_ticket_messages WHERE image_data IS NOT NULL"
            )
            await conn.execute(
                "INSERT INTO support_ticket_message_images (message_id, position, data, content_type, size_bytes) "
                "VALUES ($1, 1, $2, 'image/jpeg', 4)",
                with_image, b"jpeg",
            )
        finally:
            await conn.close()
        assert [tuple(row) for row in images] == [(with_image, 0, b"png", "image/png", 3)]
        assert legacy == 0

        down = _alembic("downgrade 079", _SUPPORT_IMAGES_URL)
        assert down.returncode == 0, f"downgrade to 079 failed:\n{down.stderr[-2000:]}"
        conn = await asyncpg.connect(_dsn(_SUPPORT_IMAGES_URL))
        try:
            rows = await conn.fetch(
                "SELECT id, image_data, image_content_type, image_size_bytes FROM support_ticket_messages ORDER BY id"
            )
        finally:
            await conn.close()
        assert [tuple(row) for row in rows] == [
            (with_image, b"png", "image/png", 3),
            (text_only, None, None, None),
        ]
    finally:
        await _drop(_SUPPORT_IMAGES_URL)


async def test_plan_white_lists_removal_preserves_plans_and_locations_and_reverses():
    await _recreate(_PLAN_LOCATIONS_URL)
    try:
        old_schema = _alembic("upgrade 080", _PLAN_LOCATIONS_URL)
        assert old_schema.returncode == 0, old_schema.stderr[-2000:]
        conn = await asyncpg.connect(_dsn(_PLAN_LOCATIONS_URL))
        try:
            plan_id = await conn.fetchval(
                "INSERT INTO plans (name, name_ru, name_en, price, duration_days) "
                "VALUES ('legacy', 'legacy', 'legacy', 150, 30) RETURNING id"
            )
        finally:
            await conn.close()

        upgraded = _alembic("upgrade 081", _PLAN_LOCATIONS_URL)
        assert upgraded.returncode == 0, upgraded.stderr[-2000:]
        conn = await asyncpg.connect(_dsn(_PLAN_LOCATIONS_URL))
        try:
            row = await conn.fetchrow(
                "SELECT white_lists_enabled, price, duration_days FROM plans WHERE id = $1", plan_id
            )
            assert tuple(row) == (False, Decimal("150"), 30)
            assert await conn.fetchval("SELECT count(*) FROM plan_location_categories") == 0
            category_id = await conn.fetchval(
                "INSERT INTO plan_location_categories (plan_id, position, name) VALUES ($1, 0, 'Europe') RETURNING id",
                plan_id,
            )
            await conn.execute(
                "INSERT INTO plan_locations (plan_id, category_id, position, name) VALUES ($1, $2, 0, 'Germany')",
                plan_id, category_id,
            )
        finally:
            await conn.close()

        upgraded = _alembic("upgrade 088", _PLAN_LOCATIONS_URL)
        assert upgraded.returncode == 0, f"upgrade to 088 failed:\n{upgraded.stderr[-2000:]}"
        conn = await asyncpg.connect(_dsn(_PLAN_LOCATIONS_URL))
        try:
            columns = await conn.fetch(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'plans'"
            )
            assert "white_lists_enabled" not in {row["column_name"] for row in columns}
            row = await conn.fetchrow(
                "SELECT price, duration_days FROM plans WHERE id = $1", plan_id
            )
            assert tuple(row) == (Decimal("150"), 30)
            location = await conn.fetchrow(
                "SELECT c.name, l.name FROM plan_location_categories c "
                "JOIN plan_locations l ON l.category_id = c.id WHERE c.plan_id = $1",
                plan_id,
            )
            assert tuple(location) == ("Europe", "Germany")
        finally:
            await conn.close()

        downgrade = _alembic("downgrade 087", _PLAN_LOCATIONS_URL)
        assert downgrade.returncode == 0, f"downgrade to 087 failed:\n{downgrade.stderr[-2000:]}"
        conn = await asyncpg.connect(_dsn(_PLAN_LOCATIONS_URL))
        try:
            assert await conn.fetchval(
                "SELECT white_lists_enabled FROM plans WHERE id = $1", plan_id
            ) is False
            assert await conn.fetchval(
                "SELECT count(*) FROM plan_location_categories WHERE plan_id = $1", plan_id
            ) == 1
            assert await conn.fetchval(
                "SELECT count(*) FROM plan_locations WHERE plan_id = $1", plan_id
            ) == 1
        finally:
            await conn.close()

        down = _alembic("downgrade 080", _PLAN_LOCATIONS_URL)
        assert down.returncode == 0, down.stderr[-2000:]
        assert not {"plan_locations", "plan_location_categories"} & await _tables(_PLAN_LOCATIONS_URL)
        conn = await asyncpg.connect(_dsn(_PLAN_LOCATIONS_URL))
        try:
            assert await conn.fetchval("SELECT price FROM plans WHERE id = $1", plan_id) == Decimal("150")
        finally:
            await conn.close()
        replay = _alembic("upgrade 081", _PLAN_LOCATIONS_URL)
        assert replay.returncode == 0, replay.stderr[-2000:]
    finally:
        await _drop(_PLAN_LOCATIONS_URL)


async def test_unlinked_bot_block_migration_clears_only_unlinked_marks_and_does_not_restore_them():
    await _recreate(_UNLINKED_BOT_BLOCKS_URL)
    blocked_at = datetime(2026, 10, 15, 12, tzinfo=timezone.utc)
    try:
        old_schema = _alembic("upgrade 081", _UNLINKED_BOT_BLOCKS_URL)
        assert old_schema.returncode == 0, old_schema.stderr[-2000:]

        conn = await asyncpg.connect(_dsn(_UNLINKED_BOT_BLOCKS_URL))
        try:
            await conn.execute(
                "INSERT INTO users (telegram_id, referral_code, bot_blocked_at) VALUES "
                "(123456789, 'LINKED01', $1), (NULL, 'OPENID01', $1)",
                blocked_at,
            )
        finally:
            await conn.close()

        upgraded = _alembic("upgrade head", _UNLINKED_BOT_BLOCKS_URL)
        assert upgraded.returncode == 0, upgraded.stderr[-2000:]

        conn = await asyncpg.connect(_dsn(_UNLINKED_BOT_BLOCKS_URL))
        try:
            rows = await conn.fetch(
                "SELECT telegram_id, bot_blocked_at FROM users ORDER BY referral_code"
            )
        finally:
            await conn.close()
        assert [(row["telegram_id"], row["bot_blocked_at"]) for row in rows] == [
            (123456789, blocked_at),
            (None, None),
        ]

        downgraded = _alembic("downgrade 081", _UNLINKED_BOT_BLOCKS_URL)
        assert downgraded.returncode == 0, downgraded.stderr[-2000:]

        conn = await asyncpg.connect(_dsn(_UNLINKED_BOT_BLOCKS_URL))
        try:
            rows = await conn.fetch(
                "SELECT telegram_id, bot_blocked_at FROM users ORDER BY referral_code"
            )
        finally:
            await conn.close()
        assert [(row["telegram_id"], row["bot_blocked_at"]) for row in rows] == [
            (123456789, blocked_at),
            (None, None),
        ]
    finally:
        await _drop(_UNLINKED_BOT_BLOCKS_URL)


async def test_moxin_label_migration_updates_only_exact_defaults_and_downgrades_them():
    await _recreate(_MOXIN_LABEL_UPGRADE_URL)
    try:
        old_schema = _alembic("upgrade 082", _MOXIN_LABEL_UPGRADE_URL)
        assert old_schema.returncode == 0, old_schema.stderr[-2000:]

        conn = await asyncpg.connect(_dsn(_MOXIN_LABEL_UPGRADE_URL))
        try:
            await conn.execute(
                "INSERT INTO payment_methods "
                "(provider, method_key, display_name_ru, display_name_en, enabled, scope, "
                "priority, min_amount_rub, markup_percent) VALUES "
                "('datagio', 'sbp', 'СБП (Datagio)', 'SBP (Datagio)', true, 'site', 1, 100, 0), "
                "('datagio', 'crypto', 'Мой способ', 'Crypto (Datagio)', true, 'site', 2, 100, 0)"
            )
        finally:
            await conn.close()

        upgraded = _alembic("upgrade 083", _MOXIN_LABEL_UPGRADE_URL)
        assert upgraded.returncode == 0, upgraded.stderr[-2000:]

        conn = await asyncpg.connect(_dsn(_MOXIN_LABEL_UPGRADE_URL))
        try:
            rows = await conn.fetch(
                "SELECT method_key, display_name_ru, display_name_en FROM payment_methods "
                "ORDER BY method_key"
            )
        finally:
            await conn.close()
        assert [(row["method_key"], row["display_name_ru"], row["display_name_en"]) for row in rows] == [
            ("crypto", "Мой способ", "Crypto (Moxin)"),
            ("sbp", "СБП (Moxin)", "SBP (Moxin)"),
        ]

        downgraded = _alembic("downgrade 082", _MOXIN_LABEL_UPGRADE_URL)
        assert downgraded.returncode == 0, downgraded.stderr[-2000:]

        conn = await asyncpg.connect(_dsn(_MOXIN_LABEL_UPGRADE_URL))
        try:
            rows = await conn.fetch(
                "SELECT method_key, display_name_ru, display_name_en FROM payment_methods "
                "ORDER BY method_key"
            )
        finally:
            await conn.close()
        assert [(row["method_key"], row["display_name_ru"], row["display_name_en"]) for row in rows] == [
            ("crypto", "Мой способ", "Crypto (Datagio)"),
            ("sbp", "СБП (Datagio)", "SBP (Datagio)"),
        ]
    finally:
        await _drop(_MOXIN_LABEL_UPGRADE_URL)


async def test_cispay_card_label_migration_updates_only_exact_defaults_and_downgrades_them():
    await _recreate(_CISPAY_LABEL_UPGRADE_URL)
    try:
        old_schema = _alembic("upgrade 092", _CISPAY_LABEL_UPGRADE_URL)
        assert old_schema.returncode == 0, old_schema.stderr[-2000:]

        conn = await asyncpg.connect(_dsn(_CISPAY_LABEL_UPGRADE_URL))
        try:
            await conn.execute(
                "INSERT INTO payment_methods "
                "(provider, method_key, display_name_ru, display_name_en, enabled, scope, "
                "priority, min_amount_rub, markup_percent) VALUES "
                "('cispay', 'mir_card', 'Карта MIR (cisPay)', 'MIR card (cisPay)', true, 'site', 1, 100, 0), "
                "('cispay', 'crypto', 'Мой способ', 'USDT crypto (cisPay)', true, 'site', 2, 100, 0)"
            )
        finally:
            await conn.close()

        upgraded = _alembic("upgrade 093", _CISPAY_LABEL_UPGRADE_URL)
        assert upgraded.returncode == 0, upgraded.stderr[-2000:]

        conn = await asyncpg.connect(_dsn(_CISPAY_LABEL_UPGRADE_URL))
        try:
            rows = await conn.fetch(
                "SELECT method_key, display_name_ru, display_name_en FROM payment_methods "
                "ORDER BY method_key"
            )
        finally:
            await conn.close()
        assert [(row["method_key"], row["display_name_ru"], row["display_name_en"]) for row in rows] == [
            ("crypto", "Мой способ", "USDT crypto (cisPay)"),
            ("mir_card", "Банковская карта (cisPay)", "Bank card (cisPay)"),
        ]

        downgraded = _alembic("downgrade 092", _CISPAY_LABEL_UPGRADE_URL)
        assert downgraded.returncode == 0, downgraded.stderr[-2000:]

        conn = await asyncpg.connect(_dsn(_CISPAY_LABEL_UPGRADE_URL))
        try:
            rows = await conn.fetch(
                "SELECT method_key, display_name_ru, display_name_en FROM payment_methods "
                "ORDER BY method_key"
            )
        finally:
            await conn.close()
        assert [(row["method_key"], row["display_name_ru"], row["display_name_en"]) for row in rows] == [
            ("crypto", "Мой способ", "USDT crypto (cisPay)"),
            ("mir_card", "Карта MIR (cisPay)", "MIR card (cisPay)"),
        ]
    finally:
        await _drop(_CISPAY_LABEL_UPGRADE_URL)


async def test_english_label_migration_normalizes_standard_names_and_keeps_custom_ones():
    await _recreate(_ENGLISH_LABEL_UPGRADE_URL)
    try:
        old_schema = _alembic("upgrade 093", _ENGLISH_LABEL_UPGRADE_URL)
        assert old_schema.returncode == 0, old_schema.stderr[-2000:]

        conn = await asyncpg.connect(_dsn(_ENGLISH_LABEL_UPGRADE_URL))
        try:
            await conn.execute(
                "INSERT INTO payment_methods "
                "(provider, method_key, display_name_ru, display_name_en, enabled, scope, "
                "priority, min_amount_rub, markup_percent) VALUES "
                "('platega', 'ru_card', 'Карты РФ', 'RU Cards', true, 'site', 1, 100, 0), "
                "('platega', 'world_card', 'Моя карта', 'My card', true, 'site', 2, 100, 0), "
                "('cispay', 'mir_card', 'Банковская карта (cisPay)', 'Bank card (cisPay)', true, 'site', 3, 100, 0), "
                "('cispay', 'sbp', 'СБП', 'SBP (cisPay)', true, 'site', 4, 100, 0), "
                "('heleket', 'crypto', 'Криптовалюта', 'Cryptocurrency', true, 'site', 5, 100, 0), "
                "('stars', 'stars', 'Telegram Stars', 'Telegram Stars', true, 'site', 6, 100, 0)"
            )
        finally:
            await conn.close()

        upgraded = _alembic("upgrade 094", _ENGLISH_LABEL_UPGRADE_URL)
        assert upgraded.returncode == 0, upgraded.stderr[-2000:]

        conn = await asyncpg.connect(_dsn(_ENGLISH_LABEL_UPGRADE_URL))
        try:
            rows = await conn.fetch(
                "SELECT provider, method_key, display_name_ru, display_name_en "
                "FROM payment_methods ORDER BY id"
            )
        finally:
            await conn.close()
        assert [
            (row["provider"], row["method_key"], row["display_name_ru"], row["display_name_en"])
            for row in rows
        ] == [
            ("platega", "ru_card", "CARD MIR", "CARD MIR"),
            ("platega", "world_card", "Моя карта", "My card"),
            ("cispay", "mir_card", "CARD", "CARD"),
            ("cispay", "sbp", "SBP", "SBP"),
            ("heleket", "crypto", "CRYPTO", "CRYPTO"),
            ("stars", "stars", "STARS", "STARS"),
        ]

        downgraded = _alembic("downgrade 093", _ENGLISH_LABEL_UPGRADE_URL)
        assert downgraded.returncode == 0, downgraded.stderr[-2000:]

        conn = await asyncpg.connect(_dsn(_ENGLISH_LABEL_UPGRADE_URL))
        try:
            rows = await conn.fetch(
                "SELECT provider, method_key, display_name_ru, display_name_en "
                "FROM payment_methods ORDER BY id"
            )
        finally:
            await conn.close()
        assert [
            (row["provider"], row["method_key"], row["display_name_ru"], row["display_name_en"])
            for row in rows
        ] == [
            ("platega", "ru_card", "Карты РФ", "RU Cards"),
            ("platega", "world_card", "Моя карта", "My card"),
            ("cispay", "mir_card", "Банковская карта (cisPay)", "Bank card (cisPay)"),
            ("cispay", "sbp", "СБП (cisPay)", "SBP (cisPay)"),
            ("heleket", "crypto", "Криптовалюта", "Cryptocurrency"),
            ("stars", "stars", "Telegram Stars", "Telegram Stars"),
        ]
    finally:
        await _drop(_ENGLISH_LABEL_UPGRADE_URL)


async def test_canonical_payment_method_key_migration_renames_methods_and_payments():
    await _recreate(_CANONICAL_KEY_UPGRADE_URL)
    try:
        old_schema = _alembic("upgrade 094", _CANONICAL_KEY_UPGRADE_URL)
        assert old_schema.returncode == 0, old_schema.stderr[-2000:]

        conn = await asyncpg.connect(_dsn(_CANONICAL_KEY_UPGRADE_URL))
        try:
            await conn.execute(
                "INSERT INTO payment_methods "
                "(provider, method_key, display_name_ru, display_name_en, enabled, scope, "
                "priority, min_amount_rub, markup_percent) VALUES "
                "('cispay', 'mir_card', 'CARD', 'CARD', true, 'site', 1, 100, 0), "
                "('platega', 'ru_card', 'CARD MIR', 'CARD MIR', true, 'site', 2, 100, 0), "
                "('platega', 'world_card', 'CARD', 'CARD', true, 'site', 3, 100, 0), "
                "('datagio', 'sbp', 'SBP', 'SBP', true, 'site', 4, 100, 0)"
            )
            await conn.execute(
                "INSERT INTO payments (amount, currency, status, provider, payment_type, "
                "payment_method, device_addon_quantity, pending_purchase_device_addon_quantity, "
                "settles_in_rub) VALUES "
                "(100, 'RUB', 'completed', 'cispay', 'balance', 'mir_card', 0, 0, true), "
                "(200, 'RUB', 'completed', 'platega', 'balance', 'ru_card', 0, 0, true), "
                "(300, 'RUB', 'completed', 'platega', 'balance', 'world_card', 0, 0, true), "
                "(400, 'RUB', 'completed', 'datagio', 'balance', 'sbp', 0, 0, true)"
            )
        finally:
            await conn.close()

        upgraded = _alembic("upgrade 095", _CANONICAL_KEY_UPGRADE_URL)
        assert upgraded.returncode == 0, upgraded.stderr[-2000:]

        conn = await asyncpg.connect(_dsn(_CANONICAL_KEY_UPGRADE_URL))
        try:
            method_rows = await conn.fetch(
                "SELECT provider, method_key FROM payment_methods ORDER BY id"
            )
            payment_rows = await conn.fetch(
                "SELECT provider, payment_method FROM payments ORDER BY amount"
            )
        finally:
            await conn.close()
        assert [(row["provider"], row["method_key"]) for row in method_rows] == [
            ("cispay", "card"),
            ("platega", "card_mir"),
            ("platega", "card"),
            ("datagio", "sbp"),
        ]
        assert [(row["provider"], row["payment_method"]) for row in payment_rows] == [
            ("cispay", "card"),
            ("platega", "card_mir"),
            ("platega", "card"),
            ("datagio", "sbp"),
        ]

        downgraded = _alembic("downgrade 094", _CANONICAL_KEY_UPGRADE_URL)
        assert downgraded.returncode == 0, downgraded.stderr[-2000:]

        conn = await asyncpg.connect(_dsn(_CANONICAL_KEY_UPGRADE_URL))
        try:
            method_rows = await conn.fetch(
                "SELECT provider, method_key FROM payment_methods ORDER BY id"
            )
            payment_rows = await conn.fetch(
                "SELECT provider, payment_method FROM payments ORDER BY amount"
            )
        finally:
            await conn.close()
        assert [(row["provider"], row["method_key"]) for row in method_rows] == [
            ("cispay", "mir_card"),
            ("platega", "ru_card"),
            ("platega", "world_card"),
            ("datagio", "sbp"),
        ]
        assert [(row["provider"], row["payment_method"]) for row in payment_rows] == [
            ("cispay", "mir_card"),
            ("platega", "ru_card"),
            ("platega", "world_card"),
            ("datagio", "sbp"),
        ]
    finally:
        await _drop(_CANONICAL_KEY_UPGRADE_URL)


async def test_card_brand_scope_migration_backfills_card_methods_and_downgrades():
    await _recreate(_CARD_BRAND_UPGRADE_URL)
    try:
        old_schema = _alembic("upgrade 095", _CARD_BRAND_UPGRADE_URL)
        assert old_schema.returncode == 0, old_schema.stderr[-2000:]

        conn = await asyncpg.connect(_dsn(_CARD_BRAND_UPGRADE_URL))
        try:
            await conn.execute(
                "INSERT INTO payment_methods "
                "(provider, method_key, display_name_ru, display_name_en, enabled, scope, "
                "priority, min_amount_rub, markup_percent) VALUES "
                "('cispay', 'card', 'CARD', 'CARD', true, 'site', 1, 100, 0), "
                "('platega', 'card_mir', 'CARD MIR', 'CARD MIR', true, 'site', 2, 100, 0), "
                "('platega', 'card', 'CARD', 'CARD', true, 'site', 3, 100, 0), "
                "('platega', 'sbp', 'SBP', 'SBP', true, 'site', 4, 100, 0)"
            )
        finally:
            await conn.close()

        upgraded = _alembic("upgrade 096", _CARD_BRAND_UPGRADE_URL)
        assert upgraded.returncode == 0, upgraded.stderr[-2000:]

        conn = await asyncpg.connect(_dsn(_CARD_BRAND_UPGRADE_URL))
        try:
            rows = await conn.fetch(
                "SELECT provider, method_key, card_brand_scope "
                "FROM payment_methods ORDER BY id"
            )
        finally:
            await conn.close()
        assert [
            (row["provider"], row["method_key"], row["card_brand_scope"])
            for row in rows
        ] == [
            ("cispay", "card", "provider"),
            ("platega", "card_mir", "mir"),
            ("platega", "card", "international"),
            ("platega", "sbp", None),
        ]

        downgraded = _alembic("downgrade 095", _CARD_BRAND_UPGRADE_URL)
        assert downgraded.returncode == 0, downgraded.stderr[-2000:]

        conn = await asyncpg.connect(_dsn(_CARD_BRAND_UPGRADE_URL))
        try:
            columns = await conn.fetch(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = 'payment_methods' AND column_name = 'card_brand_scope'"
            )
        finally:
            await conn.close()
        assert columns == []
    finally:
        await _drop(_CARD_BRAND_UPGRADE_URL)


async def test_mir_only_card_migration_renames_cispay_removes_platega_and_downgrades():
    await _recreate(_MIR_ONLY_CARD_UPGRADE_URL)
    try:
        old_schema = _alembic("upgrade 096", _MIR_ONLY_CARD_UPGRADE_URL)
        assert old_schema.returncode == 0, old_schema.stderr[-2000:]

        conn = await asyncpg.connect(_dsn(_MIR_ONLY_CARD_UPGRADE_URL))
        try:
            await conn.execute(
                "INSERT INTO payment_methods "
                "(provider, method_key, display_name_ru, display_name_en, enabled, scope, "
                "priority, min_amount_rub, markup_percent, card_brand_scope) VALUES "
                "('cispay', 'card', 'CARD', 'CARD', true, 'site', 1, 100, 0, 'mir'), "
                "('cispay', 'sbp', 'SBP', 'SBP', true, 'site', 2, 100, 0, NULL), "
                "('platega', 'card_mir', 'CARD MIR', 'CARD MIR', true, 'site', 3, 100, 0, 'mir'), "
                "('platega', 'card', 'CARD', 'CARD', true, 'site', 4, 100, 0, 'international'), "
                "('platega', 'erip', 'ERIP', 'ERIP', true, 'site', 5, 100, 0, NULL)"
            )
            await conn.execute(
                "INSERT INTO payments (amount, currency, status, provider, payment_type, "
                "payment_method, device_addon_quantity, pending_purchase_device_addon_quantity, "
                "settles_in_rub) VALUES "
                "(100, 'RUB', 'completed', 'cispay', 'balance', 'card', 0, 0, true), "
                "(200, 'RUB', 'completed', 'platega', 'balance', 'card', 0, 0, true), "
                "(300, 'RUB', 'completed', 'platega', 'balance', 'erip', 0, 0, true)"
            )
        finally:
            await conn.close()

        upgraded = _alembic("upgrade 097", _MIR_ONLY_CARD_UPGRADE_URL)
        assert upgraded.returncode == 0, upgraded.stderr[-2000:]

        conn = await asyncpg.connect(_dsn(_MIR_ONLY_CARD_UPGRADE_URL))
        try:
            methods = await conn.fetch(
                "SELECT provider, method_key, display_name_ru, display_name_en "
                "FROM payment_methods ORDER BY id"
            )
            payments = await conn.fetch(
                "SELECT provider, payment_method FROM payments ORDER BY amount"
            )
            columns = await conn.fetch(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = 'payment_methods' AND column_name = 'card_brand_scope'"
            )
        finally:
            await conn.close()

        assert [
            (row["provider"], row["method_key"], row["display_name_ru"], row["display_name_en"])
            for row in methods
        ] == [
            ("cispay", "card_mir", "CARD MIR", "CARD MIR"),
            ("cispay", "sbp", "SBP", "SBP"),
            ("platega", "card_mir", "CARD MIR", "CARD MIR"),
        ]
        assert [(row["provider"], row["payment_method"]) for row in payments] == [
            ("cispay", "card_mir"),
            ("platega", "card"),
            ("platega", "erip"),
        ]
        assert columns == []

        downgraded = _alembic("downgrade 096", _MIR_ONLY_CARD_UPGRADE_URL)
        assert downgraded.returncode == 0, downgraded.stderr[-2000:]

        conn = await asyncpg.connect(_dsn(_MIR_ONLY_CARD_UPGRADE_URL))
        try:
            methods = await conn.fetch(
                "SELECT provider, method_key, display_name_ru, display_name_en, card_brand_scope "
                "FROM payment_methods ORDER BY id"
            )
            payments = await conn.fetch(
                "SELECT provider, payment_method FROM payments ORDER BY amount"
            )
        finally:
            await conn.close()

        assert [
            (
                row["provider"],
                row["method_key"],
                row["display_name_ru"],
                row["display_name_en"],
                row["card_brand_scope"],
            )
            for row in methods
        ] == [
            ("cispay", "card", "CARD", "CARD", "provider"),
            ("cispay", "sbp", "SBP", "SBP", None),
            ("platega", "card_mir", "CARD MIR", "CARD MIR", "mir"),
        ]
        assert [(row["provider"], row["payment_method"]) for row in payments] == [
            ("cispay", "card"),
            ("platega", "card"),
            ("platega", "erip"),
        ]
    finally:
        await _drop(_MIR_ONLY_CARD_UPGRADE_URL)


async def _plan_name_indexes(url: str) -> dict[str, bool]:
    conn = await asyncpg.connect(_dsn(url))
    try:
        rows = await conn.fetch(
            "SELECT c.relname AS indexname, i.indisunique AS is_unique FROM pg_class c "
            "JOIN pg_index i ON i.indexrelid = c.oid "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE c.relkind = 'i' AND n.nspname = 'public' "
            "AND c.relname IN ('uq_plans_name', 'ix_plans_name')"
        )
    finally:
        await conn.close()
    return {row["indexname"]: row["is_unique"] for row in rows}


async def test_plan_name_unique_migration_blocks_duplicates_and_reverses():
    await _recreate(_PLAN_NAME_UNIQUE_URL)
    try:
        old_schema = _alembic("upgrade 098", _PLAN_NAME_UNIQUE_URL)
        assert old_schema.returncode == 0, f"upgrade to 098 failed:\n{old_schema.stderr[-2000:]}"

        conn = await asyncpg.connect(_dsn(_PLAN_NAME_UNIQUE_URL))
        try:
            await conn.execute(
                "INSERT INTO plans (name, name_ru, name_en, price, duration_days) VALUES "
                "('dupe', 'Dupe', 'Dupe', 100, 30), ('dupe', 'Spare', 'Spare', 200, 30)"
            )
        finally:
            await conn.close()

        blocked = _alembic("upgrade head", _PLAN_NAME_UNIQUE_URL)
        assert blocked.returncode != 0, "the unique index must not be created over duplicate names"
        assert "duplicate names remain" in blocked.stderr
        assert "'dupe'" in blocked.stderr

        conn = await asyncpg.connect(_dsn(_PLAN_NAME_UNIQUE_URL))
        try:
            await conn.execute("UPDATE plans SET name = 'dupe-spare' WHERE price = 200")
        finally:
            await conn.close()

        upgraded = _alembic("upgrade head", _PLAN_NAME_UNIQUE_URL)
        assert upgraded.returncode == 0, f"upgrade to head failed:\n{upgraded.stderr[-2000:]}"
        assert await _plan_name_indexes(_PLAN_NAME_UNIQUE_URL) == {"uq_plans_name": True}

        downgraded = _alembic("downgrade 098", _PLAN_NAME_UNIQUE_URL)
        assert downgraded.returncode == 0, f"downgrade to 098 failed:\n{downgraded.stderr[-2000:]}"
        assert await _plan_name_indexes(_PLAN_NAME_UNIQUE_URL) == {"ix_plans_name": False}
    finally:
        await _drop(_PLAN_NAME_UNIQUE_URL)


async def test_plan_key_derivation_migration_renames_keys_and_rebinds_users():
    await _recreate(_PLAN_KEY_DERIVATION_URL)
    try:
        old_schema = _alembic("upgrade 099", _PLAN_KEY_DERIVATION_URL)
        assert old_schema.returncode == 0, f"upgrade to 099 failed:\n{old_schema.stderr[-2000:]}"

        conn = await asyncpg.connect(_dsn(_PLAN_KEY_DERIVATION_URL))
        try:
            await conn.execute(
                "INSERT INTO plans (name, name_ru, name_en, price, duration_days) VALUES "
                "('alpha-old', 'Альфа', 'Beta', 100, 30), "
                "('Beta', 'Бета', '  Gamma  ', 200, 30), "
                "('keeper', 'Хранитель', '', 300, 30)"
            )
            await conn.execute(
                "INSERT INTO users (telegram_id, referral_code, current_plan_name) VALUES "
                "(910200001, 'KEYALPHA', 'alpha-old'), "
                "(910200002, 'KEYBETA', 'Beta'), "
                "(910200003, 'KEYKEEP', 'keeper'), "
                "(910200004, 'KEYOUT', 'untouched-plan')"
            )
        finally:
            await conn.close()

        upgraded = _alembic("upgrade head", _PLAN_KEY_DERIVATION_URL)
        assert upgraded.returncode == 0, f"upgrade to head failed:\n{upgraded.stderr[-2000:]}"

        conn = await asyncpg.connect(_dsn(_PLAN_KEY_DERIVATION_URL))
        try:
            plans = {
                row["id"]: row["name"]
                for row in await conn.fetch(
                    "SELECT id, name FROM plans ORDER BY id"
                )
            }
            users = {
                row["referral_code"]: row["current_plan_name"]
                for row in await conn.fetch(
                    "SELECT referral_code, current_plan_name FROM users"
                )
            }
            indexes = await conn.fetch(
                "SELECT c.relname FROM pg_class c JOIN pg_index i ON i.indexrelid = c.oid "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE c.relkind = 'i' AND n.nspname = 'public' AND c.relname = 'uq_plans_name'"
            )
        finally:
            await conn.close()

        assert list(plans.values()) == ["Beta", "Gamma", "Хранитель"]
        assert users == {
            "KEYALPHA": "Beta",
            "KEYBETA": "Gamma",
            "KEYKEEP": "Хранитель",
            "KEYOUT": "untouched-plan",
        }
        assert [row["relname"] for row in indexes] == ["uq_plans_name"]

        replay = _alembic("downgrade 099", _PLAN_KEY_DERIVATION_URL)
        assert replay.returncode == 0, f"downgrade to 099 failed:\n{replay.stderr[-2000:]}"
    finally:
        await _drop(_PLAN_KEY_DERIVATION_URL)


async def test_plan_key_derivation_migration_blocks_conflicting_keys():
    await _recreate(_PLAN_KEY_CONFLICT_URL)
    try:
        old_schema = _alembic("upgrade 099", _PLAN_KEY_CONFLICT_URL)
        assert old_schema.returncode == 0, f"upgrade to 099 failed:\n{old_schema.stderr[-2000:]}"

        conn = await asyncpg.connect(_dsn(_PLAN_KEY_CONFLICT_URL))
        try:
            await conn.execute(
                "INSERT INTO plans (name, name_ru, name_en, price, duration_days) VALUES "
                "('first-daily', 'Суточный', 'Daily', 100, 1), "
                "('second-daily', 'Суточный', 'Daily', 200, 1)"
            )
        finally:
            await conn.close()

        blocked = _alembic("upgrade head", _PLAN_KEY_CONFLICT_URL)
        assert blocked.returncode != 0, "conflicting derived keys must stop the upgrade"
        assert "conflicting keys" in blocked.stderr
        assert "'Daily'" in blocked.stderr

        conn = await asyncpg.connect(_dsn(_PLAN_KEY_CONFLICT_URL))
        try:
            names = sorted(
                row["name"] for row in await conn.fetch("SELECT name FROM plans")
            )
        finally:
            await conn.close()
        assert names == ["first-daily", "second-daily"]
    finally:
        await _drop(_PLAN_KEY_CONFLICT_URL)


async def _provider_rows(url: str, providers: tuple[str, ...] = ("pay2328", "2328pay")) -> dict[str, list]:
    conn = await asyncpg.connect(_dsn(url))
    try:
        return {
            "settings": [tuple(r) for r in await conn.fetch(
                "SELECT provider, webhook_path FROM payment_provider_settings "
                f"WHERE provider IN {providers!r} ORDER BY provider"
            )],
            "methods": [r[0] for r in await conn.fetch("SELECT provider FROM payment_methods ORDER BY id")],
            "payments": [r[0] for r in await conn.fetch("SELECT provider FROM payments ORDER BY id")],
            "secrets": [tuple(r) for r in await conn.fetch(
                "SELECT name, ciphertext FROM application_secrets ORDER BY name"
            )],
        }
    finally:
        await conn.close()


async def test_2328pay_provider_id_migration_renames_rows_and_downgrades_them():
    await _recreate(_PROVIDER_ID_RENAME_URL)
    try:
        old_schema = _alembic("upgrade 084", _PROVIDER_ID_RENAME_URL)
        assert old_schema.returncode == 0, old_schema.stderr[-2000:]

        conn = await asyncpg.connect(_dsn(_PROVIDER_ID_RENAME_URL))
        try:
            await conn.execute(
                "INSERT INTO payment_provider_settings (provider, webhook_path) VALUES "
                "('pay2328', '/api/pay2328')"
            )
            await conn.execute(
                "INSERT INTO payment_methods "
                "(provider, method_key, display_name_ru, display_name_en, enabled, scope, "
                "priority, min_amount_rub, markup_percent) VALUES "
                "('pay2328', 'crypto', 'Криптовалюта (2328 Pay)', 'Crypto (2328 Pay)', true, 'site', 1, 100, 0), "
                "('platega', 'sbp', 'СБП', 'SBP', true, 'site', 2, 100, 0)"
            )
            await conn.execute(
                "INSERT INTO payments (amount, currency, status, provider, payment_type, "
                "device_addon_quantity, pending_purchase_device_addon_quantity, settles_in_rub) VALUES "
                "(100, 'RUB', 'completed', 'pay2328', 'balance', 0, 0, false), "
                "(200, 'RUB', 'completed', 'platega', 'balance', 0, 0, true)"
            )
            await conn.execute(
                "INSERT INTO application_secrets (name, category, ciphertext) VALUES "
                "('pay2328_merchant_id', 'payments', 'cipher-merchant'), "
                "('pay2328_api_key', 'payments', 'cipher-key'), "
                "('platega_api_key', 'payments', 'cipher-platega')"
            )
        finally:
            await conn.close()

        upgraded = _alembic("upgrade head", _PROVIDER_ID_RENAME_URL)
        assert upgraded.returncode == 0, upgraded.stderr[-2000:]
        assert await _provider_rows(_PROVIDER_ID_RENAME_URL) == {
            "settings": [("2328pay", "/api/2328pay")],
            "methods": ["2328pay", "platega"],
            "payments": ["2328pay", "platega"],
            "secrets": [
                ("2328pay_api_key", "cipher-key"),
                ("2328pay_merchant_id", "cipher-merchant"),
                ("platega_api_key", "cipher-platega"),
            ],
        }

        downgraded = _alembic("downgrade 084", _PROVIDER_ID_RENAME_URL)
        assert downgraded.returncode == 0, downgraded.stderr[-2000:]
        assert await _provider_rows(_PROVIDER_ID_RENAME_URL) == {
            "settings": [("pay2328", "/api/pay2328")],
            "methods": ["pay2328", "platega"],
            "payments": ["pay2328", "platega"],
            "secrets": [
                ("pay2328_api_key", "cipher-key"),
                ("pay2328_merchant_id", "cipher-merchant"),
                ("platega_api_key", "cipher-platega"),
            ],
        }
    finally:
        await _drop(_PROVIDER_ID_RENAME_URL)


async def test_moxin_provider_id_migration_renames_rows_and_downgrades_them():
    await _recreate(_MOXIN_PROVIDER_RENAME_URL)
    try:
        old_schema = _alembic("upgrade 100", _MOXIN_PROVIDER_RENAME_URL)
        assert old_schema.returncode == 0, old_schema.stderr[-2000:]

        conn = await asyncpg.connect(_dsn(_MOXIN_PROVIDER_RENAME_URL))
        try:
            # Migration 071 already created the provider settings row with the
            # old ID; update it instead of inserting a duplicate primary key.
            await conn.execute(
                "UPDATE payment_provider_settings SET webhook_path = '/api/datagio', shop_id = 7 "
                "WHERE provider = 'datagio'"
            )
            await conn.execute(
                "INSERT INTO payment_methods "
                "(provider, method_key, display_name_ru, display_name_en, enabled, scope, "
                "priority, min_amount_rub, markup_percent) VALUES "
                "('datagio', 'sbp', 'СБП (Moxin)', 'SBP (Moxin)', true, 'site', 1, 100, 0), "
                "('platega', 'sbp', 'СБП', 'SBP', true, 'site', 2, 100, 0)"
            )
            await conn.execute(
                "INSERT INTO payments (amount, currency, status, provider, payment_type, "
                "device_addon_quantity, pending_purchase_device_addon_quantity, settles_in_rub) VALUES "
                "(100, 'RUB', 'completed', 'datagio', 'balance', 0, 0, false), "
                "(200, 'RUB', 'completed', 'platega', 'balance', 0, 0, true)"
            )
            await conn.execute(
                "INSERT INTO application_secrets (name, category, ciphertext) VALUES "
                "('datagio_public_key', 'payments', 'cipher-public'), "
                "('datagio_api_key', 'payments', 'cipher-key'), "
                "('datagio_webhook_secret', 'payments', 'cipher-webhook'), "
                "('datagio_cash_key', 'payments', 'cipher-cash'), "
                "('platega_api_key', 'payments', 'cipher-platega')"
            )
        finally:
            await conn.close()

        upgraded = _alembic("upgrade head", _MOXIN_PROVIDER_RENAME_URL)
        assert upgraded.returncode == 0, upgraded.stderr[-2000:]
        assert await _provider_rows(_MOXIN_PROVIDER_RENAME_URL, ("datagio", "moxin")) == {
            "settings": [("moxin", "/api/moxin")],
            "methods": ["moxin", "platega"],
            "payments": ["moxin", "platega"],
            "secrets": [
                ("moxin_api_key", "cipher-key"),
                ("moxin_cash_key", "cipher-cash"),
                ("moxin_public_key", "cipher-public"),
                ("moxin_webhook_secret", "cipher-webhook"),
                ("platega_api_key", "cipher-platega"),
            ],
        }

        downgraded = _alembic("downgrade 100", _MOXIN_PROVIDER_RENAME_URL)
        assert downgraded.returncode == 0, downgraded.stderr[-2000:]
        assert await _provider_rows(_MOXIN_PROVIDER_RENAME_URL, ("datagio", "moxin")) == {
            "settings": [("datagio", "/api/datagio")],
            "methods": ["datagio", "platega"],
            "payments": ["datagio", "platega"],
            "secrets": [
                ("datagio_api_key", "cipher-key"),
                ("datagio_cash_key", "cipher-cash"),
                ("datagio_public_key", "cipher-public"),
                ("datagio_webhook_secret", "cipher-webhook"),
                ("platega_api_key", "cipher-platega"),
            ],
        }
    finally:
        await _drop(_MOXIN_PROVIDER_RENAME_URL)


async def test_squad_locations_migration_constraints(migrated_schema):
    conn = await asyncpg.connect(_dsn(migrated_schema))
    try:
        await conn.execute(
            "INSERT INTO squad_locations (squad_id, name, country_code) "
            "VALUES ('squad-a', 'Germany', 'de'), ('squad-b', 'Germany', 'de'), "
            "('squad-a', 'Germany North', 'de')"
        )
        row = await conn.fetchrow(
            "SELECT sort_order, created_at, updated_at FROM squad_locations "
            "WHERE squad_id = 'squad-a' AND name = 'Germany'"
        )
        assert row["sort_order"] == 0
        assert row["created_at"] is not None
        assert row["updated_at"] is not None

        with pytest.raises(UniqueViolationError):
            await conn.execute(
                "INSERT INTO squad_locations (squad_id, name, country_code) "
                "VALUES ('squad-a', 'Germany', 'at')"
            )
    finally:
        await conn.close()


async def test_legacy_stars_rate_migration_snapshots_catalog_rate():
    url = f"{_SERVER}/ttxvpn_chain_legacy_stars_rate"
    await _recreate(url)
    try:
        before = _alembic("upgrade 118", url)
        assert before.returncode == 0, before.stderr[-2000:]
        conn = await asyncpg.connect(_dsn(url))
        try:
            await conn.execute("""
                INSERT INTO payment_methods (provider, method_key, display_name_ru, display_name_en, rate_to_rub)
                VALUES ('stars', 'stars', 'Stars', 'Stars', 1.5000)
            """)
        finally:
            await conn.close()
        upgraded = _alembic("upgrade head", url)
        assert upgraded.returncode == 0, upgraded.stderr[-2000:]
        conn = await asyncpg.connect(_dsn(url))
        try:
            assert await conn.fetchval("SELECT rate_to_rub FROM legacy_stars_rate WHERE id = 1") == Decimal("1.5000")
            await conn.execute("UPDATE payment_methods SET rate_to_rub = 9 WHERE provider = 'stars'")
            assert await conn.fetchval("SELECT rate_to_rub FROM legacy_stars_rate WHERE id = 1") == Decimal("1.5000")
        finally:
            await conn.close()
        down = _alembic("downgrade 118", url)
        assert down.returncode == 0, down.stderr[-2000:]
    finally:
        await _drop(url)


async def test_autopay_addon_snapshot_migration_requires_drained_workers():
    url = f"{_SERVER}/ttxvpn_chain_autopay_snapshot"
    await _recreate(url)
    try:
        before = _alembic("upgrade 123", url)
        assert before.returncode == 0, before.stderr[-2000:]
        conn = await asyncpg.connect(_dsn(url))
        try:
            user_id = await conn.fetchval("INSERT INTO users (referral_code) VALUES ('AUTO124') RETURNING id")
            attempt_id = await conn.fetchval("""
                INSERT INTO autopay_attempts (user_id, cycle_expires_at, attempt_no, scheduled_for, status)
                VALUES ($1, now(), 1, now(), 'charged_pending_provision') RETURNING id
            """, user_id)
        finally:
            await conn.close()
        blocked = _alembic("upgrade 124", url)
        assert blocked.returncode != 0 and "Drain and reconcile" in blocked.stderr
        conn = await asyncpg.connect(_dsn(url))
        try:
            await conn.execute("UPDATE autopay_attempts SET status='failed_error' WHERE id=$1", attempt_id)
        finally:
            await conn.close()
        upgraded = _alembic("upgrade 124", url)
        assert upgraded.returncode == 0, upgraded.stderr[-2000:]
        conn = await asyncpg.connect(_dsn(url))
        try:
            await conn.execute("UPDATE autopay_attempts SET status='charged_pending_provision', addon_snapshot_recorded=true WHERE id=$1", attempt_id)
        finally:
            await conn.close()
        blocked_down = _alembic("downgrade 123", url)
        assert blocked_down.returncode != 0 and "Cannot discard" in blocked_down.stderr
        conn = await asyncpg.connect(_dsn(url))
        try:
            await conn.execute("UPDATE autopay_attempts SET addon_snapshot_recorded=false, panel_dispatch_started=true WHERE id=$1", attempt_id)
        finally:
            await conn.close()
        blocked_dispatched = _alembic("downgrade 123", url)
        assert blocked_dispatched.returncode != 0 and "Cannot discard" in blocked_dispatched.stderr
    finally:
        await _drop(url)


async def test_gift_duration_migration_preserves_existing_period():
    url = f"{_SERVER}/ttxvpn_chain_gift_duration"
    await _recreate(url)
    try:
        before = _alembic("upgrade 120", url)
        assert before.returncode == 0, before.stderr[-2000:]
        conn = await asyncpg.connect(_dsn(url))
        try:
            plan_id = await conn.fetchval("""
                INSERT INTO plans (name, name_ru, name_en, price, duration_days)
                VALUES ('migration-gift', 'Gift', 'Gift', 100, 30) RETURNING id
            """)
            period_id = await conn.fetchval("""
                INSERT INTO plan_periods (plan_id, duration_days, price)
                VALUES ($1, 45, 100) RETURNING id
            """, plan_id)
            await conn.execute("""
                INSERT INTO gift_codes (code, plan_id, plan_period_id)
                VALUES ('GIFT-MIGRATION', $1, $2)
            """, plan_id, period_id)
        finally:
            await conn.close()
        upgraded = _alembic("upgrade 121", url)
        assert upgraded.returncode == 0, upgraded.stderr[-2000:]
        conn = await asyncpg.connect(_dsn(url))
        try:
            assert await conn.fetchval("SELECT purchased_duration_days FROM gift_codes WHERE code='GIFT-MIGRATION'") == 45
            await conn.execute("DELETE FROM plan_periods WHERE id = $1", period_id)
            row = await conn.fetchrow("SELECT plan_period_id, purchased_duration_days FROM gift_codes WHERE code='GIFT-MIGRATION'")
            assert row["plan_period_id"] is None and row["purchased_duration_days"] == 45
            payment_id = await conn.fetchval("""
                INSERT INTO payments (amount, currency, provider, payment_type, status, external_id,
                                      provider_order_id, provider_confirmed_status, check_count,
                                      device_addon_quantity, pending_purchase_device_addon_quantity, settles_in_rub)
                VALUES (100, 'RUB', '2328pay', 'balance', 'failed', 'provider-id', 'order-id', 'cancel', 0, 0, 0, false)
                RETURNING id
            """)
            timed_out_id = await conn.fetchval("""
                INSERT INTO payments (amount, currency, provider, payment_type, status, external_id,
                                      provider_order_id, confirmation_method, check_count,
                                      device_addon_quantity, pending_purchase_device_addon_quantity, settles_in_rub)
                VALUES (100, 'RUB', '2328pay', 'balance', 'failed', 'provider-id-2', 'order-id-2', 'timeout', 0, 0, 0, false)
                RETURNING id
            """)
            missing_id = await conn.fetchval("""
                INSERT INTO payments (amount, currency, provider, payment_type, status,
                                      confirmation_method, check_count, device_addon_quantity,
                                      pending_purchase_device_addon_quantity, settles_in_rub)
                VALUES (100, 'RUB', '2328pay', 'balance', 'failed', 'timeout', 0, 0, 0, false)
                RETURNING id
            """)
            refund_pending_id = await conn.fetchval("""
                INSERT INTO payments (amount, currency, provider, payment_type, status,
                                      provider_confirmed_status, check_count, device_addon_quantity,
                                      pending_purchase_device_addon_quantity, settles_in_rub)
                VALUES (100, 'RUB', '2328pay', 'balance', 'pending', 'refund_fail', 0, 0, 0, false)
                RETURNING id
            """)
        finally:
            await conn.close()
        late_upgrade = _alembic("upgrade 122", url)
        assert late_upgrade.returncode == 0, late_upgrade.stderr[-2000:]
        conn = await asyncpg.connect(_dsn(url))
        try:
            row = await conn.fetchrow("SELECT status, provider_dispute_status, provider_confirmed_status, "
                                      "status_check_requested_at FROM payments WHERE id=$1", payment_id)
            assert row["status"] == "reconciliation" and row["provider_dispute_status"] == "cancel"
            assert row["provider_confirmed_status"] == "cancel" and row["status_check_requested_at"] is None
            timed_out = await conn.fetchrow("SELECT status, provider_dispute_status FROM payments WHERE id=$1", timed_out_id)
            assert timed_out["status"] == "reconciliation" and timed_out["provider_dispute_status"] == "legacy_timeout"
            assert await conn.fetchval("SELECT status FROM payments WHERE id=$1", missing_id) == "reconciliation"
            refund_pending = await conn.fetchrow("SELECT status, provider_dispute_status FROM payments WHERE id=$1", refund_pending_id)
            assert refund_pending["status"] == "reconciliation" and refund_pending["provider_dispute_status"] == "refund_fail"
            user_id = await conn.fetchval("""
                INSERT INTO users (telegram_id, referral_code, subscription_expires_at)
                VALUES (900200002, 'SEGMENT001', now() + interval '10 days') RETURNING id
            """)
            returned_payment = await conn.fetchval("""
                INSERT INTO payments (user_id, amount, currency, provider, payment_type, status,
                                      provider_dispute_status, check_count, device_addon_quantity,
                                      pending_purchase_device_addon_quantity, settles_in_rub)
                VALUES ($1, 100, 'RUB', 'cispay', 'gift', 'refunded', 'REFUNDED', 0, 0, 0, true) RETURNING id
            """, user_id)
            returned_gift = await conn.fetchval("""
                INSERT INTO gift_codes (code, payment_id, status, activated_by_user_id)
                VALUES ('GIFT-RETURNED', $1, 'revoked', $2) RETURNING id
            """, returned_payment, user_id)
            internal_gift_payment = await conn.fetchval("""
                INSERT INTO payments (user_id, amount, currency, provider, payment_type, status,
                                      check_count, device_addon_quantity,
                                      pending_purchase_device_addon_quantity, settles_in_rub)
                VALUES ($1, 100, 'RUB', 'balance', 'gift', 'completed', 0, 0, 0, true) RETURNING id
            """, user_id)
            shortfall_payment = await conn.fetchval("""
                INSERT INTO payments (user_id, amount, currency, provider, payment_type, status,
                                      provider_dispute_status, pending_purchase_result_payment_id, pending_purchase_is_gift,
                                      check_count, device_addon_quantity, pending_purchase_device_addon_quantity, settles_in_rub)
                VALUES ($1, 100, 'RUB', 'platega', 'balance', 'refunded', 'CHARGEBACKED', $2, true, 0, 0, 0, true) RETURNING id
            """, user_id, internal_gift_payment)
            shortfall_gift = await conn.fetchval("""
                INSERT INTO gift_codes (code, payment_id, status, activated_by_user_id)
                VALUES ('GIFT-SHORTFALL', $1, 'revoked', $2) RETURNING id
            """, internal_gift_payment, user_id)
            prior_expiry = await conn.fetchval("SELECT subscription_expires_at FROM users WHERE id=$1", user_id)
        finally:
            await conn.close()
        segments_upgrade = _alembic("upgrade 123", url)
        assert segments_upgrade.returncode == 0, segments_upgrade.stderr[-2000:]
        conn = await asyncpg.connect(_dsn(url))
        try:
            row = await conn.fetchrow("SELECT subscription_expires_at, subscription_segments_accounted_at FROM users WHERE id=$1", user_id)
            assert row["subscription_expires_at"] == prior_expiry
            assert row["subscription_segments_accounted_at"] is None
            assert await conn.fetchval("SELECT count(*) FROM subscription_segments") == 0
            assert await conn.fetchval("SELECT payment_id FROM gift_refund_holds WHERE gift_id=$1", returned_gift) == returned_payment
            assert await conn.fetchval("SELECT payment_id FROM gift_refund_holds WHERE gift_id=$1", shortfall_gift) == shortfall_payment
            await conn.execute("DELETE FROM gift_refund_holds WHERE gift_id=$1", returned_gift)
            await conn.execute("DELETE FROM gift_refund_holds WHERE gift_id=$1", shortfall_gift)
            await conn.execute("INSERT INTO subscription_segments (user_id, position, remaining_seconds, origin) VALUES ($1, 0, 60, 'personal')", user_id)
        finally:
            await conn.close()
        blocked = _alembic("downgrade 122", url)
        assert blocked.returncode != 0 and "Cannot drop subscription segments" in blocked.stderr
        conn = await asyncpg.connect(_dsn(url))
        try:
            assert await conn.fetchval("SELECT count(*) FROM subscription_segments") == 1
            await conn.execute("DELETE FROM subscription_segments WHERE user_id=$1", user_id)
            await conn.execute("UPDATE users SET subscription_segments_accounted_at=now() WHERE id=$1", user_id)
        finally:
            await conn.close()
        blocked_checkpoint = _alembic("downgrade 122", url)
        assert blocked_checkpoint.returncode != 0 and "Cannot drop subscription segments" in blocked_checkpoint.stderr
        conn = await asyncpg.connect(_dsn(url))
        try:
            await conn.execute("UPDATE users SET subscription_segments_accounted_at=NULL WHERE id=$1", user_id)
            gift_id = await conn.fetchval("SELECT id FROM gift_codes WHERE code='GIFT-MIGRATION'")
            await conn.execute("INSERT INTO gift_refund_holds (gift_id, payment_id) VALUES ($1, $2)", gift_id, payment_id)
        finally:
            await conn.close()
        blocked_hold = _alembic("downgrade 122", url)
        assert blocked_hold.returncode != 0 and "Cannot drop subscription segments" in blocked_hold.stderr
        conn = await asyncpg.connect(_dsn(url))
        try:
            await conn.execute("DELETE FROM gift_refund_holds WHERE gift_id=$1", gift_id)
            await conn.execute("DELETE FROM gift_refund_holds WHERE gift_id=$1", returned_gift)
        finally:
            await conn.close()
        down = _alembic("downgrade 122", url)
        assert down.returncode == 0, down.stderr[-2000:]
    finally:
        await _drop(url)

async def test_campaign_link_migration_resolves_referral_duplicates_in_favor_of_campaign():
    await _recreate(_CAMPAIGN_LINK_URL)
    try:
        before = _alembic("upgrade 124", _CAMPAIGN_LINK_URL)
        assert before.returncode == 0, before.stderr[-2000:]
        conn = await asyncpg.connect(_dsn(_CAMPAIGN_LINK_URL))
        try:
            await conn.execute(
                "INSERT INTO campaigns (name, label, bonuses) VALUES "
                "('Collision', 'abc23456', '[{\"type\":\"none\"}]'::jsonb), "
                "('Auto collision', 'auto2345', '[{\"type\":\"none\"}]'::jsonb)"
            )
            custom_user = await conn.fetchval(
                "INSERT INTO users (telegram_id, referral_code) VALUES (900300001, 'ABC23456') RETURNING id"
            )
            await conn.execute(
                "INSERT INTO referral_codes (user_id, code, kind) VALUES ($1, 'ABC23456', 'custom')",
                custom_user,
            )
            auto_original = "ORIG2345"
            await conn.execute(
                "INSERT INTO referral_codes (user_id, code, kind) VALUES ($1, $2, 'auto')",
                custom_user, auto_original,
            )
            auto_user = await conn.fetchval(
                "INSERT INTO users (telegram_id, referral_code) VALUES (900300002, 'AUTO2345') RETURNING id"
            )
            await conn.execute(
                "INSERT INTO referral_codes (user_id, code, kind) VALUES ($1, 'AUTO2345', 'auto')",
                auto_user,
            )
            untouched = await conn.fetchval(
                "INSERT INTO users (telegram_id, referral_code) VALUES (900300003, 'KEEP2345') RETURNING id"
            )
            await conn.execute(
                "INSERT INTO referral_codes (user_id, code, kind) VALUES ($1, 'KEEP2345', 'auto')",
                untouched,
            )
        finally:
            await conn.close()

        upgraded = _alembic("upgrade head", _CAMPAIGN_LINK_URL)
        assert upgraded.returncode == 0, upgraded.stderr[-2000:]
        conn = await asyncpg.connect(_dsn(_CAMPAIGN_LINK_URL))
        try:
            assert await conn.fetchval("SELECT referral_code FROM users WHERE id=$1", custom_user) == auto_original
            custom_rows = await conn.fetch(
                "SELECT code, kind FROM referral_codes WHERE user_id=$1 ORDER BY code", custom_user,
            )
            assert {(row["code"], row["kind"]) for row in custom_rows} == {(auto_original, "auto")}
            assert await conn.fetchval("SELECT count(*) FROM campaigns WHERE label='abc23456'") == 1
            new_auto = await conn.fetchval("SELECT referral_code FROM users WHERE id=$1", auto_user)
            assert new_auto != "AUTO2345" and new_auto.lower() != "auto2345"
            assert await conn.fetchval(
                "SELECT code FROM referral_codes WHERE user_id=$1 AND kind='auto'", auto_user,
            ) == new_auto
            assert await conn.fetchval("SELECT referral_code FROM users WHERE id=$1", untouched) == "KEEP2345"
            assert await conn.fetchval(
                "SELECT count(*) FROM referral_codes WHERE user_id=$1", untouched,
            ) == 1
        finally:
            await conn.close()

        downgraded = _alembic("downgrade 124", _CAMPAIGN_LINK_URL)
        assert downgraded.returncode == 0, downgraded.stderr[-2000:]
    finally:
        await _drop(_CAMPAIGN_LINK_URL)
