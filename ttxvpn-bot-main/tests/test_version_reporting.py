import pytest

from services import api
from services.api import ApiHttpError
from version import __version__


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


async def test_report_service_version_sends_bot_version_and_returns_status(monkeypatch):
    response = _Response(200, {
        "service": "bot",
        "current_version": __version__,
        "latest_release_tag": "v1.2.0",
        "update_available": False,
    })
    session = _Session(response)
    monkeypatch.setattr(api, "_get_session", lambda: session)

    result = await api.report_service_version(__version__)

    assert result == {
        "service": "bot",
        "current_version": __version__,
        "latest_release_tag": "v1.2.0",
        "update_available": False,
    }
    args, kwargs = session.requests[0]
    assert args[0].endswith("/api/system/version")
    assert kwargs["json"] == {"service": "bot", "version": __version__}


async def test_report_service_version_surfaces_backend_failure(monkeypatch):
    response = _Response(503, {"detail": "backend_unavailable"})
    session = _Session(response)
    monkeypatch.setattr(api, "_get_session", lambda: session)

    with pytest.raises(ApiHttpError) as raised:
        await api.report_service_version(__version__)

    assert raised.value.status == 503
    assert raised.value.detail == "backend_unavailable"
