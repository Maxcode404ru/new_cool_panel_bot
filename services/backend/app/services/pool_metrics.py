import asyncio
import logging
import time


from app.database import engine

logger = logging.getLogger(__name__)

SAMPLE_INTERVAL_SECONDS = 30.0
SATURATION_RATIO = 0.8


class PoolMetrics:
    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self.checkout_timeouts = 0
        self.peak_in_use = 0
        self._peak_since = time.monotonic()

    def record_checkout_timeout(self) -> None:
        self.checkout_timeouts += 1

    def snapshot(self) -> dict[str, int]:
        pool = engine.pool
        try:
            in_use = pool.checkedout()
            capacity = pool.size() + pool._max_overflow
            available = pool.checkedin()
        except AttributeError:
            return {}
        return {
            "in_use": in_use,
            "available": available,
            "capacity": capacity,
            "peak_in_use": self.peak_in_use,
            "checkout_timeouts": self.checkout_timeouts,
        }

    async def _run(self) -> None:
        while True:
            try:
                await asyncio.sleep(SAMPLE_INTERVAL_SECONDS)
                stats = self.snapshot()
                if not stats:
                    continue
                self.peak_in_use = max(self.peak_in_use, stats["in_use"])
                capacity = stats["capacity"] or 1
                if stats["in_use"] >= capacity * SATURATION_RATIO:
                    logger.warning(
                        "Database pool under pressure: %d of %d connections in use "
                        "(peak %d, checkout timeouts %d). Requests will start waiting "
                        "up to DB_POOL_TIMEOUT_SECONDS before failing.",
                        stats["in_use"], capacity, self.peak_in_use, self.checkout_timeouts,
                    )
                elif self.checkout_timeouts:
                    logger.info(
                        "Database pool: %d of %d in use, peak %d, %d checkout timeouts "
                        "since start",
                        stats["in_use"], capacity, self.peak_in_use, self.checkout_timeouts,
                    )
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 — observability must not take the app down
                logger.debug("Pool metrics sample failed", exc_info=True)

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run())

    def stop(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()
        self._task = None


pool_metrics = PoolMetrics()

