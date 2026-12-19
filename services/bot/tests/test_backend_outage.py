import logging

import aiohttp
import pytest

import main
from aiogram.exceptions import TelegramNetworkError
from handlers.payment.common import _send_qr
from services import api, backend_health, runtime_config
from services.backend_health import BackendOutageMonitor
from services.api import ApiHttpError
from services.telegram_session import mark_logged
from utils import error_log
from utils.logging_format import BackendFailureDedupeFilter


def _monitor(monkeypatch):
    clock = {"now": 0.0}
    monitor = BackendOutageMonitor(warning_after=300.0, cooldown=900.0)
    monkeypatch.setattr(backend_health.time, "monotonic", lambda: clock["now"])
    return monitor, clock


def test_transient_failure_is_info_then_sustained_is_one_warning(monkeypatch):
    monitor, clock = _monitor(monkeypatch)
    exc = aiohttp.ClientConnectionError("backend down")

    assert monitor.note_failure("/api/branding", exc) == logging.INFO
    clock["now"] = 299.0
    assert monitor.note_failure("/api/branding", exc) == logging.INFO
    clock["now"] = 300.0
    assert monitor.note_failure("/api/branding", exc) == logging.WARNING
    clock["now"] = 301.0
    assert monitor.note_failure("/api/branding", exc) == logging.INFO
    clock["now"] = 1199.0
    assert monitor.note_failure("/api/branding", exc) == logging.INFO
    clock["now"] = 1200.0
    assert monitor.note_failure("/api/branding", exc) == logging.WARNING


def test_recovery_logs_one_info_with_duration(monkeypatch, caplog):
    monitor, clock = _monitor(monkeypatch)
    exc = aiohttp.ClientConnectionError("backend down")

    monitor.note_failure("/api/branding", exc)
    clock["now"] = 420.0

    with caplog.at_level(logging.INFO, logger="bot.backend"):
        assert monitor.note_success("api") == 420.0
        assert monitor.note_success("api") is None

    records = [record for record in caplog.records if record.name == "bot.backend"]
    assert len(records) == 1
    assert "recovered" in records[0].message
    assert "outage=420s" in records[0].message


def test_provider_502_is_not_backend_unavailable():
    provider = ApiHttpError(502, "/api/payments/2328pay/create", "payment_provider_error", "E2023")
    generic = ApiHttpError(502, "/api/payments/2328pay/create", "bad gateway")
    maintenance = ApiHttpError(503, "/api/users/1", "maintenance_active")

    assert api.is_payment_provider_error(provider) is True
    assert api.is_backend_unavailable(provider) is False
    assert api.is_backend_unavailable(generic) is True
    assert api.is_backend_unavailable(maintenance) is False


def test_provider_502_has_a_safe_log_representation():
    exc = ApiHttpError(502, "/api/payments/2328pay/create", "payment_provider_error", "E2023")

    assert str(exc) == "HTTP 502 [payment_provider_error] [E2023]"


def test_dedupe_filter_drops_handler_duplicate_of_logged_backend_failure():
    exc = ApiHttpError(503, "/api/users/1", "service_unavailable")
    exc._ttxvpn_backend_logged = True
    record = logging.LogRecord(
        name="handlers.menu",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg="get_user failed: %s",
        args=(exc,),
        exc_info=None,
    )

    assert BackendFailureDedupeFilter().filter(record) is False


def test_unmarked_backend_failure_is_downgraded_to_warning():
    record = logging.LogRecord(
        name="handlers.menu",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg="branding failed: %s",
        args=(ApiHttpError(502, "/api/branding", "invalid_branding_response"),),
        exc_info=None,
    )

    assert BackendFailureDedupeFilter().filter(record) is True
    assert record.levelno == logging.WARNING
    assert record.levelname == "WARNING"


async def test_user_handler_backend_failure_goes_to_warning_report_not_error(
    monkeypatch,
):
    error_log._buffer.clear()
    error_log._warning_buffer.clear()
    error_log._warning_buffer.add("handlers.menu", "existing")
    reporter = error_log.ErrorReporter()
    reporter.start()
    logger = logging.getLogger("handlers.menu")
    exc = ApiHttpError(503, "/api/users/1", "service_unavailable")

    monkeypatch.setattr(backend_health.monitor, "warning_after", 0.0)
    try:
        await api._note_backend_failure("/api/users/1", exc)
        logger.error("get_user failed: %s", exc)

        errors, _ = error_log._buffer.snapshot()
        warnings, _ = error_log._warning_buffer.snapshot()
        assert errors == []
        assert any("Backend request failed" in item.text for item in warnings)
        assert all("get_user failed" not in item.text for item in warnings)
    finally:
        reporter.stop()
        error_log._buffer.clear()
        error_log._warning_buffer.clear()


def test_success_resets_the_connector_failure_counter(monkeypatch):
    monkeypatch.setattr(api, "_consecutive_connector_failures", 2)

    api._note_backend_success()

    assert api._consecutive_connector_failures == 0


async def test_repeated_connector_failures_reset_the_shared_session(monkeypatch):
    class _Session:
        def get(self, *args, **kwargs):
            raise aiohttp.ClientOSError("connection reset")

    close_calls = []

    async def close_session():
        close_calls.append(True)

    monkeypatch.setattr(api, "_get_session", lambda: _Session())
    monkeypatch.setattr(api, "close_session", close_session)
    monkeypatch.setattr(api, "_consecutive_connector_failures", 0)

    for _ in range(3):
        with pytest.raises(aiohttp.ClientOSError):
            await api._get("/api/example")

    assert close_calls == [True]


async def test_request_timeouts_are_explicit(monkeypatch):
    class _Response:
        status = 200
        headers = {}

        async def json(self):
            return {
                "name": "Brand",
                "public_origin": "https://cabinet.example",
                "stars_min_amount": 1,
                "heartbeat_interval_seconds": 60,
            }

    class _RequestContext:
        def __init__(self, response):
            self.response = response

        async def __aenter__(self):
            return self.response

        async def __aexit__(self, exc_type, exc, tb):
            return False

    class _Session:
        def __init__(self):
            self.options = []

        def get(self, *args, **kwargs):
            self.options.append(kwargs)
            return _RequestContext(_Response())

        def post(self, *args, **kwargs):
            self.options.append(kwargs)
            return _RequestContext(_Response())

    session = _Session()
    monkeypatch.setattr(api, "_get_session", lambda: session)
    monkeypatch.setattr(api, "_branding_name_cache", None)
    monkeypatch.setattr(api, "_branding_name_cached_at", 0.0)

    await api.get_bot_settings()
    await api.get_branding_name()
    await api.get_plans()
    await api.create_pay2328_invoice(1, 2)

    assert [options["timeout"].total for options in session.options] == [5, 5, 15, 30]


async def test_startup_contracts_retry_transient_unavailability(monkeypatch):
    calls = []

    async def branding():
        calls.append("branding")
        if len(calls) == 1:
            raise aiohttp.ClientConnectionError("backend down")
        return "Brand"

    async def load():
        calls.append("settings")
        return runtime_config.BotRuntimeSettings(1, 30)

    monkeypatch.setattr(main.api, "get_branding_name", branding)
    monkeypatch.setattr(main.api, "get_cached_public_origin", lambda: "https://cabinet.example")
    monkeypatch.setattr(main.runtime_config, "load", load)
    monkeypatch.setattr(main.asyncio, "sleep", _no_sleep)

    await main._load_startup_contracts()

    assert calls == ["branding", "branding", "settings"]


async def test_startup_contracts_fail_closed_after_window(monkeypatch):
    async def unavailable():
        raise aiohttp.ClientConnectionError("backend down")

    monkeypatch.setattr(main.api, "get_branding_name", unavailable)
    monkeypatch.setattr(main, "_STARTUP_RETRY_WINDOW_SECONDS", 0.0)

    with pytest.raises(main.StartupContractError):
        await main._load_startup_contracts()


async def _no_sleep(_seconds):
    return None


def test_loop_timeout_uses_shared_threshold_instead_of_immediate_warning(
    monkeypatch, caplog,
):
    monkeypatch.setattr(backend_health.monitor, "warning_after", 300.0)
    clock = {"now": 0.0}
    monkeypatch.setattr(backend_health.time, "monotonic", lambda: clock["now"])

    with caplog.at_level(logging.INFO, logger="main"):
        main._log_backend_loop_failure("Backend branding refresh failed", TimeoutError())

    records = [record for record in caplog.records if record.name == "main"]
    assert [record.levelno for record in records] == [logging.INFO]

    clock["now"] = 300.0
    with caplog.at_level(logging.INFO, logger="main"):
        main._log_backend_loop_failure("Backend branding refresh failed", TimeoutError())

    records = [record for record in caplog.records if record.name == "main"]
    assert records[-1].levelno == logging.WARNING


async def test_qr_photo_failure_does_not_duplicate_logged_transport_warning(caplog):
    class _Target:
        async def answer_photo(self, **kwargs):
            exc = TelegramNetworkError(
                type("_Method", (), {"__api_method__": "sendPhoto"})(),
                "connection reset",
            )
            mark_logged(exc)
            raise exc

    with caplog.at_level(logging.WARNING, logger="handlers.payment.common"):
        await _send_qr(_Target(), {"payment_qr_caption": "QR"}, "aGVsbG8=")

    assert not any(
        "Failed to send QR photo" in record.message
        for record in caplog.records
        if record.name == "handlers.payment.common"
    )
