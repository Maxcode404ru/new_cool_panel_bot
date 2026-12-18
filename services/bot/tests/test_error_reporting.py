import logging
from datetime import datetime, timezone

import aiohttp

from services import api
from services.api import ApiHttpError
from utils import error_log
from utils.logging_format import SafeExceptionFilter, UtcFormatter


class _Response:
    def __init__(self, status: int, body: dict):
        self.status = status
        self._body = body
        self.headers = {}

    async def json(self):
        return self._body


class _RequestContext:
    def __init__(self, response: _Response):
        self.response = response

    async def __aenter__(self):
        return self.response

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _Session:
    def __init__(self, response: _Response):
        self.response = response
        self.requests = []

    def post(self, *args, **kwargs):
        self.requests.append((args, kwargs))
        return _RequestContext(self.response)


def _item(name: str, text: str) -> error_log._CapturedLine:
    return error_log._CapturedLine(name, text, datetime.now(timezone.utc))


def test_error_capture_uses_utc_and_safe_api_error_text():
    error_log._buffer.clear()
    handler = error_log.ErrorCaptureHandler()
    handler.addFilter(SafeExceptionFilter())
    handler.setFormatter(
        UtcFormatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
    )
    record = logging.LogRecord(
        name="services.api",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg="get_user failed: %s",
        args=(ApiHttpError(503, "/api/users/123456", "private response 123456"),),
        exc_info=None,
    )
    record.created = datetime(2026, 11, 12, 9, 8, 7, 123000, tzinfo=timezone.utc).timestamp()

    try:
        handler.handle(record)
        items, _ = error_log._buffer.snapshot()
        assert len(items) == 1
        assert items[0].text == (
            "2026-11-12T09:08:07.123+00:00 | ERROR | services.api | "
            "get_user failed: HTTP 503"
        )
        assert "123456" not in items[0].text
        assert "private response" not in items[0].text

        unexpected = logging.LogRecord(
            name="handlers.menu",
            level=logging.ERROR,
            pathname=__file__,
            lineno=2,
            msg="operation failed: %s",
            args=(RuntimeError("private user data 7654321"),),
            exc_info=None,
        )
        unexpected.created = record.created
        handler.handle(unexpected)
        items, _ = error_log._buffer.snapshot()
        assert items[-1].text.endswith("operation failed: RuntimeError")
        assert "7654321" not in items[-1].text
    finally:
        error_log._buffer.clear()


async def test_warning_only_report_uses_compatible_payload(monkeypatch):
    error_log._buffer.clear()
    error_log._warning_buffer.clear()
    attempts = []

    async def submit(payload):
        attempts.append(payload)
        return {"accepted": True}

    monkeypatch.setattr(api, "report_error_batch", submit)
    reporter = error_log.ErrorReporter()
    error_log._warning_buffer.add("handlers.menu", "temporary backend warning")

    assert await reporter.flush_once() is True
    assert error_log._warning_buffer.snapshot() == ([], 0)
    assert attempts == [{
        "service": "bot",
        "window_started_at": attempts[0]["window_started_at"],
        "window_ended_at": attempts[0]["window_ended_at"],
        "dropped_lines": 0,
        "warning_counts": {"handlers.menu": 1},
        "warnings": ["temporary backend warning"],
    }]
    assert "lines" not in attempts[0]
    assert "counts" not in attempts[0]


def test_error_payload_keeps_the_existing_error_contract():
    payload = error_log._payload([_item("services.api", "failure")], 2)

    assert payload["counts"] == {"services.api": 1}
    assert payload["lines"] == ["failure"]
    assert "warnings" not in payload
    assert "warning_counts" not in payload


def test_warning_payload_respects_the_same_limits():
    items = [_item(f"logger-{index}", "w" * 8000) for index in range(300)]

    batches = error_log._batches(items, dropped_lines=3, warnings=True)

    assert len(batches) > 1
    assert sum(len(batch_items) for batch_items, _ in batches) == len(items)
    assert batches[0][1]["dropped_lines"] == 3
    assert all("warnings" in payload and "warning_counts" in payload for _, payload in batches)
    assert all("lines" not in payload and "counts" not in payload for _, payload in batches)
    assert all(error_log._payload_size(payload) <= 2 * 1024 * 1024 for _, payload in batches)


def test_internal_reporter_warnings_do_not_feed_the_next_report():
    report_filter = error_log._ExcludeReporterLogs()
    internal = logging.LogRecord(
        name="utils.error_log", level=logging.WARNING, pathname=__file__, lineno=1,
        msg="delivery unavailable", args=(), exc_info=None,
    )
    normal = logging.LogRecord(
        name="handlers.menu", level=logging.WARNING, pathname=__file__, lineno=2,
        msg="operation warning", args=(), exc_info=None,
    )

    assert report_filter.filter(internal) is False
    assert report_filter.filter(normal) is True


async def test_error_capture_handlers_keep_warning_and_error_reports_separate():
    error_log._buffer.clear()
    error_log._warning_buffer.clear()
    reporter = error_log.ErrorReporter()
    reporter.start()
    root = logging.getLogger()

    try:
        root.handle(logging.LogRecord(
            name="handlers.menu",
            level=logging.WARNING,
            pathname=__file__,
            lineno=1,
            msg="temporary issue",
            args=(),
            exc_info=None,
        ))
        root.handle(logging.LogRecord(
            name="handlers.menu",
            level=logging.ERROR,
            pathname=__file__,
            lineno=2,
            msg="failed operation",
            args=(),
            exc_info=None,
        ))

        errors, _ = error_log._buffer.snapshot()
        warnings, _ = error_log._warning_buffer.snapshot()
        assert [item.text.rsplit(" | ", 1)[-1] for item in errors] == ["failed operation"]
        assert [item.text.rsplit(" | ", 1)[-1] for item in warnings] == ["temporary issue"]
    finally:
        reporter.stop()
        error_log._buffer.clear()
        error_log._warning_buffer.clear()


async def test_critical_records_stay_in_error_report():
    error_log._buffer.clear()
    error_log._warning_buffer.clear()
    reporter = error_log.ErrorReporter()
    reporter.start()
    root = logging.getLogger()

    try:
        root.handle(logging.LogRecord(
            name="main",
            level=logging.CRITICAL,
            pathname=__file__,
            lineno=1,
            msg="poller stopped",
            args=(),
            exc_info=None,
        ))

        errors, _ = error_log._buffer.snapshot()
        warnings, _ = error_log._warning_buffer.snapshot()
        assert [item.text.rsplit(" | ", 1)[-1] for item in errors] == ["poller stopped"]
        assert warnings == []
    finally:
        reporter.stop()
        error_log._buffer.clear()
        error_log._warning_buffer.clear()


async def test_error_report_submission_uses_internal_endpoint_and_acceptance(monkeypatch):
    session = _Session(_Response(202, {"accepted": True}))
    monkeypatch.setattr(api, "_get_session", lambda: session)

    payload = {
        "service": "bot",
        "counts": {"services.api": 1},
        "lines": ["backend unavailable"],
        "dropped_lines": 0,
    }
    result = await api.report_error_batch(payload)

    assert result == {"accepted": True}
    args, kwargs = session.requests[0]
    assert args[0].endswith("/api/system/errors")
    assert kwargs["json"] == payload
    assert kwargs["headers"] == {
        "X-Internal-Key": api.settings.internal_api_key.get_secret_value(),
    }


async def test_error_report_retry_preserves_lines_until_backend_recovers(monkeypatch):
    error_log._buffer.clear()
    attempts = []
    unavailable = {"value": True}

    async def submit(payload):
        attempts.append(payload)
        if unavailable["value"]:
            raise aiohttp.ClientConnectionError("backend down")
        return {"accepted": True}

    monkeypatch.setattr(api, "report_error_batch", submit)
    reporter = error_log.ErrorReporter()
    error_log._buffer.add("services.api", "first failure")

    assert await reporter.flush_once() is False
    pending, dropped = error_log._buffer.snapshot()
    assert [item.text for item in pending] == ["first failure"]
    assert dropped == 0

    unavailable["value"] = False
    assert await reporter.flush_once() is True
    pending, dropped = error_log._buffer.snapshot()
    assert pending == []
    assert dropped == 0
    assert attempts[0]["lines"] == ["first failure"]
    assert attempts[1]["lines"] == ["first failure"]


def test_error_buffer_counts_oldest_lines_when_capacity_is_exceeded():
    buffer = error_log._ErrorBuffer(max_lines=2)
    buffer.add("first", "one")
    buffer.add("second", "two")
    buffer.add("third", "three")

    pending, dropped = buffer.snapshot()

    assert [item.text for item in pending] == ["two", "three"]
    assert dropped == 1


def test_error_report_batches_respect_backend_limits():
    items = [_item(f"logger-{index}", "x" * 8000) for index in range(300)]

    batches = error_log._batches(items, dropped_lines=4)

    assert len(batches) > 1
    assert sum(len(batch_items) for batch_items, _ in batches) == len(items)
    assert batches[0][1]["dropped_lines"] == 4
    assert all(len(payload["lines"]) <= 5000 for _, payload in batches)
    assert all(len(line) <= 8000 for _, payload in batches for line in payload["lines"])
    assert all(len(payload["counts"]) <= 200 for _, payload in batches)
    assert all(error_log._payload_size(payload) <= 2 * 1024 * 1024 for _, payload in batches)


def test_error_report_overflow_is_acknowledged_after_successful_delivery(monkeypatch):
    buffer = error_log._ErrorBuffer(max_lines=2)
    buffer.add("first", "one")
    buffer.add("second", "two")
    buffer.add("third", "three")
    items, dropped = buffer.snapshot()
    payload = error_log._payload(items, dropped)

    buffer.acknowledge(items, payload["dropped_lines"])

    assert buffer.snapshot() == ([], 0)
