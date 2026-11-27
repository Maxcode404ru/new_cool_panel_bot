import logging

from app import logging_setup
from app.services import error_codes


def test_error_numbers_are_unique_and_stable():
    numbers = [number for number, _description in error_codes.ERROR_CODES.values()]
    assert len(numbers) == len(set(numbers))
    assert all(number.startswith("E") and number[1:].isdigit() for number in numbers)
    assert error_codes.number_for("plan_not_found") == "E3005"
    assert error_codes.number_for("missing_code") is None


def test_error_number_detection_uses_known_codes_only():
    assert error_codes.number_from_text("provider failed: remnawave_unavailable") == "E3001"
    assert error_codes.number_from_text("plain message without a code") is None


def test_log_context_filter_adds_service_and_error_number():
    record = logging.LogRecord(
        "app.services.remnawave", logging.WARNING, __file__, 1,
        "request failed: remnawave_unavailable", (), None,
    )
    assert logging_setup._LogContextFilter("backend").filter(record) is True
    assert record.service == "backend"
    assert record.error_number == "E3001"


async def test_http_errors_expose_the_specific_number_without_changing_the_body(client):
    response = await client.get("/api/branding/logo", params={"revision": 99})
    assert response.status_code == 404
    assert response.json() == {"detail": "brand_logo_not_found"}
    assert response.headers["x-error-number"] == "E4055"


async def test_http_errors_without_a_mapped_code_use_the_status_number(client):
    response = await client.get("/api/users/1")
    assert response.status_code == 403
    assert response.json() == {"detail": "Forbidden"}
    assert response.headers["x-error-number"] == "E9003"
