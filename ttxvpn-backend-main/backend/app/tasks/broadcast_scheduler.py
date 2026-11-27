import logging
from datetime import datetime, timezone

from app.database import AsyncSessionFactory
from app.models import Broadcast
from app.services.broadcast import claim_due_broadcasts, dispatch_broadcast
from app.services.broadcast_sync import sync_broadcast_deliveries

logger = logging.getLogger(__name__)


async def run_due_broadcasts() -> None:
    now = datetime.now(timezone.utc)
    async with AsyncSessionFactory() as db:
        for broadcast_id in await claim_due_broadcasts(db, now):
            broadcast = await db.get(Broadcast, broadcast_id)
            if broadcast is None:
                continue
            try:
                await dispatch_broadcast(db, broadcast)
            except Exception:
                logger.exception("Failed to dispatch scheduled broadcast %s", broadcast_id)
                await db.rollback()
                broadcast = await db.get(Broadcast, broadcast_id)
                if broadcast is not None:
                    broadcast.status = "failed"
                    await db.commit()


async def run_broadcast_telegram_sync() -> None:
    async with AsyncSessionFactory() as db:
        await sync_broadcast_deliveries(db)
