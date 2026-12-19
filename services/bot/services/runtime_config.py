"""Backend-owned runtime settings for the bot process."""

import logging
from dataclasses import dataclass

from services import api

logger = logging.getLogger(__name__)

_STARS_MIN_AMOUNT_MAX = 10_000
_HEARTBEAT_MIN_SECONDS = 5
_HEARTBEAT_MAX_SECONDS = 300

_SETTINGS_PATH = "/api/internal/bot/settings"


@dataclass(frozen=True)
class BotRuntimeSettings:
    # `stars_min_amount` remains part of the backend startup contract, but
    # the Stars reservation now owns the charged amount; the bot does not
    # apply a second local minimum.
    stars_min_amount: int
    heartbeat_interval_seconds: int


_cached: BotRuntimeSettings | None = None


def _bounded_int(payload: dict, key: str, low: int, high: int) -> int:
    value = payload.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise api.ApiHttpError(502, _SETTINGS_PATH, "unexpected_response")
    return value


async def load() -> BotRuntimeSettings:
    """Fetch and validate the authoritative settings; fail closed when absent."""
    global _cached
    payload = await api.get_bot_settings()
    parsed = BotRuntimeSettings(
        stars_min_amount=_bounded_int(payload, "stars_min_amount", 1, _STARS_MIN_AMOUNT_MAX),
        heartbeat_interval_seconds=_bounded_int(
            payload, "heartbeat_interval_seconds", _HEARTBEAT_MIN_SECONDS, _HEARTBEAT_MAX_SECONDS
        ),
    )
    _cached = parsed
    return parsed


async def refresh() -> None:
    """Keep the last validated settings when a periodic refresh fails."""
    try:
        await load()
    except Exception as exc:
        if not getattr(exc, "_ttxvpn_backend_logged", False):
            logger.warning("Bot settings refresh failed (%s)", type(exc).__name__)


def get() -> BotRuntimeSettings:
    if _cached is None:
        raise RuntimeError("backend-owned bot settings are not loaded")
    return _cached
