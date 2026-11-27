import logging
from datetime import datetime, timezone


class UtcFormatter(logging.Formatter):
    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:
        return datetime.fromtimestamp(record.created, timezone.utc).isoformat(
            timespec="milliseconds"
        )


def _safe_exception_text(exc: BaseException) -> str:
    from services.api import (
        ApiCooldownError,
        ApiDeviceAddonError,
        ApiHttpError,
        ApiInsufficientBalanceError,
    )

    if isinstance(
        exc,
        (ApiCooldownError, ApiDeviceAddonError, ApiHttpError, ApiInsufficientBalanceError),
    ):
        return str(exc)
    return type(exc).__name__


class SafeExceptionFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(
                _safe_exception_text(value) if isinstance(value, BaseException) else value
                for value in record.args
            )
        elif isinstance(record.args, dict):
            record.args = {
                key: _safe_exception_text(value) if isinstance(value, BaseException) else value
                for key, value in record.args.items()
            }
        return True
