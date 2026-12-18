import asyncio
import logging
import signal
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import text

from app.database import AsyncSessionFactory

logger = logging.getLogger(__name__)

_DB_CHECK_TTL_SECONDS = 2.0
_DB_CHECK_TIMEOUT_SECONDS = 2.0


@dataclass
class _DatabaseProbe:
    checked_at: float
    healthy: bool
    detail: str | None


class ReadinessState:
    def __init__(self) -> None:
        self._started = False
        self._draining = False
        self._drain_started_at: float | None = None
        self._drain_callbacks: list[Callable[[], None]] = []
        self._probe: _DatabaseProbe | None = None
        self._bot_heartbeat_seen = False
        self._started_at = datetime.now(timezone.utc)
        self._lock = asyncio.Lock()

    def mark_started(self) -> None:
        self._started = True

    def mark_bot_heartbeat(self) -> None:
        self._bot_heartbeat_seen = True

    def add_drain_callback(self, callback: Callable[[], None]) -> None:
        if callback not in self._drain_callbacks:
            self._drain_callbacks.append(callback)

    def begin_drain(self) -> None:
        if self._draining:
            return
        self._draining = True
        self._drain_started_at = time.monotonic()
        for callback in self._drain_callbacks:
            try:
                callback()
            except Exception:  # noqa: BLE001
                logger.exception("Drain callback %r failed", callback)

    @property
    def draining(self) -> bool:
        return self._draining

    def drain_remaining(self, window_seconds: float) -> float:
        if self._drain_started_at is None:
            return window_seconds
        elapsed = time.monotonic() - self._drain_started_at
        return max(0.0, window_seconds - elapsed)

    @property
    def alive(self) -> bool:
        return True

    async def _bot_heartbeat_since_start(self) -> bool:
        last_seen = None
        timed_out = False
        try:
            async with AsyncSessionFactory() as db:
                try:
                    async with asyncio.timeout(_DB_CHECK_TIMEOUT_SECONDS):
                        result = await db.execute(
                            text(
                                "SELECT last_seen_at FROM service_heartbeats "
                                "WHERE service = 'bot'"
                            )
                        )
                        last_seen = result.scalar_one_or_none()
                except TimeoutError:
                    timed_out = True
        except Exception as exc:  # noqa: BLE001 — the gate remains pending on probe failure
            logger.debug("Bot heartbeat readiness probe failed: %s", exc)
            return False
        if timed_out or last_seen is None:
            return False
        if last_seen.tzinfo is None:
            last_seen = last_seen.replace(tzinfo=timezone.utc)
        return last_seen >= self._started_at

    async def _database_healthy(self) -> tuple[bool, str | None]:
        now = time.monotonic()
        probe = self._probe
        if probe is not None and now - probe.checked_at < _DB_CHECK_TTL_SECONDS:
            return probe.healthy, probe.detail

        async with self._lock:
            probe = self._probe
            if probe is not None and time.monotonic() - probe.checked_at < _DB_CHECK_TTL_SECONDS:
                return probe.healthy, probe.detail
            healthy = True
            detail: str | None = None
            try:
                async with AsyncSessionFactory() as db:
                    try:
                        async with asyncio.timeout(_DB_CHECK_TIMEOUT_SECONDS):
                            await db.execute(text("SELECT 1"))
                    except TimeoutError:
                        healthy, detail = False, "database_timeout"
            except Exception as exc:  # noqa: BLE001 — any failure means not ready
                healthy, detail = False, "database_unavailable"
                logger.warning("Readiness database probe failed: %s", exc)
            self._probe = _DatabaseProbe(time.monotonic(), healthy, detail)
            return healthy, detail

    async def readiness(self) -> tuple[bool, str]:
        if not self._started:
            return False, "starting"
        if self._draining:
            return False, "draining"
        if not self._bot_heartbeat_seen:
            if await self._bot_heartbeat_since_start():
                self._bot_heartbeat_seen = True
            else:
                return False, "bot_heartbeat_pending"
        healthy, detail = await self._database_healthy()
        if not healthy:
            return False, detail or "database_unavailable"
        return True, "ready"


readiness = ReadinessState()


def install_drain_signal_handlers() -> None:
    try:
        loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            previous = signal.getsignal(sig)
        except (ValueError, OSError):  # pragma: no cover
            continue

        def _handler(signum, frame, _previous=previous):
            if loop is not None and not loop.is_closed():
                loop.call_soon_threadsafe(readiness.begin_drain)
            else:
                readiness.begin_drain()
            if callable(_previous):
                _previous(signum, frame)

        try:
            signal.signal(sig, _handler)
        except (ValueError, OSError):  # pragma: no cover
            logger.debug("Could not install drain handler for %s", sig)
