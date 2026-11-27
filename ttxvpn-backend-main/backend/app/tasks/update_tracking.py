import logging

from app.services.update_tracking import run_update_checks

logger = logging.getLogger(__name__)


async def run_update_tracking() -> None:
    try:
        await run_update_checks()
    except Exception:
        logger.exception("Update tracking tick failed")
