import hashlib
import logging
import time
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit

from app.config import is_placeholder, settings
from app.services.http_clients import telegram_client

logger = logging.getLogger(__name__)

CLOUD_API_URL = "https://api.telegram.org"
DEFAULT_LOCAL_API_URL = "http://telegram-bot-api:8081"
CLOUD_UPLOAD_PART_BYTES = 49 * 1024 * 1024
LOCAL_UPLOAD_PART_BYTES = 1950 * 1024 * 1024

_USERNAME_CACHE_TTL_SECONDS = 600.0
_USERNAME_FAILURE_TTL_SECONDS = 60.0
_username_cache: dict[str, tuple[float, str | None]] = {}


class TelegramBotConfigurationError(Exception):
    pass


@dataclass(frozen=True)
class BotEndpoint:
    token: str
    api_url: str
    role: Literal["main", "technical"]
    local_api: bool

    def method_url(self, method: str) -> str:
        return f"{self.api_url}/bot{self.token}/{method}"

    @property
    def upload_part_bytes(self) -> int:
        return LOCAL_UPLOAD_PART_BYTES if self.local_api else CLOUD_UPLOAD_PART_BYTES


# ─── Endpoint resolution ────────────────────────────────────────────────────


def user_bot() -> BotEndpoint | None:
    token = settings.bot_token.strip()
    if not token:
        return None
    return BotEndpoint(token=token, api_url=CLOUD_API_URL, role="main", local_api=False)


def _dedicated_technical_token() -> str | None:
    token = settings.tech_bot_token.strip()
    if not token or token == settings.bot_token.strip():
        return None
    return token


def technical_bot() -> BotEndpoint | None:
    token = _dedicated_technical_token()
    if token is None:
        return None
    api_url = settings.tech_bot_api_url.strip().rstrip("/")
    use_local_api = bool(settings.telegram_api_id.strip() and settings.telegram_api_hash.strip())
    if use_local_api:
        return BotEndpoint(
            token=token,
            api_url=api_url or DEFAULT_LOCAL_API_URL,
            role="technical",
            local_api=True,
        )
    return BotEndpoint(token=token, api_url=CLOUD_API_URL, role="technical", local_api=False)


# ─── Startup validation ─────────────────────────────────────────────────────


def bot_token_is_valid(value: str) -> bool:
    token = value.strip()
    return bool(token) and not token.startswith("change_me") and not is_placeholder(token)


def validate_bot_configuration() -> list[tuple[int, str]]:
    main_token = settings.bot_token.strip()
    technical_token = settings.tech_bot_token.strip()
    api_url = settings.tech_bot_api_url.strip()
    api_id = settings.telegram_api_id.strip()
    api_hash = settings.telegram_api_hash.strip()
    problems: list[tuple[int, str]] = []

    if bool(api_id) != bool(api_hash):
        raise TelegramBotConfigurationError(
            "TELEGRAM_API_ID and TELEGRAM_API_HASH must be set together"
        )

    if api_url:
        parts = urlsplit(api_url)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise TelegramBotConfigurationError("TECH_BOT_API_URL must be an http or https URL")
        if technical_token and technical_token == main_token:
            raise TelegramBotConfigurationError(
                "TECH_BOT_API_URL is set while TECH_BOT_TOKEN equals BOT_TOKEN; "
                "the main bot must never be served by a local Bot API server"
            )
        if not technical_token:
            problems.append((
                logging.ERROR,
                "TECH_BOT_API_URL is set but TECH_BOT_TOKEN is empty; the local Bot API server is not used",
            ))
    elif api_id and technical_token:
        problems.append((
            logging.WARNING,
            "TELEGRAM_API_ID and TELEGRAM_API_HASH are set; the default local Bot API URL is used",
        ))

    if technical_token and technical_token == main_token:
        problems.append((
            logging.ERROR,
            "TECH_BOT_TOKEN must differ from BOT_TOKEN; service messages never use the main bot",
        ))
    if api_id and not technical_token:
        problems.append((
            logging.WARNING,
            "TELEGRAM_API_ID and TELEGRAM_API_HASH are set but TECH_BOT_TOKEN is empty",
        ))
    return problems


# ─── Bot identity ───────────────────────────────────────────────────────────


def clear_username_cache() -> None:
    _username_cache.clear()


def _cache_key(bot: BotEndpoint) -> str:
    return hashlib.sha256(f"{bot.api_url}|{bot.token}".encode()).hexdigest()


async def get_bot_username(bot: BotEndpoint | None) -> str | None:
    if bot is None:
        return None
    key = _cache_key(bot)
    now = time.monotonic()
    cached = _username_cache.get(key)
    if cached is not None:
        ttl = _USERNAME_CACHE_TTL_SECONDS if cached[1] else _USERNAME_FAILURE_TTL_SECONDS
        if now - cached[0] < ttl:
            return cached[1]

    username: str | None = None
    try:
        response = await telegram_client().post(bot.method_url("getMe"), timeout=10.0)
        payload = response.json()
        if response.status_code == 200 and payload.get("ok"):
            username = (payload.get("result") or {}).get("username")
    except Exception as exc:
        logger.warning("getMe failed for the %s bot: %s", bot.role, type(exc).__name__)
    _username_cache[key] = (now, username)
    return username
