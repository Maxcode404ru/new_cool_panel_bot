import logging

from app.database import AsyncSessionFactory
from app.services.rate_limit import cleanup_rate_limit_counters

logger = logging.getLogger(__name__)


async def run_rate_limit_cleanup() -> None:
    async with AsyncSessionFactory() as db:
        deleted = await cleanup_rate_limit_counters(db)
    if deleted:
        logger.info("Removed %d expired rate-limit counters", deleted)
