import json
from datetime import datetime, timezone
from decimal import Decimal

import httpx
import pytest

from app.models import PaymentProviderSettings
from app.services import pay2328
from app.services.secret_encryption import SecretCategory
from app.services.secret_store import set_secret

PROJECT_UUID = "d27a6b44-50a8-4e27-a908-d7e9d16e68e1"
API_KEY = "api-key-test"
PAYMENT_UUID = "b6f6a9fb-09f4-4fb9-a897-1d2ffed50a01"
ORDER_ID = "ttx_order"
CALLBACK_URL = "https://backend.example/api/2328pay"
CHECKOUT_URL = f"https://2328.io/pay/{PAYMENT_UUID}"
CREDS = pay2328.Pay2328Credentials(PROJECT_UUID, API_KEY)


@pytest.fixture(autouse=True)
def _fast_2328pay_retries(monkeypatch):
    monkeypatch.setattr(pay2328, "RETRY_DELAYS_SECONDS", (0.0, 0.0))


def _result(**overrides):
    data = {
        "uuid": PAYMENT_UUID,
        "order_id": ORDER_ID,
        "amount": "102.50",
        "currency": "RUB",
        "url": CHECKOUT_URL,
        "expires_at": "2026-10-21T15:00:00Z",
        "payer_currency": None,
        "payer_amount": None,
        "payment_status": "check",
        "payment_amount": None,
    }
    data.update(overrides)
    return data


def _response(result=None, *, state=0, status_code=200):
    return httpx.Response(
        status_code,
        json={"state": state, "result": _result() if result is None else result},
    )


def _mock_http(monkeypatch, handler):
    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        pay2328.httpx,
        "AsyncClient",
        lambda **kwargs: real_async_client(transport=httpx.MockTransport(handler), **kwargs),
    )


def _creation_call(**kwargs):
    return pay2328.create_invoice(
        credentials=CREDS,
        amount_rub=Decimal("100.00"),
        markup_pct=Decimal("2.5"),
        order_id=ORDER_ID,
        description="Оплата",
        url_callback=CALLBACK_URL,
        **kwargs,
    )


async def test_create_invoice_signs_exact_compact_utf8_bytes_and_returns_hosted_checkout(monkeypatch):
    requests = []

    def handler(request):
        requests.append(request)
        return _response()

    _mock_http(monkeypatch, handler)
    monkeypatch.setattr(pay2328, "generate_qr_png_b64", lambda value: f"qr:{value}")

    result = await _creation_call()

    request = requests[0]
    expected_body = (
        '{"amount":"102.50","currency":"RUB","to_currency":"USDT","order_id":"ttx_order",'
        '"description":"Оплата","url_callback":"https://backend.example/api/2328pay",'
        '"price_markup":"0","ttl_seconds":3600}'
    ).encode("utf-8")
    assert str(request.url) == "https://api.2328.io/api/v1/payment"
    assert request.method == "POST"
    assert request.content == expected_body
    assert request.headers["project"] == PROJECT_UUID
    assert request.headers["User-Agent"] == pay2328.USER_AGENT
    assert request.headers["Content-Type"] == "application/json"
    assert request.headers["sign"] == "7e26780cfd3ad26e0c8717ae2a9d8e0d445562190c490167643472fd3433877a"
    assert b"network" not in request.content
    assert result == {
        "payment_uuid": PAYMENT_UUID,
        "url": CHECKOUT_URL,
        "qr_data": f"qr:{CHECKOUT_URL}",
        "method_key": "crypto",
        "rub_amount": Decimal("100.00"),
        "display_amount": None,
        "display_currency": None,
        "markup_percent": Decimal("2.5"),
        "provider_amount": Decimal("102.50"),
        "provider_order_id": ORDER_ID,
        "expires_at": datetime(2026, 10, 21, 15, 0, tzinfo=timezone.utc),
    }


@pytest.mark.parametrize(
    "url",
    [f"https://2328.io/pay/{PAYMENT_UUID}", f"https://go.2328.io/{PAYMENT_UUID}", f"https://pay.2328.io/{PAYMENT_UUID}"],
)
async def test_create_invoice_accepts_documented_and_production_checkout_hosts(monkeypatch, url):
    _mock_http(monkeypatch, lambda request: _response(_result(url=url)))
    monkeypatch.setattr(pay2328, "generate_qr_png_b64", lambda _: "qr")

    result = await _creation_call()

    assert result["url"] == url


async def test_create_invoice_accepts_provider_direction_after_checkout_initialization(monkeypatch):
    _mock_http(
        monkeypatch,
        lambda request: _response(
            _result(
                payer_currency="USDT",
                payer_amount="1.23456789",
                url=f"https://go.2328.io/{PAYMENT_UUID}",
            )
        ),
    )
    monkeypatch.setattr(pay2328, "generate_qr_png_b64", lambda _: "qr")

    result = await _creation_call()

    assert result["url"] == f"https://go.2328.io/{PAYMENT_UUID}"
    assert result["display_amount"] == Decimal("1.23456789")
    assert result["display_currency"] == "USDT"


@pytest.mark.parametrize(
    "overrides",
    [
        {"uuid": "bad-uuid"},
        {"order_id": "another-order"},
        {"amount": "102.49"},
        {"amount": "NaN"},
        {"currency": "USD"},
        {"payment_status": "paid"},
        {"url": "http://2328.io/pay/x"},
        {"url": "https://2328.io.evil.test/pay/x"},
        {"url": "https://evil.test/pay/x"},
        {"url": "https://other.2328.io/pay/x"},
        {"url": "https://user:password@2328.io/pay/x"},
        {"url": "https://2328.io:444/pay/x"},
        {"url": "https://2328.io:" + "x" * 520},
        {"expires_at": "2026-10-21T15:00:00"},
    ],
)
async def test_create_invoice_rejects_malformed_or_mismatched_provider_result(monkeypatch, overrides):
    _mock_http(monkeypatch, lambda request: _response(_result(**overrides)))

    with pytest.raises(pay2328.Pay2328Error) as exc:
        await _creation_call()
    assert str(exc.value) == "2328pay_invalid_invoice"
    assert exc.value.detail.startswith("fields=")


@pytest.mark.parametrize(
    "overrides",
    [
        {"payer_amount": "Infinity", "payer_currency": "USDT"},
        {"payer_amount": "1.00", "payer_currency": None},
        {"payer_amount": None, "payer_currency": "USDT"},
        {"payer_amount": "0.00000000", "payer_currency": "USDT"},
        {"payer_amount": "1.00", "payer_currency": ""},
    ],
)
async def test_create_invoice_hides_incomplete_payer_direction(monkeypatch, overrides):
    _mock_http(monkeypatch, lambda request: _response(_result(**overrides)))
    monkeypatch.setattr(pay2328, "generate_qr_png_b64", lambda _: "qr")

    result = await _creation_call()

    assert result["display_amount"] is None
    assert result["display_currency"] is None


@pytest.mark.parametrize(
    "overrides,detail",
    [
        ({"amount": "100.00000000"}, "fields=amount amount='100.00000000' expected=102.50"),
        ({"payment_status": "new"}, "fields=payment_status payment_status='new'"),
        ({"currency": "USD", "order_id": "x"}, "fields=order_id,currency currency='USD'"),
        ({"url": "https://checkout.2328.io/pay/x"}, "fields=url url=host:checkout.2328.io"),
    ],
)
async def test_create_invoice_detail_shows_mismatched_values(monkeypatch, overrides, detail):
    _mock_http(monkeypatch, lambda request: _response(_result(**overrides)))

    with pytest.raises(pay2328.Pay2328Error) as exc:
        await _creation_call()

    assert exc.value.detail == detail


async def test_create_invoice_reports_provider_validation_errors_without_secrets(monkeypatch):
    body = {
        "state": 1,
        "error_code": "validation_failed",
        "errors": {"url_callback": "The callback URL is not allowed"},
    }
    _mock_http(monkeypatch, lambda request: httpx.Response(422, json=body))

    with pytest.raises(pay2328.Pay2328Error) as exc:
        await _creation_call()

    assert str(exc.value) == "2328pay_provider_error"
    assert exc.value.detail == (
        "http=422 error_code=validation_failed errors=url_callback: The callback URL is not allowed"
    )
    assert API_KEY not in exc.value.detail


async def test_create_invoice_reports_ip_whitelist_rejection(monkeypatch):
    _mock_http(monkeypatch, lambda request: httpx.Response(403, text="Forbidden"))

    with pytest.raises(pay2328.Pay2328Error) as exc:
        await _creation_call()

    assert exc.value.detail == "http=403"


async def test_create_invoice_retries_transient_gateway_failure_with_the_same_signed_request(monkeypatch):
    requests = []

    def handler(request):
        requests.append(request)
        if len(requests) < 3:
            return httpx.Response(502, text="Bad Gateway")
        return _response()

    _mock_http(monkeypatch, handler)
    monkeypatch.setattr(pay2328, "generate_qr_png_b64", lambda value: f"qr:{value}")

    result = await _creation_call()

    assert result["payment_uuid"] == PAYMENT_UUID
    assert len(requests) == 3
    assert len({request.content for request in requests}) == 1
    assert len({request.headers["sign"] for request in requests}) == 1


async def test_create_invoice_retries_transport_failure_with_the_same_signed_request(monkeypatch):
    requests = []

    def handler(request):
        requests.append(request)
        if len(requests) == 1:
            raise httpx.ConnectError("connection reset", request=request)
        return _response()

    _mock_http(monkeypatch, handler)
    monkeypatch.setattr(pay2328, "generate_qr_png_b64", lambda value: f"qr:{value}")

    result = await _creation_call()

    assert result["payment_uuid"] == PAYMENT_UUID
    assert len(requests) == 2
    assert len({request.content for request in requests}) == 1


async def test_create_invoice_retries_remote_protocol_failure(monkeypatch):
    requests = []

    def handler(request):
        requests.append(request)
        if len(requests) == 1:
            raise httpx.RemoteProtocolError("server disconnected", request=request)
        return _response()

    _mock_http(monkeypatch, handler)
    monkeypatch.setattr(pay2328, "generate_qr_png_b64", lambda value: f"qr:{value}")

    result = await _creation_call()

    assert result["payment_uuid"] == PAYMENT_UUID
    assert len(requests) == 2


async def test_create_invoice_stops_retrying_when_the_delay_would_cross_the_deadline(monkeypatch):
    requests = []
    times = iter([0.0, 0.0, 9.0])

    def handler(request):
        requests.append(request)
        return httpx.Response(502, text="Bad Gateway")

    monkeypatch.setattr(pay2328, "REQUEST_DEADLINE_SECONDS", 10.0)
    monkeypatch.setattr(pay2328, "RETRY_DELAYS_SECONDS", (5.0,))
    monkeypatch.setattr(pay2328, "_monotonic", lambda: next(times))
    _mock_http(monkeypatch, handler)

    with pytest.raises(pay2328.Pay2328Error) as exc:
        await _creation_call()

    assert exc.value.detail == "http=502"
    assert len(requests) == 1


@pytest.mark.parametrize(
    ("retry_after", "expected_sleep"),
    [
        ("1", 1.0),
        ("5", pay2328.MAX_RETRY_AFTER_SECONDS),
        ("not-a-date", 0.5),
        ("Wed, 21 Oct 2015 07:28:00 GMT", 0.5),
    ],
)
async def test_create_invoice_honors_a_bounded_retry_after_pause(
    monkeypatch, retry_after, expected_sleep
):
    sleeps = []
    requests = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)

    def handler(request):
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(
                429, headers={"Retry-After": retry_after}, text="Too Many Requests"
            )
        return _response()

    monkeypatch.setattr(pay2328, "RETRY_DELAYS_SECONDS", (0.5, 1.0))
    monkeypatch.setattr(pay2328, "_sleep", fake_sleep)
    _mock_http(monkeypatch, handler)
    monkeypatch.setattr(pay2328, "generate_qr_png_b64", lambda value: f"qr:{value}")

    result = await _creation_call()

    assert result["payment_uuid"] == PAYMENT_UUID
    assert len(requests) == 2
    assert sleeps == [expected_sleep]


async def test_create_invoice_stops_before_http_when_the_request_deadline_is_exhausted(monkeypatch):
    requests = []
    monkeypatch.setattr(pay2328, "REQUEST_DEADLINE_SECONDS", 0.0)
    _mock_http(monkeypatch, lambda request: (requests.append(request), _response())[1])

    with pytest.raises(pay2328.Pay2328Error) as exc:
        await _creation_call()

    assert exc.value.detail == "timeout=deadline"
    assert requests == []


@pytest.mark.parametrize("status_code", sorted(pay2328.RETRYABLE_STATUSES))
async def test_create_invoice_stops_after_bounded_transient_retries(monkeypatch, status_code):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(status_code, text="Temporary provider failure")

    _mock_http(monkeypatch, handler)

    with pytest.raises(pay2328.Pay2328Error) as exc:
        await _creation_call()

    assert str(exc.value) == "2328pay_provider_error"
    assert exc.value.detail == f"http={status_code}"
    assert len(requests) == len(pay2328.RETRY_DELAYS_SECONDS) + 1


async def test_create_invoice_stops_after_bounded_transport_failures(monkeypatch):
    requests = []

    def handler(request):
        requests.append(request)
        raise httpx.ReadError("connection lost", request=request)

    _mock_http(monkeypatch, handler)

    with pytest.raises(pay2328.Pay2328Error) as exc:
        await _creation_call()

    assert str(exc.value) == "2328pay_provider_error"
    assert exc.value.detail == "transport=ReadError"
    assert len(requests) == len(pay2328.RETRY_DELAYS_SECONDS) + 1


async def test_create_invoice_does_not_retry_provider_validation_errors(monkeypatch):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(
            422,
            json={"state": 1, "error_code": "validation_failed", "errors": {"amount": "invalid"}},
        )

    _mock_http(monkeypatch, handler)

    with pytest.raises(pay2328.Pay2328Error):
        await _creation_call()

    assert len(requests) == 1


@pytest.mark.parametrize("state", [1, "0", 0.0, True])
async def test_create_invoice_rejects_nonzero_or_non_integer_api_state(monkeypatch, state):
    _mock_http(monkeypatch, lambda request: _response(state=state))

    with pytest.raises(pay2328.Pay2328Error):
        await _creation_call()


async def test_create_invoice_handles_provider_timeout_without_exposing_transport_details(monkeypatch):
    requests = []

    def handler(request):
        requests.append(request)
        raise httpx.ReadTimeout("request timed out", request=request)

    _mock_http(monkeypatch, handler)
    with pytest.raises(pay2328.Pay2328Error) as exc:
        await _creation_call()
    assert str(exc.value) == "2328pay_provider_error"
    assert exc.value.detail == "transport=ReadTimeout"
    assert API_KEY not in str(exc.value)
    assert len(requests) == 1


def test_webhook_signature_uses_ordered_compact_utf8_payload_fixture():
    payload = {
        "uuid": PAYMENT_UUID,
        "order_id": ORDER_ID,
        "currency": "RUB",
        "amount": "102.50",
        "payment_status": "paid",
        "description": "Оплата",
        "sign": "181e02595fdb21b415fc28cd77ae7f0c6cf0744dba3051edb780f4283326a4e4",
    }
    assert pay2328.verify_webhook_signature(payload, API_KEY)
    payload["sign"] = payload["sign"].upper()
    assert pay2328.verify_webhook_signature(payload, API_KEY)
    payload["amount"] = "102.500"
    assert not pay2328.verify_webhook_signature(payload, API_KEY)
    assert not pay2328.verify_webhook_signature({"sign": "a" * 64}, API_KEY)
    assert not pay2328.verify_webhook_signature({"sign": "a" * 64}, "")


def test_webhook_signature_supports_exact_decimal_numbers_and_rejects_binary_floats():
    payload = {
        "payment_status": "paid",
        "actual_amount": Decimal("0.00123456"),
        "currency": "RUB",
        "sign": "1573c4b1bc8fcc9ce4aa3d73b8c59fb8e9ed07705ffa5d8861add850a4f41367",
    }
    assert pay2328.verify_webhook_signature(payload, API_KEY)
    payload["actual_amount"] = 0.00123456
    assert not pay2328.verify_webhook_signature(payload, API_KEY)


@pytest.mark.parametrize("amount", [Decimal("1e999999999"), Decimal("1e-999999999")])
def test_webhook_signature_rejects_extreme_decimal_exponents_without_expansion(amount):
    payload = {"actual_amount": amount, "sign": "0" * 64}
    assert not pay2328.verify_webhook_signature(payload, API_KEY)


def test_webhook_serializer_preserves_normal_provider_decimal_precision():
    assert pay2328._compact_json_bytes({"amount": Decimal("123.12345678")}) == b'{"amount":123.12345678}'
    assert pay2328._compact_json_bytes(
        {"merchant_amount": Decimal("123.123456789012345678")}
    ) == b'{"merchant_amount":123.123456789012345678}'


def test_webhook_signature_rejects_excessively_deep_payload():
    payload = {}
    current = payload
    for _ in range(2000):
        nested = {}
        current["nested"] = nested
        current = nested
    payload["sign"] = "0" * 64

    assert not pay2328.verify_webhook_signature(payload, API_KEY)


@pytest.mark.parametrize(
    "payment_status",
    [
        "pending",
        "check",
        "awaiting_confirmation",
        "paid",
        "underpaid_check",
        "underpaid",
        "overpaid",
        "cancel",
        "aml_lock",
        "refund_process",
        "refund_fail",
        "refund_paid",
    ],
)
async def test_get_payment_status_posts_signed_identity_query_and_returns_valid_status(monkeypatch, payment_status):
    requests = []

    def handler(request):
        requests.append(request)
        body = _result(payment_status=payment_status)
        if payment_status in pay2328.SUCCESS_STATUSES:
            body["payment_amount"] = "0.00123456"
        return _response(body)

    _mock_http(monkeypatch, handler)
    expected = pay2328.ExpectedPayment(PAYMENT_UUID, ORDER_ID, Decimal("102.50"))

    status = await pay2328.get_payment_status(CREDS, expected)

    request = requests[0]
    assert str(request.url) == "https://api.2328.io/api/v1/payment/info"
    assert request.method == "POST"
    assert json.loads(request.content) == {"uuid": PAYMENT_UUID, "order_id": ORDER_ID}
    assert request.headers["project"] == PROJECT_UUID
    assert len(request.headers["sign"]) == 64
    assert status == payment_status


async def test_get_payment_status_retries_a_transient_gateway_failure(monkeypatch):
    requests = []

    def handler(request):
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(502, text="Bad Gateway")
        return _response(_result(payment_status="check"))

    _mock_http(monkeypatch, handler)
    expected = pay2328.ExpectedPayment(PAYMENT_UUID, ORDER_ID, Decimal("102.50"))

    status = await pay2328.get_payment_status(CREDS, expected)

    assert status == "check"
    assert len(requests) == 2


@pytest.mark.parametrize(
    "overrides",
    [
        {"uuid": "f6305b72-f207-42bd-bfd6-9b25a353c723"},
        {"order_id": "different-order"},
        {"amount": "102.49"},
        {"currency": "USD"},
        {"payment_status": "unknown"},
    ],
)
async def test_get_payment_status_rejects_identity_amount_currency_and_status_mismatches(monkeypatch, overrides):
    _mock_http(monkeypatch, lambda request: _response(_result(**overrides)))
    expected = pay2328.ExpectedPayment(PAYMENT_UUID, ORDER_ID, Decimal("102.50"))

    with pytest.raises(pay2328.Pay2328Error):
        await pay2328.get_payment_status(CREDS, expected)


@pytest.mark.parametrize("actual", [None, "NaN", "Infinity", "0", "-1"])
async def test_success_status_requires_a_finite_positive_actual_payment(monkeypatch, actual):
    _mock_http(
        monkeypatch,
        lambda request: _response(_result(payment_status="paid", payment_amount=actual)),
    )
    expected = pay2328.ExpectedPayment(PAYMENT_UUID, ORDER_ID, Decimal("102.50"))

    with pytest.raises(pay2328.Pay2328Error):
        await pay2328.get_payment_status(CREDS, expected)


async def test_success_actual_amount_is_parsed_from_raw_decimal_json_without_float_conversion(monkeypatch):
    body = _result(payment_status="overpaid", payment_amount=None)
    raw = json.dumps({"state": 0, "result": body}, separators=(",", ":")).replace(
        '"payment_amount":null', '"payment_amount":0.12345678901234567890123456789'
    ).encode()
    _mock_http(monkeypatch, lambda request: httpx.Response(200, content=raw))
    expected = pay2328.ExpectedPayment(PAYMENT_UUID, ORDER_ID, Decimal("102.50"))

    assert await pay2328.get_payment_status(CREDS, expected) == "overpaid"


@pytest.mark.parametrize("timeout", [4, 1441, True, 60.5])
def test_payment_timeout_rejects_values_outside_the_provider_limits(timeout):
    row = PaymentProviderSettings(provider="2328pay", webhook_path="/api/2328pay", payment_timeout_minutes=timeout)
    with pytest.raises(pay2328.Pay2328Error):
        pay2328.payment_timeout_minutes(row)


def test_payment_timeout_defaults_to_one_hour_and_accepts_boundaries():
    assert pay2328.payment_timeout_minutes(None) == 60
    for timeout in (5, 1440):
        row = PaymentProviderSettings(provider="2328pay", webhook_path="/api/2328pay", payment_timeout_minutes=timeout)
        assert pay2328.payment_timeout_minutes(row) == timeout


async def test_get_credentials_reads_project_uuid_and_api_key_from_payments_secrets(db):
    db.add(
        PaymentProviderSettings(
            provider="2328pay",
            webhook_path="/api/2328pay",
            payment_timeout_minutes=90,
        )
    )
    await set_secret(db, "2328pay_merchant_id", SecretCategory.PAYMENTS, PROJECT_UUID)
    await set_secret(db, "2328pay_api_key", SecretCategory.PAYMENTS, API_KEY)
    await db.commit()

    credentials = await pay2328.get_credentials(db)

    assert credentials == pay2328.Pay2328Credentials(PROJECT_UUID, API_KEY, 90)
    assert credentials.configured
