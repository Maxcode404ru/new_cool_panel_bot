import logging

from app.database import AsyncSessionFactory
from app.services.ephemeral_retention import cleanup_ephemeral_data

logger = logging.getLogger(__name__)


async def run_ephemeral_cleanup() -> None:
    async with AsyncSessionFactory() as db:
        await cleanup_ephemeral_data(db)
