import logging

from app.config import settings
from app.database import AsyncSessionFactory
from app.services import subscription_abuse
from app.services.worker_lock import singleton_lock
from app.tasks import remnawave_sync

logger = logging.getLogger(__name__)


async def _refresh_ip_cache() -> None:
    if not settings.abuse_refresh_ip_cache:
        return
    async with singleton_lock("scheduler:remnawave_sync") as acquired:
        if not acquired:
            logger.info("Subscription abuse: IP cache refresh skipped; Remnawave sync is running")
            return
        try:
            async with AsyncSessionFactory() as db:
                refreshed = await remnawave_sync._sync_sessions(db)
        except Exception as exc:
            logger.warning("Subscription abuse: IP cache refresh failed, using the last snapshot: %s", exc)
            return
    if not refreshed:
        logger.warning("Subscription abuse: IP cache refresh was incomplete, using the last snapshot")


async def run_subscription_abuse_check() -> None:
    if not settings.abuse_check_enabled:
        return
    await _refresh_ip_cache()
    async with AsyncSessionFactory() as db:
        created, resolved, notified = await subscription_abuse.check_subscription_abuse(db)
    if created or resolved or notified:
        logger.info(
            "Subscription abuse check: created=%d resolved=%d notified=%d window_minutes=%d",
            created, resolved, notified, settings.abuse_ip_window_minutes,
        )
