import asyncio
import json
import logging
import threading
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone

from services import api, backend_health
from utils.logging_format import (
    BackendFailureDedupeFilter,
    SafeExceptionFilter,
    UtcFormatter,
)

_logger = logging.getLogger(__name__)

MAX_BUFFER_LINES = 5000
MAX_REPORT_LINES = 5000
MAX_LINE_CHARS = 8000
MAX_LOGGER_NAME_CHARS = 200
MAX_COUNT_KEYS = 200
REPORT_INTERVAL_SECONDS = 5 * 60


@dataclass(frozen=True)
class _CapturedLine:
    logger_name: str
    text: str
    created_at: datetime


class _ErrorBuffer:
    def __init__(self, max_lines: int = MAX_BUFFER_LINES) -> None:
        self._max_lines = max_lines
        self._lock = threading.Lock()
        self._lines: deque[_CapturedLine] = deque()
        self._dropped_lines = 0

    def add(self, logger_name: str, line: str) -> None:
        item = _CapturedLine(
            logger_name=(logger_name or "unknown")[:MAX_LOGGER_NAME_CHARS],
            text=str(line)[:MAX_LINE_CHARS],
            created_at=datetime.now(timezone.utc),
        )
        with self._lock:
            if len(self._lines) >= self._max_lines:
                self._lines.popleft()
                self._dropped_lines += 1
            self._lines.append(item)

    def snapshot(self) -> tuple[list[_CapturedLine], int]:
        with self._lock:
            return list(self._lines), self._dropped_lines

    def acknowledge(self, items: list[_CapturedLine], dropped_lines: int = 0) -> None:
        if not items and not dropped_lines:
            return
        item_ids = {id(item) for item in items}
        with self._lock:
            self._lines = deque(
                item for item in self._lines if id(item) not in item_ids
            )
            self._dropped_lines = max(0, self._dropped_lines - dropped_lines)

    def clear(self) -> None:
        with self._lock:
            self._lines.clear()
            self._dropped_lines = 0


_buffer = _ErrorBuffer()
_warning_buffer = _ErrorBuffer()


class _ExcludeReporterLogs(logging.Filter):
    """Prevent delivery warnings from feeding the next warning report."""

    def filter(self, record: logging.LogRecord) -> bool:
        return record.name != _logger.name


class _WarningOnlyFilter(logging.Filter):
    """Keep warning records in the warning report instead of duplicating them."""

    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno == logging.WARNING


class _ErrorOnlyFilter(logging.Filter):
    """Keep error and critical records in the error report."""

    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno >= logging.ERROR


class ErrorCaptureHandler(logging.Handler):
    def __init__(self, level: int = logging.ERROR, buffer: _ErrorBuffer | None = None) -> None:
        super().__init__(level=level)
        self._buffer = buffer or _buffer

    def emit(self, record: logging.LogRecord) -> None:
        try:
            line = self.format(record)
        except Exception:
            line = record.getMessage()
        self._buffer.add(record.name, line)


def _counts(items: list[_CapturedLine]) -> dict[str, int]:
    counts: dict[str, int] = {}
    overflow = 0
    for item in items:
        name = item.logger_name or "unknown"
        if name in counts:
            counts[name] += 1
        elif len(counts) < MAX_COUNT_KEYS - 1:
            counts[name] = 1
        else:
            overflow += 1
    if overflow:
        counts["__other__"] = overflow
    return counts


def _payload(
    items: list[_CapturedLine], dropped_lines: int, *, warnings: bool = False,
) -> dict:
    payload = {
        "service": "bot",
        "window_started_at": items[0].created_at.isoformat(),
        "window_ended_at": items[-1].created_at.isoformat(),
        "dropped_lines": dropped_lines,
    }
    if warnings:
        payload["warning_counts"] = _counts(items)
        payload["warnings"] = [item.text for item in items]
    else:
        payload["counts"] = _counts(items)
        payload["lines"] = [item.text for item in items]
    return payload


def _payload_size(payload: dict) -> int:
    return len(json.dumps(payload).encode("utf-8"))


def _report_delivery_unavailable(exc: BaseException) -> bool:
    return api.is_backend_unavailable(exc) or (
        isinstance(exc, api.ApiHttpError) and exc.status in {502, 503, 504}
    )


def _batches(
    items: list[_CapturedLine], dropped_lines: int, *, warnings: bool = False,
) -> list[tuple[list[_CapturedLine], dict]]:
    result: list[tuple[list[_CapturedLine], dict]] = []
    current: list[_CapturedLine] = []
    for item in items[:MAX_REPORT_LINES]:
        candidate = current + [item]
        candidate_payload = _payload(
            candidate, dropped_lines if not result else 0, warnings=warnings,
        )
        if current and _payload_size(candidate_payload) > api.ERROR_REPORT_MAX_BODY_BYTES:
            current_payload = _payload(
                current, dropped_lines if not result else 0, warnings=warnings,
            )
            result.append((current, current_payload))
            current = [item]
            continue
        current = candidate
    if current:
        current_payload = _payload(
            current, dropped_lines if not result else 0, warnings=warnings,
        )
        result.append((current, current_payload))
    return result


class ErrorReporter:
    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._handlers: list[ErrorCaptureHandler] = []
        self._flush_lock = asyncio.Lock()

    async def _flush_buffer(self, buffer: _ErrorBuffer, *, warnings: bool) -> bool:
        items, dropped_lines = buffer.snapshot()
        if not items:
            return True

        for batch_items, payload in _batches(items, dropped_lines, warnings=warnings):
            try:
                await api.report_error_batch(payload)
            except Exception as exc:
                kind = "warning" if warnings else "error"
                if _report_delivery_unavailable(exc):
                    level = backend_health.monitor.note_failure("error_report", exc)
                    _logger.log(
                        level,
                        "Bot %s report delivery is temporarily unavailable",
                        kind,
                    )
                else:
                    _logger.warning(
                        "Bot %s report was rejected: %s", kind, type(exc).__name__,
                    )
                    buffer.acknowledge(
                        batch_items,
                        dropped_lines if payload["dropped_lines"] else 0,
                    )
                return False
            buffer.acknowledge(
                batch_items,
                dropped_lines if payload["dropped_lines"] else 0,
            )
        return True

    async def flush_once(self) -> bool:
        async with self._flush_lock:
            errors_delivered = await self._flush_buffer(_buffer, warnings=False)
            warnings_delivered = await self._flush_buffer(_warning_buffer, warnings=True)
            return errors_delivered and warnings_delivered

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(REPORT_INTERVAL_SECONDS)
            await self.flush_once()

    def start(self) -> None:
        if self._task and not self._task.done():
            return
        root = logging.getLogger()
        for level, buffer in (
            (logging.ERROR, _buffer),
            (logging.WARNING, _warning_buffer),
        ):
            handler = ErrorCaptureHandler(level=logging.WARNING, buffer=buffer)
            handler.addFilter(BackendFailureDedupeFilter())
            handler.addFilter(SafeExceptionFilter())
            handler.addFilter(_ExcludeReporterLogs())
            if level == logging.WARNING:
                handler.addFilter(_WarningOnlyFilter())
            else:
                handler.addFilter(_ErrorOnlyFilter())
            handler.setFormatter(
                UtcFormatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
            )
            root.addHandler(handler)
            self._handlers.append(handler)
        self._task = asyncio.create_task(self._loop())

    def stop(self) -> None:
        root = logging.getLogger()
        for handler in self._handlers:
            root.removeHandler(handler)
        self._handlers.clear()
        if self._task and not self._task.done():
            self._task.cancel()
        self._task = None


error_reporter = ErrorReporter()
