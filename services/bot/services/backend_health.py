"""Shared backend-outage state for probes, startup and request logging."""

import logging
import time

logger = logging.getLogger("bot.backend")

OUTAGE_WARNING_AFTER_SECONDS = 5 * 60.0
OUTAGE_WARNING_COOLDOWN_SECONDS = 15 * 60.0


class BackendOutageMonitor:
    """Track one outage across every backend consumer.

    ``note_failure`` returns the level the caller should use: ``INFO`` while a
    transient failure is still below the threshold and ``WARNING`` once per
    cooldown for a sustained outage. ``note_success`` resets the state and logs
    one recovery line with the observed duration.
    """

    def __init__(
        self,
        warning_after: float = OUTAGE_WARNING_AFTER_SECONDS,
        cooldown: float = OUTAGE_WARNING_COOLDOWN_SECONDS,
    ) -> None:
        self.warning_after = warning_after
        self.cooldown = cooldown
        self.reset()

    def reset(self) -> None:
        self._started_at: float | None = None
        self._last_warning_at: float | None = None
        self._failures = 0
        self._last_source = "unknown"
        self._last_kind = "unknown"

    def note_failure(self, source: str, exc: BaseException) -> int:
        now = time.monotonic()
        if self._started_at is None:
            self._started_at = now
        self._failures += 1
        self._last_source = source
        self._last_kind = type(exc).__name__
        elapsed = now - self._started_at
        if elapsed >= self.warning_after and (
            self._last_warning_at is None
            or now - self._last_warning_at >= self.cooldown
        ):
            self._last_warning_at = now
            return logging.WARNING
        return logging.INFO

    def note_success(self, source: str) -> float | None:
        if self._started_at is None:
            return None
        duration = time.monotonic() - self._started_at
        failures = self._failures
        self.reset()
        logger.info(
            "Backend connection recovered: source=%s outage=%.0fs failures=%d",
            source,
            duration,
            failures,
        )
        return duration


monitor = BackendOutageMonitor()
