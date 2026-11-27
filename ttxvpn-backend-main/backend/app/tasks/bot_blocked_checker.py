import asyncio
import logging
from datetime import datetime, timezone

from sqlalchemy import select, update

from app.config import settings
from app.database import AsyncSessionFactory
from app.models import User
from app.services import telegram_notify

logger = logging.getLogger(__name__)


async def run_bot_blocked_check() -> None:
    async with AsyncSessionFactory() as db:
        cleared_result = await db.execute(
            update(User)
            .where(User.telegram_id.is_(None), User.bot_blocked_at.isnot(None))
            .values(bot_blocked_at=None)
        )
        result = await db.execute(
            select(User.id, User.telegram_id, User.bot_blocked_at).where(User.telegram_id.isnot(None))
        )
        rows = result.all()
        changed = cleared_result.rowcount or 0
        await db.commit()

    if not settings.bot_token:
        logger.info(
            "Bot-blocked check skipped: BOT_TOKEN is not set; cleared %d stale unlinked statuses",
            changed,
        )
        return

    batch_size = settings.bot_blocked_check_batch_size
    batch_window = settings.bot_blocked_check_batch_delay_seconds
    stagger_seconds = batch_window / batch_size if batch_size else 0
    logger.info("Bot-blocked check: probing %d users (batch=%d)", len(rows), batch_size)

    unclassified = 0
    sample_detail: str | None = None
    for i in range(0, len(rows), batch_size):
        batch = rows[i:i + batch_size]
        tasks = []
        for row in batch:
            tasks.append(asyncio.create_task(telegram_notify.probe_user_reachability(row.telegram_id)))
            if stagger_seconds:
                await asyncio.sleep(stagger_seconds)
        probes = await asyncio.gather(*tasks)

        async with AsyncSessionFactory() as db:
            for row, probe in zip(batch, probes):
                reachable = probe.reachable
                if not probe.classified:
                    unclassified += 1
                    sample_detail = sample_detail or probe.detail
                was_blocked = row.bot_blocked_at is not None
                if reachable and was_blocked:
                    result = await db.execute(
                        update(User)
                        .where(
                            User.id == row.id,
                            User.telegram_id == row.telegram_id,
                            User.bot_blocked_at == row.bot_blocked_at,
                        )
                        .values(bot_blocked_at=None)
                    )
                    changed += result.rowcount or 0
                elif not reachable and not was_blocked:
                    result = await db.execute(
                        update(User)
                        .where(
                            User.id == row.id,
                            User.telegram_id == row.telegram_id,
                            User.bot_blocked_at.is_(None),
                        )
                        .values(bot_blocked_at=datetime.now(timezone.utc))
                    )
                    changed += result.rowcount or 0
            await db.commit()

    if unclassified:
        logger.warning(
            "Bot-blocked check complete: %d status changes, %d unclassified responses treated as reachable "
            "(example: %s)",
            changed, unclassified, sample_detail or "—",
        )
    else:
        logger.info("Bot-blocked check complete: %d status changes", changed)
