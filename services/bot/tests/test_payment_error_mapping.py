import pytest

from handlers.payment.common import _invoice_error_key, _invoice_error_text
from services.api import ApiHttpError
from utils.helpers import error_text


@pytest.mark.parametrize(
    "exc,expected",
    [
        (ApiHttpError(502, "/api/payments/heleket/create", "Payment provider error"), "error_payment_provider"),
        (ApiHttpError(503, "/api/payments/heleket/create", "Heleket disabled"), "error_generic"),
        (ApiHttpError(400, "/api/payments/heleket/topup", "Currency BTC not enabled"), "error_generic"),
        (ApiHttpError(403, "/api/payments/platega/create", "forbidden"), "error_generic"),
        (
            ApiHttpError(400, "/api/payments/platega/create", "payment_method_unavailable"),
            "error_payment_method_removed",
        ),
        (
            ApiHttpError(400, "/api/payments/anore/create", "gift_plan_not_public"),
            "gift_unavailable",
        ),
        (
            ApiHttpError(400, "/api/payments/rollypay/create", "payment_amount_below_minimum"),
            "error_payment_amount_below_minimum",
        ),
        (RuntimeError("boom"), "error_generic"),
    ],
)
def test_invoice_error_mapping_specialises_only_provider_failures(exc, expected):
    assert _invoice_error_key(exc) == expected


def test_removed_method_failure_uses_dedicated_message():
    translations = {
        "error_payment_method_removed": "removed {e_error}",
        "error_generic": "generic {e_error}",
    }

    text = _invoice_error_text(
        ApiHttpError(400, "/api/payments/platega/create", "payment_method_unavailable"),
        translations,
    )

    assert text.startswith("removed")
    assert "payment_method_unavailable" not in text


def test_gift_plan_not_public_failure_uses_gift_notice():
    translations = {
        "gift_unavailable": "gift unavailable {e_error}",
        "error_generic": "generic {e_error}",
    }

    text = _invoice_error_text(
        ApiHttpError(400, "/api/payments/anore/create", "gift_plan_not_public"),
        translations,
    )

    assert text.startswith("gift unavailable")
    assert "gift_plan_not_public" not in text


def test_invoice_gateway_failure_uses_temporary_unavailable_message():
    translations = {
        "error_backend_unavailable": "unavailable {e_warn}",
        "error_generic": "generic {e_error}",
    }

    text = _invoice_error_text(
        ApiHttpError(502, "/api/payments/heleket/create", "provider detail"),
        translations,
    )

    assert "unavailable" in text
    assert "provider detail" not in text


def test_generic_error_text_maps_provider_502_to_provider_notice():
    translations = {
        "error_payment_provider": "provider {e_error}",
        "error_backend_unavailable": "unavailable {e_warn}",
        "error_generic": "generic {e_error}",
    }

    text = error_text(
        translations,
        exc=ApiHttpError(
            502,
            "/api/payments/2328pay/check/9",
            "payment_provider_error",
            "E2023",
        ),
    )

    assert text.startswith("provider")
    assert "unavailable" not in text
