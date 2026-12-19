import asyncio
import sys
from urllib.parse import urlsplit

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import Settings, database_url_password, is_placeholder, settings
from app.services import telegram_auth, telegram_bots
from app.services.bot_runtime_settings import (
    HEARTBEAT_INTERVAL_MAX_SECONDS,
    HEARTBEAT_INTERVAL_MIN_SECONDS,
    validate_heartbeat_interval_seconds,
)
from app.services.secret_encryption import (
    ALL_SECRET_CATEGORIES,
    EncryptionKeyMissing,
    validate_encryption_keys,
)

_CHECKED_SEPARATELY = frozenset(
    {
        "internal_api_key", "jwt_secret", "allowed_origins", "pitr_config_api_key",
        "bot_token", "owner_id", "oauth_redirect_base_url",
    }
    | {f"app_encryption_key_{category}" for category in ALL_SECRET_CATEGORIES}
)

_IGNORED_LEGACY_BACKUP_SETTINGS = frozenset({
    "database_backup_enabled", "database_backup_time", "database_backup_keep_days",
    "database_backup_compress", "database_backup_send_telegram", "database_backup_chat_id",
    "database_backup_dir", "database_backup_password", "log_backup_dir", "log_rotation_enabled",
    "log_rotation_time", "log_rotation_keep_days", "log_rotation_compress",
    "log_rotation_send_telegram", "log_rotation_chat_id", "s3_backup_enabled", "s3_backup_url",
    "s3_backup_bucket", "s3_backup_bucket_dir", "s3_backup_access", "s3_backup_secret", "s3_backup_region",
})


def _placeholder_problems() -> list[str]:
    problems: list[str] = []
    for name in Settings.model_fields:
        if name in _CHECKED_SEPARATELY or name in _IGNORED_LEGACY_BACKUP_SETTINGS:
            continue
        value = getattr(settings, name)
        if isinstance(value, str) and is_placeholder(value):
            problems.append(f"{name.upper()} is a placeholder; set a real value or leave it empty")
    return problems


def configuration_problems() -> list[str]:
    problems: list[str] = []
    for category in ALL_SECRET_CATEGORIES:
        try:
            validate_encryption_keys((category,))
        except EncryptionKeyMissing as exc:
            problems.append(f"APP_ENCRYPTION_KEY_{category.upper()} is missing or invalid ({exc.code})")

    database_password = database_url_password(settings.database_url)
    if not database_password or is_placeholder(database_password):
        problems.append("POSTGRES_PASSWORD is missing or a placeholder")

    if settings.redis_enabled:
        redis_scheme = urlsplit(settings.redis_url).scheme.lower()
        if not settings.redis_url or redis_scheme not in {"redis", "rediss", "unix"}:
            problems.append(
                "REDIS_URL is required when REDIS_ENABLED=true and must be a "
                "redis://, rediss:// or unix:// URL"
            )

    if settings.internal_api_key in ("change_me", "") or is_placeholder(settings.internal_api_key):
        problems.append("INTERNAL_API_KEY is not set or a placeholder")

    if not telegram_bots.bot_token_is_valid(settings.bot_token):
        problems.append("BOT_TOKEN is missing or a placeholder")

    if is_placeholder(settings.owner_id) or telegram_auth.parse_owner_id(settings.owner_id) is None:
        problems.append("OWNER_ID is missing or not a numeric Telegram ID")

    if not telegram_auth.jwt_secret_is_valid(settings.jwt_secret):
        problems.append(
            "JWT_SECRET is missing, a placeholder or shorter than 32 characters; "
            "it must equal the frontend JWT_SECRET"
        )

    try:
        settings.get_public_site_origin()
    except RuntimeError:
        problems.append("ALLOWED_ORIGINS must contain an absolute HTTP(S) frontend origin")

    if settings.get_public_https_origin() is None:
        problems.append("ALLOWED_ORIGINS must contain an HTTPS frontend origin for OAuth callbacks")

    try:
        settings.get_oauth_redirect_base_url()
    except RuntimeError:
        problems.append(
            "OAUTH_REDIRECT_BASE_URL must be empty or a bare HTTP(S) origin "
            "without credentials, path, query or fragment"
        )

    try:
        validate_heartbeat_interval_seconds(settings.bot_heartbeat_interval_seconds)
    except ValueError:
        problems.append(
            "BOT_HEARTBEAT_INTERVAL_SECONDS must be an integer between "
            f"{HEARTBEAT_INTERVAL_MIN_SECONDS} and {HEARTBEAT_INTERVAL_MAX_SECONDS}"
        )

    problems.extend(_placeholder_problems())

    try:
        telegram_bots.validate_bot_configuration()
    except telegram_bots.TelegramBotConfigurationError as exc:
        problems.append(str(exc))
    return problems


def provider_warning_messages(rows) -> list[str]:
    warnings: list[str] = []
    for provider, enabled, has_client_id, has_client_secret in rows:
        if enabled and not (has_client_id and has_client_secret):
            warnings.append(
                f"{str(provider).upper()} provider is enabled but database credentials are incomplete"
            )
    return warnings


async def _load_provider_credential_rows():
    engine = create_async_engine(settings.database_url)
    try:
        async with engine.connect() as connection:
            result = await connection.execute(
                text(
                    "SELECT provider, enabled, "
                    "COALESCE(client_id, '') <> '', "
                    "COALESCE(client_secret_encrypted, '') <> '' "
                    "FROM auth_provider_settings"
                )
            )
            return result.all()
    finally:
        await engine.dispose()


def provider_configuration_warnings() -> list[str]:
    try:
        rows = asyncio.run(asyncio.wait_for(_load_provider_credential_rows(), timeout=3))
    except Exception:
        return []
    return provider_warning_messages(rows)


def run() -> int:
    problems = configuration_problems()
    warnings = provider_configuration_warnings()
    for problem in problems:
        print(f"CONFIGURATION ERROR: {problem}", file=sys.stderr)
    for warning in warnings:
        print(f"CONFIGURATION WARNING: {warning}", file=sys.stderr)
    if problems:
        print(
            "Startup aborted before database migrations; fix .env and start the backend again",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(run())
