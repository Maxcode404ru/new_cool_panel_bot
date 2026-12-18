import httpx
import pytest

from app.services import remnawave


def test_html_provider_errors_are_summarized_without_the_full_page():
    response = httpx.Response(
        521,
        headers={"content-type": "text/html; charset=UTF-8", "cf-ray": "abc123"},
        text="<html><body>Web server is down; sensitive page details</body></html>",
    )

    message = remnawave._response_error("get_all_nodes", response)

    assert message == "get_all_nodes [521]: HTML error response cf_ray=abc123"
    assert "sensitive page details" not in message


async def test_get_all_nodes_classifies_cloudflare_521_as_unavailable(monkeypatch):
    monkeypatch.setattr(remnawave.settings, "remnawave_url", "https://panel.example.test")
    monkeypatch.setattr(remnawave.settings, "remnawave_api_key", "test-api-key")
    response = httpx.Response(
        521,
        headers={"content-type": "text/html", "cf-ray": "abc123"},
        text="<html>Web server is down</html>",
    )

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url, **kwargs):
            assert str(url) == "https://panel.example.test/api/nodes/"
            assert kwargs["headers"]["Authorization"] == "Bearer test-api-key"
            assert kwargs["timeout"].read == remnawave.settings.remnawave_read_timeout_seconds
            return response

    monkeypatch.setattr(remnawave, "_client", lambda: remnawave._ResilientClient(FakeClient()))

    with pytest.raises(remnawave.RemnawaveUnavailable, match=r"get_all_nodes \[521\]"):
        await remnawave.get_all_nodes()


async def test_get_user_by_id_classifies_server_error_as_unavailable(monkeypatch):
    monkeypatch.setattr(remnawave.settings, "remnawave_url", "https://panel.example.test")
    monkeypatch.setattr(remnawave.settings, "remnawave_api_key", "test-api-key")
    monkeypatch.setattr(remnawave.settings, "remnawave_max_retries", 0)

    class FakeClient:
        async def get(self, url, **kwargs):
            return httpx.Response(
                500,
                json={"message": "Internal server error"},
                request=httpx.Request("GET", str(url)),
            )

    monkeypatch.setattr(remnawave, "_client", lambda: remnawave._ResilientClient(FakeClient()))

    with pytest.raises(remnawave.RemnawaveUnavailable, match=r"get_user_by_id \[500\]"):
        await remnawave.get_user_by_id(42)


async def test_restart_node_sends_force_flag_and_accepts_accepted_status(monkeypatch):
    monkeypatch.setattr(remnawave.settings, "remnawave_url", "https://panel.example.test")
    monkeypatch.setattr(remnawave.settings, "remnawave_api_key", "test-api-key")
    calls = []

    class FakeClient:
        async def post(self, url, **kwargs):
            calls.append((str(url), kwargs))
            return httpx.Response(
                202,
                request=httpx.Request("POST", str(url)),
            )

    monkeypatch.setattr(remnawave, "_client", lambda: remnawave._ResilientClient(FakeClient()))

    assert await remnawave.restart_node("node-uuid") is True
    assert calls[0][0] == "https://panel.example.test/api/nodes/node-uuid/actions/restart"
    assert calls[0][1]["json"] == {"forceRestart": True}
    assert calls[0][1]["headers"]["Authorization"] == "Bearer test-api-key"


async def test_restart_node_accepts_legacy_ok_response(monkeypatch):
    monkeypatch.setattr(remnawave.settings, "remnawave_url", "https://panel.example.test")
    monkeypatch.setattr(remnawave.settings, "remnawave_api_key", "test-api-key")

    class FakeClient:
        async def post(self, url, **kwargs):
            return httpx.Response(
                200,
                json={"response": {"eventSent": True}},
                request=httpx.Request("POST", str(url)),
            )

    monkeypatch.setattr(remnawave, "_client", lambda: remnawave._ResilientClient(FakeClient()))

    assert await remnawave.restart_node("node-uuid") is True


async def test_disable_user_calls_the_dedicated_action(monkeypatch):
    monkeypatch.setattr(remnawave.settings, "remnawave_url", "https://panel.example.test")
    monkeypatch.setattr(remnawave.settings, "remnawave_api_key", "test-api-key")
    calls = []

    class FakeClient:
        async def post(self, url, **kwargs):
            calls.append((str(url), kwargs))
            return httpx.Response(
                200,
                json={"response": {"id": 42, "status": "DISABLED"}},
                request=httpx.Request("POST", str(url)),
            )

    monkeypatch.setattr(remnawave, "_client", lambda: remnawave._ResilientClient(FakeClient()))

    user = await remnawave.disable_user(42)

    assert user["status"] == "DISABLED"
    assert calls[0][0] == "https://panel.example.test/api/users/42/actions/disable"
    assert calls[0][1]["headers"]["Authorization"] == "Bearer test-api-key"


async def test_disable_user_maps_already_disabled_to_specific_error(monkeypatch):
    monkeypatch.setattr(remnawave.settings, "remnawave_url", "https://panel.example.test")
    monkeypatch.setattr(remnawave.settings, "remnawave_api_key", "test-api-key")

    class FakeClient:
        async def post(self, url, **kwargs):
            return httpx.Response(
                400,
                json={"message": "User already disabled", "errorCode": "A029"},
                request=httpx.Request("POST", str(url)),
            )

    monkeypatch.setattr(remnawave, "_client", lambda: remnawave._ResilientClient(FakeClient()))

    with pytest.raises(remnawave.RemnawaveAlreadyDisabled, match=r"disable_user \[400\]"):
        await remnawave.disable_user(42)


async def test_disable_user_maps_missing_profile_to_not_found(monkeypatch):
    monkeypatch.setattr(remnawave.settings, "remnawave_url", "https://panel.example.test")
    monkeypatch.setattr(remnawave.settings, "remnawave_api_key", "test-api-key")

    class FakeClient:
        async def post(self, url, **kwargs):
            return httpx.Response(
                404,
                json={"message": "User not found"},
                request=httpx.Request("POST", str(url)),
            )

    monkeypatch.setattr(remnawave, "_client", lambda: remnawave._ResilientClient(FakeClient()))

    with pytest.raises(remnawave.RemnawaveNotFound, match=r"disable_user \[404\]"):
        await remnawave.disable_user(42)


async def test_get_user_hwid_devices_retries_transport_failure(monkeypatch):
    monkeypatch.setattr(remnawave.settings, "remnawave_url", "https://panel.example.test")
    monkeypatch.setattr(remnawave.settings, "remnawave_api_key", "test-api-key")
    response = httpx.Response(
        200,
        json={"response": {"devices": [{"hwid": "hwid-1", "createdAt": "2026-09-19T10:00:00Z"}]}},
        request=httpx.Request("GET", "https://panel.example.test/api/hwid/devices/42"),
    )
    calls = 0

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url, **kwargs):
            nonlocal calls
            assert str(url) == "https://panel.example.test/api/hwid/devices/42"
            assert kwargs["headers"]["Authorization"] == "Bearer test-api-key"
            assert kwargs["timeout"].read == remnawave.settings.remnawave_read_timeout_seconds
            calls += 1
            if calls == 1:
                raise httpx.ConnectError("temporary DNS failure")
            return response

    monkeypatch.setattr(remnawave, "_client", lambda: remnawave._ResilientClient(FakeClient()))
    monkeypatch.setattr(remnawave.settings, "remnawave_max_retries", 1)
    monkeypatch.setattr(remnawave.settings, "remnawave_retry_base_delay_seconds", 0.0)
    monkeypatch.setattr(remnawave.settings, "remnawave_devices_cache_ttl_seconds", 10)
    monkeypatch.setattr(remnawave.settings, "remnawave_devices_cache_max_entries", 10)
    monkeypatch.setattr(remnawave, "_remnawave_circuit_open", False)
    remnawave.clear_user_hwid_devices_cache()

    devices = await remnawave.get_user_hwid_devices(42)

    assert calls == 2
    assert devices[0]["hwid"] == "hwid-1"


async def test_get_user_hwid_devices_uses_stale_cache_after_transport_failure(monkeypatch):
    response = httpx.Response(
        200,
        json={"response": {"devices": [{"hwid": "hwid-1", "createdAt": "2026-09-19T10:00:00Z"}]}},
        request=httpx.Request("GET", "https://panel.example.test/api/hwid/devices/42"),
    )
    calls = 0

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, path):
            nonlocal calls
            calls += 1
            if calls == 1:
                return response
            raise httpx.ConnectError("temporary DNS failure")

    monkeypatch.setattr(remnawave, "_client", lambda: FakeClient())
    monkeypatch.setattr(remnawave.settings, "remnawave_max_retries", 0)
    monkeypatch.setattr(remnawave.settings, "remnawave_devices_cache_ttl_seconds", 0)
    monkeypatch.setattr(remnawave.settings, "remnawave_devices_stale_ttl_seconds", 300)
    monkeypatch.setattr(remnawave.settings, "remnawave_devices_cache_max_entries", 10)
    monkeypatch.setattr(remnawave, "_remnawave_circuit_open", False)
    remnawave.clear_user_hwid_devices_cache()

    assert (await remnawave.get_user_hwid_devices(42))[0]["hwid"] == "hwid-1"
    assert (await remnawave.get_user_hwid_devices(42))[0]["hwid"] == "hwid-1"
    assert calls == 2


async def test_resilient_client_reads_url_credentials_and_timeouts_per_request(monkeypatch):
    calls = []

    class FakeClient:
        async def get(self, url, **kwargs):
            calls.append((str(url), kwargs))
            return httpx.Response(
                200,
                json={"response": {}},
                request=httpx.Request("GET", str(url)),
            )

    client = remnawave._ResilientClient(FakeClient())
    monkeypatch.setattr(remnawave.settings, "remnawave_url", "https://panel-one.example")
    monkeypatch.setattr(remnawave.settings, "remnawave_api_key", "key-one")
    monkeypatch.setattr(remnawave.settings, "remnawave_connect_timeout_seconds", 1.0)
    monkeypatch.setattr(remnawave.settings, "remnawave_read_timeout_seconds", 2.0)
    monkeypatch.setattr(remnawave.settings, "remnawave_write_timeout_seconds", 3.0)
    monkeypatch.setattr(remnawave.settings, "remnawave_pool_timeout_seconds", 4.0)

    await client.get("/nodes/")

    monkeypatch.setattr(remnawave.settings, "remnawave_url", "https://panel-two.example/root/")
    monkeypatch.setattr(remnawave.settings, "remnawave_api_key", "key-two")
    monkeypatch.setattr(remnawave.settings, "remnawave_connect_timeout_seconds", 5.0)
    monkeypatch.setattr(remnawave.settings, "remnawave_read_timeout_seconds", 6.0)
    monkeypatch.setattr(remnawave.settings, "remnawave_write_timeout_seconds", 7.0)
    monkeypatch.setattr(remnawave.settings, "remnawave_pool_timeout_seconds", 8.0)

    await client.get("/nodes/")

    assert [call[0] for call in calls] == [
        "https://panel-one.example/api/nodes/",
        "https://panel-two.example/root/api/nodes/",
    ]
    assert [call[1]["headers"]["Authorization"] for call in calls] == [
        "Bearer key-one",
        "Bearer key-two",
    ]
    assert [
        (
            call[1]["timeout"].connect,
            call[1]["timeout"].read,
            call[1]["timeout"].write,
            call[1]["timeout"].pool,
        )
        for call in calls
    ] == [(1.0, 2.0, 3.0, 4.0), (5.0, 6.0, 7.0, 8.0)]
