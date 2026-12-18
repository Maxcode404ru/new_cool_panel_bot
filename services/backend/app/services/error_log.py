import asyncio
import logging
import threading

from app.config import settings
from app.logging_setup import _LogContextFilter, log_formatter
from app.services import notify

_logger = logging.getLogger(__name__)


class _ErrorBuffer:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._lines: list[str] = []
        self._type_counts: dict[str, int] = {}

    def add(self, logger_name: str, line: str) -> None:
        with self._lock:
            self._lines.append(line)
            self._type_counts[logger_name] = self._type_counts.get(logger_name, 0) + 1

    def drain(self) -> tuple[list[str], dict[str, int]]:
        with self._lock:
            lines, counts = self._lines, self._type_counts
            self._lines, self._type_counts = [], {}
            return lines, counts


_buffer = _ErrorBuffer()


class ErrorCaptureHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.ERROR)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            line = self.format(record)
        except Exception:
            line = record.getMessage()
        _buffer.add(record.name, line)


class _ErrorReporter:
    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._handler: ErrorCaptureHandler | None = None
        self._category = "Backend"

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(max(settings.error_report_interval_minutes, 1) * 60)
            lines, counts = _buffer.drain()
            if not lines:
                continue
            try:
                await notify.notify_error_report(
                    category=self._category,
                    type_counts=counts,
                    total=len(lines),
                    raw_log_text="\n".join(lines),
                )
            except Exception as exc:
                _logger.warning("Failed to send error report: %s", exc)

    def start(self, category: str = "Backend") -> None:
        self._category = category
        self._handler = ErrorCaptureHandler()
        self._handler.setFormatter(log_formatter())
        self._handler.addFilter(_LogContextFilter())
        logging.getLogger().addHandler(self._handler)
        self._task = asyncio.create_task(self._loop())

    def stop(self) -> None:
        if self._handler is not None:
            logging.getLogger().removeHandler(self._handler)
            self._handler = None
        if self._task and not self._task.done():
            self._task.cancel()


error_reporter = _ErrorReporter()
