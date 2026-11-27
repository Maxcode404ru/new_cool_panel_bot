import logging

from app.database import AsyncSessionFactory
from app.services import autopay

logger = logging.getLogger(__name__)


async def run_autopay_tick() -> None:
    async with AsyncSessionFactory() as db:
        try:
            await autopay.run_tick(db)
        except Exception:
            logger.exception("autopay tick failed")
