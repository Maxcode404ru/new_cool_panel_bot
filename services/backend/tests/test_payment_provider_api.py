import pytest

from app.services import heleket as heleket_svc
from app.services import platega as platega_svc


class _FakeResponse:
    def __init__(self, payload: dict, *, status_code: int = 200):
        self._payload = payload
        self.status_code = status_code
        self.text = ""

    def json(self) -> dict:
        return self._payload


class _FakeAsyncClient:
    response_payload: dict = {}
    rate_payload: dict = {}
    calls: list[tuple[str, dict]] = []

    def __init__(self, *args, **kwargs):
        self.init_args = args
        self.init_kwargs = kwargs

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        return None

    async def post(self, url: str, **kwargs):
        self.calls.append((url, kwargs))
        return _FakeResponse(self.response_payload)

    async def get(self, url: str, **kwargs):
        self.calls.append((url, kwargs))
        return _FakeResponse(self.rate_payload)


async def test_heleket_uses_native_rub_conversion_and_limits_networks(monkeypatch):
    _FakeAsyncClient.calls = []
    _FakeAsyncClient.response_payload = {
        "state": 0,
        "result": {
            "order_id": "ttx_order",
            "uuid": "invoice-uuid",
            "payer_amount": "10.25",
            "payer_currency": "USDT",
            "url": "https://pay.heleket.test/invoice",
        },
    }
    monkeypatch.setattr(heleket_svc.httpx, "AsyncClient", _FakeAsyncClient)
    monkeypatch.setattr(heleket_svc, "generate_qr_png_b64", lambda _: "qr")

    result = await heleket_svc.create_invoice(
        amount_rub=1000.0,
        currency="USDT:TRC20",
        order_id="ttx_order",
        url_callback="https://backend.test/api/heleket",
        markup_pct=2.5,
        networks=["tron", "bsc"],
    )

    url, request = _FakeAsyncClient.calls[0]
    assert url == "https://api.heleket.com/v1/payment"
    assert request["json"] == {
        "amount": "1025.0",
        "currency": "RUB",
        "order_id": "ttx_order",
        "to_currency": "USDT",
        "currencies": [{"currency": "USDT", "network": "tron"}, {"currency": "USDT", "network": "bsc"}],
        "url_callback": "https://backend.test/api/heleket",
        "lifetime": 3600,
        "is_payment_multiple": False,
    }
    assert result["display_amount"] == 10.25
    assert result["display_currency"] == "USDT"
    assert result["qr_data"] == "qr"


async def test_heleket_without_chosen_network_estimates_amount_from_rate(monkeypatch):
    _FakeAsyncClient.calls = []
    _FakeAsyncClient.response_payload = {
        "state": 0,
        "result": {
            "order_id": "ttx_order",
            "uuid": "invoice-uuid",
            "payer_amount": None,
            "payer_currency": None,
            "network": None,
            "url": "https://pay.heleket.test/invoice",
        },
    }
    _FakeAsyncClient.rate_payload = {
        "state": 0,
        "result": [{"from": "USDT", "to": "RUB", "course": "80"}],
    }
    heleket_svc._exchange_rate_cache.clear()
    monkeypatch.setattr(heleket_svc.httpx, "AsyncClient", _FakeAsyncClient)
    monkeypatch.setattr(heleket_svc, "generate_qr_png_b64", lambda _: "qr")

    result = await heleket_svc.create_invoice(
        amount_rub=1000.0,
        currency="USDT",
        order_id="ttx_order",
        url_callback="https://backend.test/api/heleket",
    )

    _, request = _FakeAsyncClient.calls[0]
    assert "network" not in request["json"]
    assert "currencies" not in request["json"]
    assert result["display_amount"] == 12.5
    assert result["display_currency"] == "USDT"


async def test_heleket_without_rate_still_returns_the_invoice(monkeypatch):
    _FakeAsyncClient.calls = []
    _FakeAsyncClient.response_payload = {
        "state": 0,
        "result": {"order_id": "ttx_order", "uuid": "u", "payer_amount": None, "url": "https://pay.heleket.test/i"},
    }
    _FakeAsyncClient.rate_payload = {"state": 1, "result": []}
    heleket_svc._exchange_rate_cache.clear()
    monkeypatch.setattr(heleket_svc.httpx, "AsyncClient", _FakeAsyncClient)
    monkeypatch.setattr(heleket_svc, "generate_qr_png_b64", lambda _: None)

    result = await heleket_svc.create_invoice(
        amount_rub=1000.0, currency="USDT", order_id="ttx_order", url_callback="https://backend.test/api/heleket",
    )

    assert result["url"] == "https://pay.heleket.test/i"
    assert result["display_amount"] is None


async def test_platega_crypto_uses_rub_amount_and_provider_rate(monkeypatch):
    _FakeAsyncClient.calls = []
    _FakeAsyncClient.response_payload = {
        "transactionId": "platega-transaction",
        "redirect": "https://pay.platega.test/transaction",
        "status": "PENDING",
        "usdtRate": 100.0,
    }
    monkeypatch.setattr(platega_svc.httpx, "AsyncClient", _FakeAsyncClient)

    result = await platega_svc.create_invoice(
        amount_rub=1000.0,
        method_id=13,
        payment_type="topup",
        telegram_id=1279512929,
        db_number=42,
        markup_pct=2.5,
        payload_id="ttx_order",
    )

    url, request = _FakeAsyncClient.calls[0]
    assert url == "https://app.platega.io/transaction/process"
    assert request["json"]["metadata"]["user_email"] == "1279512929@telegram.org"
    assert request["json"]["paymentMethod"] == 13
    assert request["json"]["paymentDetails"] == {"amount": 1025.0, "currency": "RUB"}
    assert result["transaction_id"] == "platega-transaction"
    assert result["display_amount"] == 10.25
    assert result["display_currency"] == "USDT"


def test_heleket_currency_network_aliases():
    assert heleket_svc.split_currency_network("USDT:TRC20") == ("USDT", "tron")
    assert heleket_svc.split_currency_network("USDT") == ("USDT", None)


async def test_platega_subscription_payload_keeps_stable_order_reference(monkeypatch):
    _FakeAsyncClient.calls = []
    _FakeAsyncClient.response_payload = {
        "transactionId": "platega-transaction",
        "redirect": "https://pay.platega.test/transaction",
        "status": "PENDING",
    }
    monkeypatch.setattr(platega_svc.httpx, "AsyncClient", _FakeAsyncClient)

    result = await platega_svc.create_invoice(
        amount_rub=149.0,
        method_id=11,
        payment_type="subscription",
        telegram_id=1279512929,
        db_number=1374,
        tariff_name="Стандарт",
        description="Оплата тарифа аккаунта: 1374",
        payload_id="ttx_order",
    )

    _, request = _FakeAsyncClient.calls[0]
    assert request["json"]["payload"] == "ttx_order"
    assert request["json"]["description"] == "Оплата тарифа аккаунта: 1374"
    assert (result["method_name"], result["method_slug"]) == ("CARD MIR", "card_mir")


@pytest.mark.parametrize("method_id", [3, 12, 99])
async def test_platega_rejects_removed_or_unknown_payment_methods(monkeypatch, method_id):
    _FakeAsyncClient.calls = []
    monkeypatch.setattr(platega_svc.httpx, "AsyncClient", _FakeAsyncClient)

    with pytest.raises(platega_svc.PlategaError, match="Unsupported Platega payment method"):
        await platega_svc.create_invoice(
            amount_rub=149.0,
            method_id=method_id,
            payment_type="topup",
            telegram_id=1279512929,
            db_number=1374,
            payload_id="ttx_order",
        )

    assert _FakeAsyncClient.calls == []


def test_platega_customer_identity_uses_stable_supported_fallbacks():
    assert platega_svc._customer_email(123, "user@example.com", 42) == "123@telegram.org"
    assert platega_svc._customer_email(None, "user@example.com", 42) == "user@example.com"
    assert platega_svc._customer_email(None, None, 42) == "42@mail.ru"
    assert platega_svc._customer_email(None, "bad", 42) == "42@mail.ru"
    with pytest.raises(platega_svc.PlategaError, match="stable customer identity"):
        platega_svc._customer_email(None, None, None)
