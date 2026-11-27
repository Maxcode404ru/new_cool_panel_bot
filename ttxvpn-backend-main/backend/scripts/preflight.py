import sys
from urllib.parse import urlsplit

from app.config import Settings, database_url_password, is_placeholder, settings
from app.services import telegram_auth, telegram_bots
from app.services.secret_encryption import (
    ALL_SECRET_CATEGORIES,
    EncryptionKeyMissing,
    validate_encryption_keys,
)

_CHECKED_SEPARATELY = frozenset(
    {"internal_api_key", "jwt_secret", "allowed_origins", "pitr_config_api_key"}
    | {f"app_encryption_key_{category}" for category in ALL_SECRET_CATEGORIES}
)


def _placeholder_problems() -> list[str]:
    problems: list[str] = []
    for name in Settings.model_fields:
        if name in _CHECKED_SEPARATELY:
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

    if not telegram_auth.jwt_secret_is_valid(settings.jwt_secret):
        problems.append(
            "JWT_SECRET is missing, a placeholder or shorter than 32 characters; "
            "it must equal the frontend JWT_SECRET"
        )

    try:
        settings.get_public_site_origin()
    except RuntimeError:
        problems.append("ALLOWED_ORIGINS must contain an absolute HTTP(S) frontend origin")

    problems.extend(_placeholder_problems())

    try:
        telegram_bots.validate_bot_configuration()
    except telegram_bots.TelegramBotConfigurationError as exc:
        problems.append(str(exc))
    return problems


def run() -> int:
    problems = configuration_problems()
    for problem in problems:
        print(f"CONFIGURATION ERROR: {problem}", file=sys.stderr)
    if problems:
        print(
            "Startup aborted before database migrations; fix .env and start the backend again",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(run())
