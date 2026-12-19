import pytest

from services import api
from services.api import ApiCooldownError, ApiDeviceAddonError, ApiHttpError, ApiInsufficientBalanceError, ApiRateLimitError


def test_api_http_error_preserves_status_and_detail():
    exc = ApiHttpError(502, "/api/users/123456", "Private backend response 123456")
    assert exc.status == 502
    assert exc.detail == "Private backend response 123456"
    assert str(exc) == "HTTP 502"
    assert "123456" not in str(exc)


def test_api_http_error_logs_only_allowlisted_detail_codes():
    safe = ApiHttpError(503, "/api/users/123456", "maintenance_active")
    unsafe = ApiHttpError(500, "/api/users/123456", "private response for user 123456")

    assert str(safe) == "HTTP 503 [maintenance_active]"
    assert str(unsafe) == "HTTP 500"
    assert "123456" not in str(safe)


def test_api_http_error_includes_only_valid_backend_error_number():
    assert str(ApiHttpError(503, "/api/users/123456", "maintenance_active", "E5005")) == (
        "HTTP 503 [maintenance_active] [E5005]"
    )
    assert str(ApiHttpError(500, "/api/users/123456", None, "not-a-number")) == "HTTP 500"
    assert str(ApiHttpError(500, "/api/users/123456", None, "E5005\nforged")) == "HTTP 500"


def test_payment_cooldown_error_preserves_seconds():
    assert ApiCooldownError(30).seconds == 30
    assert ApiCooldownError().seconds == 60


def test_device_addon_error_preserves_backend_code():
    exc = ApiDeviceAddonError("device_limit_max_exceeded")
    assert exc.code == "device_limit_max_exceeded"
    assert str(exc) == "device_addon_rejected"


def test_insufficient_balance_error_defaults_to_unstructured_detail():
    exc = ApiInsufficientBalanceError()
    assert exc.required_topup is None
    assert exc.price is None


class _Response:
    def __init__(self, status: int, body: dict, headers: dict[str, str] | None = None):
        self.status = status
        self._body = body
        self.headers = headers or {}

    async def json(self):
        return self._body

    async def text(self):
        return str(self._body)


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
        self.calls = 0
        self.request_options = []

    def get(self, *args, **kwargs):
        self.calls += 1
        self.request_options.append(kwargs)
        return _RequestContext(self.response)

    def post(self, *args, **kwargs):
        self.calls += 1
        self.request_options.append(kwargs)
        return _RequestContext(self.response)

    def patch(self, *args, **kwargs):
        self.calls += 1
        self.request_options.append(kwargs)
        return _RequestContext(self.response)


@pytest.mark.parametrize("method", ["_get", "_post", "_patch"])
async def test_http_429_preserves_retry_after_for_shared_request_helpers(monkeypatch, method):
    session = _Session(_Response(
        429,
        {"detail": "rate_limit_exceeded"},
        {"Retry-After": "17", "X-Error-Number": "E5006"},
    ))
    monkeypatch.setattr(api, "_get_session", lambda: session)

    with pytest.raises(ApiRateLimitError) as raised:
        if method == "_get":
            await api._get("/api/example")
        elif method == "_post":
            await api._post("/api/example", {})
        else:
            await api._patch("/api/example", {})

    assert raised.value.retry_after == 17
    assert raised.value.detail == "rate_limit_exceeded"
    assert raised.value.error_number == "E5006"
    assert session.calls == 1


async def test_http_error_number_is_preserved_for_support_logs(monkeypatch):
    session = _Session(_Response(
        503,
        {"detail": "maintenance_active"},
        {"X-Error-Number": "E5005"},
    ))
    monkeypatch.setattr(api, "_get_session", lambda: session)

    with pytest.raises(ApiHttpError) as raised:
        await api._get("/api/example")

    assert raised.value.error_number == "E5005"
    assert str(raised.value) == "HTTP 503 [maintenance_active] [E5005]"


async def test_validation_error_uses_backend_error_number(monkeypatch):
    session = _Session(_Response(
        422,
        {"detail": "invalid_ban_duration"},
        {"X-Error-Number": "E6004"},
    ))
    monkeypatch.setattr(api, "_get_session", lambda: session)

    with pytest.raises(ApiHttpError) as raised:
        await api._post("/api/users/abuse/9/action", {})

    assert raised.value.error_number == "E6004"
    assert str(raised.value) == "HTTP 422 [E6004]"


async def test_payment_cooldown_is_distinct_from_shared_rate_limit(monkeypatch):
    session = _Session(_Response(429, {"detail": "cooldown:23"}))
    monkeypatch.setattr(api, "_get_session", lambda: session)

    with pytest.raises(ApiCooldownError) as raised:
        await api._post("/api/payments/example", {})

    assert raised.value.seconds == 23


@pytest.mark.parametrize("method", ["decrease_device_addon", "purchase_device_addon"])
async def test_device_mutation_helpers_raise_shared_rate_limit_error(monkeypatch, method):
    session = _Session(_Response(429, {"detail": "rate_limit_exceeded"}, {"Retry-After": "9"}))
    monkeypatch.setattr(api, "_get_session", lambda: session)

    with pytest.raises(ApiRateLimitError) as raised:
        if method == "decrease_device_addon":
            await api.decrease_device_addon(1, target_count=2)
        else:
            await api.purchase_device_addon(1, quantity=2)

    assert raised.value.retry_after == 9
    expected_path = (
        "/api/payments/device-addon/decrease"
        if method == "decrease_device_addon"
        else "/api/payments/device-addon/purchase"
    )
    assert raised.value.path == expected_path
    assert session.calls == 1


async def test_device_mutation_helpers_preserve_maintenance_error(monkeypatch):
    session = _Session(_Response(503, {"detail": "maintenance_active"}))
    monkeypatch.setattr(api, "_get_session", lambda: session)

    with pytest.raises(ApiHttpError) as raised:
        await api.purchase_device_addon(1, quantity=1)

    assert raised.value.status == 503
    assert raised.value.detail == "maintenance_active"


async def test_device_mutation_helpers_preserve_backend_502(monkeypatch):
    session = _Session(_Response(502, {"detail": "upstream"}, {"X-Error-Number": "E5005"}))
    monkeypatch.setattr(api, "_get_session", lambda: session)

    with pytest.raises(ApiHttpError) as raised:
        await api.purchase_device_addon(1, quantity=1)

    assert raised.value.status == 502
    assert raised.value.error_number == "E5005"
    assert api.is_backend_unavailable(raised.value) is True


@pytest.mark.parametrize("method", ["_get", "_post", "_patch"])
async def test_shared_request_helpers_reject_redirects(monkeypatch, method):
    session = _Session(_Response(302, {"detail": "redirect"}))
    monkeypatch.setattr(api, "_get_session", lambda: session)

    with pytest.raises(ApiHttpError) as raised:
        if method == "_get":
            await api._get("/api/example")
        elif method == "_post":
            await api._post("/api/example", {})
        else:
            await api._patch("/api/example", {})

    assert raised.value.detail == "redirect_not_allowed"
    assert session.request_options[0]["allow_redirects"] is False


async def test_device_mutation_helpers_reject_redirects(monkeypatch):
    session = _Session(_Response(307, {"detail": "redirect"}))
    monkeypatch.setattr(api, "_get_session", lambda: session)

    with pytest.raises(ApiHttpError) as raised:
        await api.purchase_device_addon(1, quantity=1)

    assert raised.value.detail == "redirect_not_allowed"
    assert session.request_options[0]["allow_redirects"] is False


async def test_error_report_rejects_redirects(monkeypatch):
    session = _Session(_Response(302, {"detail": "redirect"}))
    monkeypatch.setattr(api, "_get_session", lambda: session)
    payload = {
        "service": "bot",
        "window_started_at": "2026-01-01T00:00:00+00:00",
        "window_ended_at": "2026-01-01T00:00:01+00:00",
        "counts": {"handlers.start": 1},
        "lines": ["test"],
        "dropped_lines": 0,
    }

    with pytest.raises(ApiHttpError) as raised:
        await api.report_error_batch(payload)

    assert raised.value.detail == "redirect_not_allowed"
    assert session.request_options[0]["allow_redirects"] is False


async def test_payment_check_sends_owner_id_and_rejects_unknown_provider(monkeypatch):
    calls = []

    async def fake_post(path, data, *, params=None, **_kwargs):
        calls.append((path, data, params))
        return {"status": "pending"}

    monkeypatch.setattr(api, "_post", fake_post)

    await api.check_payment("moxin", 42, telegram_id=777)
    assert calls == [
        ("/api/payments/moxin/check/42", {}, {"telegram_id": 777}),
    ]

    with pytest.raises(ValueError):
        await api.check_payment("unsupported", 42, telegram_id=777)
