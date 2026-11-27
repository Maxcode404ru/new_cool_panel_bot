import aiohttp

from services.api import ApiHttpError
from utils import helpers


def _translations() -> dict[str, str]:
    return {
        "error_backend_unavailable": "unavailable {e_warn}",
        "error_generic": "generic {e_error}",
        "error_rate_limit": "rate {seconds} {e_warn}",
        "maintenance_plain": "maintenance {message}",
        "maintenance_default": "default",
        "technical_works": "technical {e_maintenance}",
    }


def test_connection_failure_uses_localized_temporary_unavailable_message():
    text = helpers.plain_error_text(
        _translations(), exc=aiohttp.ClientConnectionError("private detail")
    )

    assert "unavailable" in text
    assert "private detail" not in text


def test_gateway_failures_use_temporary_unavailable_message():
    translations = _translations()

    for status in (502, 503, 504):
        text = helpers.plain_error_text(
            translations, exc=ApiHttpError(status, "/api/example", "internal detail")
        )
        assert "unavailable" in text
        assert "internal detail" not in text


def test_client_errors_and_maintenance_keep_separate_messages():
    translations = _translations()

    assert "generic" in helpers.plain_error_text(
        translations, exc=ApiHttpError(400, "/api/example", "validation detail")
    )
    maintenance = helpers.plain_error_text(
        translations, exc=ApiHttpError(503, "/api/example", "maintenance_active")
    )
    assert "maintenance default" in maintenance
    assert "unavailable" not in maintenance
