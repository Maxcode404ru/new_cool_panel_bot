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


def _record_exception(record: logging.LogRecord) -> BaseException | None:
    if record.exc_info and record.exc_info[1] is not None:
        return record.exc_info[1]
    if isinstance(record.args, tuple):
        return next(
            (value for value in record.args if isinstance(value, BaseException)),
            None,
        )
    if isinstance(record.args, dict):
        return next(
            (value for value in record.args.values() if isinstance(value, BaseException)),
            None,
        )
    return None


def _was_logged_by_api(record: logging.LogRecord) -> bool:
    if getattr(record, "_ttxvpn_backend_logged", False):
        return True
    exc = _record_exception(record)
    return bool(exc is not None and getattr(exc, "_ttxvpn_backend_logged", False))


class SafeExceptionFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        exc = _record_exception(record)
        if exc is not None and getattr(exc, "_ttxvpn_backend_logged", False):
            # Preserve the dedupe marker for handlers that run after this
            # filter has already replaced exception arguments with safe text.
            record._ttxvpn_backend_logged = True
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


class BackendFailureDedupeFilter(logging.Filter):
    """Drop records already emitted by the API client; downgrade other backend failures."""

    def filter(self, record: logging.LogRecord) -> bool:
        if _was_logged_by_api(record):
            return False
        if record.levelno == logging.ERROR:
            exc = _record_exception(record)
            if exc is not None:
                from services.api import is_backend_unavailable

                if is_backend_unavailable(exc):
                    record.levelno = logging.WARNING
                    record.levelname = "WARNING"
        return True
