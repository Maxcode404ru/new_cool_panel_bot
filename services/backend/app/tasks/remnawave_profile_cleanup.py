import logging

from app.services.remnawave_profile_cleanup import process_remnawave_profile_cleanups

logger = logging.getLogger(__name__)


async def run_remnawave_profile_cleanup() -> dict[str, int]:
    try:
        counts = await process_remnawave_profile_cleanups()
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "Remnawave profile cleanup tick failed: %s", type(exc).__name__
        )
        return {}
    if any(counts.get(key, 0) for key in ("deleted", "already_absent", "retried", "blocked")):
        logger.info(
            "Remnawave profile cleanup: deleted=%d already_absent=%d retried=%d blocked=%d",
            counts.get("deleted", 0),
            counts.get("already_absent", 0),
            counts.get("retried", 0),
            counts.get("blocked", 0),
        )
    return counts
