import asyncio
import logging
import time

from app.config import settings

logger = logging.getLogger(__name__)

FALLBACK_LOG_INTERVAL_SECONDS = 60.0

_client = None
_init_lock: asyncio.Lock = asyncio.Lock()
_fallback_logged_at = 0.0


def redis_enabled() -> bool:
    return bool(settings.redis_enabled and settings.redis_url)


async def get_redis():
    """Return the shared async Redis client, or None when disabled.

    The client is created lazily on first use; call sites treat any error as
    a trigger for their PostgreSQL fallback path, so a failed connection never
    blocks a request.
    """
    global _client
    if not redis_enabled():
        return None
    if _client is not None:
        return _client
    async with _init_lock:
        if _client is None:
            from redis.asyncio import Redis

            _client = Redis.from_url(
                settings.redis_url,
                socket_connect_timeout=2.0,
                socket_timeout=1.0,
                health_check_interval=30,
                decode_responses=True,
            )
        return _client
    return _client


async def close_redis() -> None:
    global _client
    if _client is not None:
        try:
            await _client.aclose()
        except Exception:
            logger.debug("Redis client close failed", exc_info=True)
        _client = None


def note_fallback(operation: str) -> None:
    """Log a throttled warning when an operation falls back to PostgreSQL."""
    global _fallback_logged_at
    now = time.monotonic()
    if now - _fallback_logged_at >= FALLBACK_LOG_INTERVAL_SECONDS:
        _fallback_logged_at = now
        logger.warning("Redis %s failed; falling back to PostgreSQL", operation)
