import httpx
import pytest

from app.services import remnawave


def _prime_cache(monkeypatch):
    monkeypatch.setattr(remnawave, "_remnawave_circuit_open", False)
    monkeypatch.setattr(remnawave.settings, "remnawave_devices_cache_ttl_seconds", 300)
    monkeypatch.setattr(remnawave.settings, "remnawave_devices_stale_ttl_seconds", 3600)
    monkeypatch.setattr(remnawave.settings, "remnawave_devices_cache_max_entries", 10)
    remnawave.clear_user_hwid_devices_cache()
    remnawave._cache_devices(42, [{"hwid": "cached", "updatedAt": "2020-01-01T00:00:00Z"}])


async def test_fresh_devices_bypass_current_cache_and_refresh_normal_reads(monkeypatch):
    _prime_cache(monkeypatch)
    calls = []

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, path):
            calls.append(path)
            return httpx.Response(200, json={"response": {"devices": [{"hwid": "fresh"}]}})

    monkeypatch.setattr(remnawave, "_client", Client)
    assert await remnawave.get_user_hwid_devices(42, fresh=True) == [{"hwid": "fresh"}]
    assert await remnawave.get_user_hwid_devices(42) == [{"hwid": "fresh"}]
    assert calls == ["/hwid/devices/42"]


@pytest.mark.parametrize("error", [
    httpx.ConnectError("unavailable"),
    remnawave.RemnawaveUnavailable("unavailable", kind="connect"),
])
async def test_fresh_devices_never_degrade_to_cached_data(monkeypatch, error):
    _prime_cache(monkeypatch)

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, path):
            raise error

    monkeypatch.setattr(remnawave, "_client", Client)
    with pytest.raises(remnawave.RemnawaveUnavailable):
        await remnawave.get_user_hwid_devices(42, fresh=True)
    assert (await remnawave.get_user_hwid_devices(42))[0]["hwid"] == "cached"


async def test_fresh_devices_fail_closed_while_circuit_is_open(monkeypatch):
    _prime_cache(monkeypatch)
    monkeypatch.setattr(remnawave, "_remnawave_circuit_open", True)
    with pytest.raises(remnawave.RemnawaveUnavailable):
        await remnawave.get_user_hwid_devices(42, fresh=True)
