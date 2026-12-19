import logging
import re
import threading
import time
from datetime import datetime, time as dt_time, timezone
from logging.handlers import WatchedFileHandler
from pathlib import Path

from app.services import error_codes


LOG_FORMAT = "%(asctime)s | %(levelname)s | %(service)s | %(name)s | %(error_number)s | %(message)s"
LOG_DATE_FORMAT = "%H:%M:%S %d.%m.%Y"
SERVICE_BACKEND = "backend"
SERVICE_FRONTEND = "frontend"
SERVICE_BOT = "bot"
SERVICE_NAMES = (SERVICE_BACKEND, SERVICE_FRONTEND, SERVICE_BOT)
_REMOTE_LOG_LOCK = threading.Lock()


def log_formatter() -> logging.Formatter:
    formatter = logging.Formatter(LOG_FORMAT, datefmt=LOG_DATE_FORMAT)
    formatter.converter = time.gmtime
    return formatter


def parse_rotation_time(value: str) -> dt_time:
    try:
        h, m = map(int, value.split(":"))
        return dt_time(h, m)
    except Exception:
        return dt_time(0, 0)


class _LogContextFilter(logging.Filter):
    def __init__(self, service: str = SERVICE_BACKEND) -> None:
        self.service = service

    def filter(self, record: logging.LogRecord) -> bool:
        if not getattr(record, "service", None):
            record.service = self.service
        if not getattr(record, "error_number", None):
            number = error_codes.number_from_text(record.getMessage())
            record.error_number = number or "-"
        return True


class _LevelFilter(logging.Filter):
    def __init__(self, min_level: int, max_level: int = logging.CRITICAL):
        self.min_level = min_level
        self.max_level = max_level

    def filter(self, record: logging.LogRecord) -> bool:
        return self.min_level <= record.levelno <= self.max_level


class _PaymentFilter(logging.Filter):
    _PAYMENT_MODULES = {"app.api.v1.payments", "app.api.v1.webhooks", "app.services.heleket",
                        "app.services.platega", "app.services.moxin", "app.services.pay2328",
                        "app.services.cispay", "app.services.anore", "app.services.rollypay",
                        "app.api.v1.me_2328pay", "app.api.v1.me_anore",
                        "app.api.v1.me_rollypay", "app.api.v1.payments_rollypay",
                        "app.services.payment_invoice", "app.services.payment_checker", "app.services.user_service", "payment"}

    def filter(self, record: logging.LogRecord) -> bool:
        name = record.name.lower()
        return any(m in name for m in self._PAYMENT_MODULES)


_TOKEN_RE = re.compile(r"(/bot)\d+:[\w-]+")
_QUERY_TOKEN_RE = re.compile(r"([?&]token=)[^&#\s\"]*", re.IGNORECASE)
_QR_QUERY_RE = re.compile(r"(/api/branding/qr/?\?)[^ \"]*", re.IGNORECASE)
_REDACTIONS = (
    (_TOKEN_RE, r"\1<redacted>"),
    (_QUERY_TOKEN_RE, r"\1<redacted>"),
    (_QR_QUERY_RE, r"\1<redacted>"),
)


def _redact_text(text: str) -> str:
    for pattern, replacement in _REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


def _redact_token(value):
    if isinstance(value, str):
        return _redact_text(value)
    text = str(value)
    redacted = _redact_text(text)
    return redacted if redacted != text else value


class _TokenRedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = _redact_text(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(_redact_token(a) for a in record.args)
        return True


def configure_httpx_redaction() -> None:
    logging.getLogger("httpx").addFilter(_TokenRedactFilter())


def configure_access_log_redaction() -> None:
    logging.getLogger("uvicorn.access").addFilter(_TokenRedactFilter())


def configure_scheduler_job_logging() -> None:
    logging.getLogger("apscheduler.executors.default").setLevel(logging.WARNING)


def install_log_context(service: str = SERVICE_BACKEND) -> None:
    service = service if service in SERVICE_NAMES else SERVICE_BACKEND
    context_filter = _LogContextFilter(service)
    for handler in logging.getLogger().handlers:
        if not any(isinstance(item, _LogContextFilter) for item in handler.filters):
            handler.addFilter(context_filter)


def log_file_names(settings) -> list[str]:
    return [
        settings.log_info_file,
        settings.log_warning_file,
        settings.log_error_file,
        settings.log_payment_file,
        settings.log_frontend_file,
        settings.log_bot_file,
    ]


def log_files_by_service(settings) -> dict[str, list[str]]:
    return {
        SERVICE_BACKEND: [
            settings.log_info_file,
            settings.log_warning_file,
            settings.log_error_file,
            settings.log_payment_file,
        ],
        SERVICE_FRONTEND: [settings.log_frontend_file],
        SERVICE_BOT: [settings.log_bot_file],
    }


def _make_handler(filepath: str, level_filter: logging.Filter) -> WatchedFileHandler:
    Path(filepath).parent.mkdir(parents=True, exist_ok=True)
    handler = WatchedFileHandler(filepath, encoding="utf-8")
    handler.setFormatter(log_formatter())
    handler.addFilter(_LogContextFilter())
    handler.addFilter(level_filter)
    return handler


def setup_file_logging(settings) -> None:
    log_dir = Path(settings.log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    for handler in root.handlers:
        if not any(isinstance(item, _LogContextFilter) for item in handler.filters):
            handler.addFilter(_LogContextFilter())

    root.addHandler(_make_handler(
        str(log_dir / settings.log_info_file), _LevelFilter(logging.INFO, logging.WARNING),
    ))
    root.addHandler(_make_handler(
        str(log_dir / settings.log_warning_file), _LevelFilter(logging.WARNING, logging.WARNING),
    ))
    root.addHandler(_make_handler(
        str(log_dir / settings.log_error_file), _LevelFilter(logging.ERROR),
    ))
    root.addHandler(_make_handler(
        str(log_dir / settings.log_payment_file), _PaymentFilter(),
    ))
    logging.getLogger(__name__).info(
        "File logging enabled: dir=%s, daily backup at 00:00 UTC", log_dir,
    )


def service_log_file(settings, service: str) -> str:
    if service == SERVICE_FRONTEND:
        return settings.log_frontend_file
    if service == SERVICE_BOT:
        return settings.log_bot_file
    return settings.log_info_file


def write_service_log(settings, service: str, level: str, lines: list[str]) -> None:
    if service not in SERVICE_NAMES or not lines:
        return
    path = Path(settings.log_dir) / service_log_file(settings, service)
    path.parent.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime(LOG_DATE_FORMAT)
    with _REMOTE_LOG_LOCK:
        with path.open("a", encoding="utf-8") as handle:
            for line in lines:
                number = error_codes.number_from_text(line) or "-"
                handle.write(
                    f"{timestamp} | {level.upper()} | {service} | remote | {number} | "
                    f"{line.rstrip()}\n"
                )
