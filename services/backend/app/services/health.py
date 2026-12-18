import asyncio
import logging
import time
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import AsyncSessionFactory
from app.models import ServiceHeartbeat
from app.services import remnawave

logger = logging.getLogger(__name__)


class HealthState:
    def __init__(self) -> None:
        self.remnawave_online: bool = False
        self.remnawave_version: str | None = None
        self.remnawave_probe_completed = False
        self.remnawave_last_checked_at: datetime | None = None
        self.remnawave_last_failure_kind: str | None = None
        self.remnawave_consecutive_failures = 0
        self.bot_last_heartbeat_at: float | None = None
        self._task: asyncio.Task | None = None

    def record_bot_heartbeat(self) -> None:
        self.bot_last_heartbeat_at = time.monotonic()
        from app.services.readiness import readiness

        readiness.mark_bot_heartbeat()

    async def record_bot_heartbeat_db(self, db: AsyncSession) -> None:
        now = datetime.now(timezone.utc)
        await db.execute(
            pg_insert(ServiceHeartbeat)
            .values(service="bot", last_seen_at=now)
            .on_conflict_do_update(
                index_elements=[ServiceHeartbeat.service],
                set_={"last_seen_at": now},
            )
        )
        await db.commit()
        self.record_bot_heartbeat()

    @property
    def bot_alive(self) -> bool:
        if self.bot_last_heartbeat_at is None:
            return False
        timeout = settings.bot_heartbeat_interval_seconds * 3
        return (time.monotonic() - self.bot_last_heartbeat_at) < timeout

    async def bot_alive_from_db(self, db: AsyncSession) -> bool:
        last_seen = await db.scalar(
            select(ServiceHeartbeat.last_seen_at).where(ServiceHeartbeat.service == "bot")
        )
        if last_seen is None:
            return False
        return (datetime.now(timezone.utc) - last_seen).total_seconds() < settings.bot_heartbeat_interval_seconds * 3

    async def _loop(self) -> None:
        interval = settings.remnawave_health_check_interval
        while True:
            try:
                online, version = await remnawave.ping()
                self.remnawave_probe_completed = True
                self.remnawave_last_checked_at = datetime.now(timezone.utc)
                if online != self.remnawave_online:
                    if online:
                        logger.info("Remnawave is back ONLINE (v%s)", version)
                    else:
                        logger.warning(
                            "Remnawave went OFFLINE: kind=%s consecutive_failures=%d",
                            remnawave.last_ping_failure_kind() or "unavailable",
                            self.remnawave_consecutive_failures + 1,
                        )
                self.remnawave_online = online
                self.remnawave_version = version
                if online:
                    self.remnawave_last_failure_kind = None
                    self.remnawave_consecutive_failures = 0
                else:
                    self.remnawave_last_failure_kind = remnawave.last_ping_failure_kind() or "unavailable"
                    self.remnawave_consecutive_failures += 1
                if online:
                    try:
                        async with AsyncSessionFactory() as db:
                            now = datetime.now(timezone.utc)
                            await db.execute(
                                pg_insert(ServiceHeartbeat)
                                .values(service="remnawave", last_seen_at=now)
                                .on_conflict_do_update(
                                    index_elements=[ServiceHeartbeat.service],
                                    set_={"last_seen_at": now},
                                )
                            )
                            await db.commit()
                    except Exception as exc:
                        logger.warning("Failed to persist Remnawave health state: %s", exc)
            except Exception as exc:
                logger.error("Health check loop error: %s", exc)
                self.remnawave_probe_completed = True
                self.remnawave_last_checked_at = datetime.now(timezone.utc)
                self.remnawave_online = False
                self.remnawave_last_failure_kind = "health_check"
                self.remnawave_consecutive_failures += 1
            await asyncio.sleep(interval)

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())
        logger.info(
            "Remnawave health checker started (interval: %ds)",
            settings.remnawave_health_check_interval,
        )

    async def stop(self) -> None:
        task = self._task
        self._task = None
        if task is not None and not task.done():
            task.cancel()
        if task is not None:
            await asyncio.gather(task, return_exceptions=True)


health = HealthState()
