import pytest

from app.config import settings
from app.services import client_address
from app.services.client_address import client_ip, is_trusted_proxy, is_trusted_request_source


class _Client:
    def __init__(self, host):
        self.host = host


class _Request:
    def __init__(self, host, headers=None):
        self.client = _Client(host) if host is not None else None
        self.headers = headers or {}


@pytest.fixture(autouse=True)
def _clear_network_cache():
    client_address._trusted_networks.cache_clear()
    yield
    client_address._trusted_networks.cache_clear()


def test_direct_client_address_is_used_unchanged():
    request = _Request("203.0.113.7")
    assert client_ip(request) == "203.0.113.7"


def test_forwarded_header_from_an_untrusted_peer_is_ignored():
    request = _Request("203.0.113.7", {"x-forwarded-for": "198.51.100.1"})
    assert client_ip(request) == "203.0.113.7"


def test_forwarded_header_from_a_trusted_proxy_is_honored():
    request = _Request("172.20.0.1", {"x-forwarded-for": "198.51.100.1"})
    assert client_ip(request) == "198.51.100.1"


def test_client_supplied_prefix_cannot_shadow_the_real_address():
    request = _Request(
        "172.20.0.1",
        {"x-forwarded-for": "1.2.3.4, 5.6.7.8, 198.51.100.1"},
    )
    assert client_ip(request) == "198.51.100.1"


def test_chained_trusted_proxies_are_skipped():
    request = _Request(
        "172.20.0.1",
        {"x-forwarded-for": "198.51.100.1, 10.0.0.5, 172.20.0.1"},
    )
    assert client_ip(request) == "198.51.100.1"


def test_x_real_ip_is_used_when_forwarded_for_is_absent():
    request = _Request("172.20.0.1", {"x-real-ip": "198.51.100.9"})
    assert client_ip(request) == "198.51.100.9"


def test_x_real_ip_from_an_untrusted_peer_is_ignored():
    request = _Request("203.0.113.7", {"x-real-ip": "198.51.100.9"})
    assert client_ip(request) == "203.0.113.7"


def test_explicit_remote_frontend_network_is_honored(monkeypatch):
    monkeypatch.setattr(settings, "trusted_proxy_networks", "198.51.100.10/32")
    request = _Request("198.51.100.10", {"x-forwarded-for": "203.0.113.7"})
    assert client_ip(request) == "203.0.113.7"


def test_cloudflare_peer_uses_cf_connecting_ip(monkeypatch):
    monkeypatch.setattr(settings, "cloudflare_proxy_enabled", True)
    monkeypatch.setattr(settings, "cloudflare_proxy_networks", "198.51.100.0/24")
    monkeypatch.setattr(settings, "trusted_proxy_networks", "198.51.100.0/24")
    request = _Request(
        "198.51.100.10",
        {"cf-connecting-ip": "203.0.113.7", "x-forwarded-for": "10.0.0.4"},
    )
    assert client_ip(request) == "203.0.113.7"


def test_cloudflare_frontend_chain_uses_original_client_ip(monkeypatch):
    monkeypatch.setattr(settings, "cloudflare_proxy_enabled", True)
    monkeypatch.setattr(settings, "cloudflare_proxy_networks", "198.51.100.0/24")
    monkeypatch.setattr(settings, "trusted_proxy_networks", "198.51.100.0/24,192.0.2.10/32")
    request = _Request(
        "198.51.100.10",
        {
            "cf-connecting-ip": "192.0.2.10",
            "x-forwarded-for": "203.0.113.7, 192.0.2.10",
        },
    )
    assert client_ip(request) == "203.0.113.7"


def test_cloudflare_header_from_an_untrusted_peer_is_ignored(monkeypatch):
    monkeypatch.setattr(settings, "cloudflare_proxy_enabled", True)
    monkeypatch.setattr(settings, "cloudflare_proxy_networks", "198.51.100.0/24")
    request = _Request("203.0.113.9", {"cf-connecting-ip": "198.51.100.10"})
    assert client_ip(request) == "203.0.113.9"


def test_cloudflare_headers_are_ignored_when_feature_is_disabled(monkeypatch):
    monkeypatch.setattr(settings, "cloudflare_proxy_enabled", False)
    monkeypatch.setattr(settings, "cloudflare_proxy_networks", "198.51.100.0/24")
    request = _Request("198.51.100.10", {"cf-connecting-ip": "203.0.113.7"})
    assert client_ip(request) == "198.51.100.10"


def test_trusted_peer_without_any_forwarded_header_falls_back_to_the_peer():
    request = _Request("172.20.0.1")
    assert client_ip(request) == "172.20.0.1"


def test_missing_client_is_reported_as_unknown():
    assert client_ip(_Request(None)) == "unknown"


@pytest.mark.parametrize(
    ("forwarded", "expected"),
    [
        ("  198.51.100.1  ", "198.51.100.1"),
        ("198.51.100.1:51234", "198.51.100.1"),
        ("[2001:db8::1]:443", "2001:db8::1"),
        ("2001:db8::1", "2001:db8::1"),
        ("not-an-address, 198.51.100.1", "198.51.100.1"),
    ],
)
def test_forwarded_values_are_parsed_tolerantly(forwarded, expected):
    request = _Request("172.20.0.1", {"x-forwarded-for": forwarded})
    assert client_ip(request) == expected


def test_garbage_only_forwarded_header_falls_back_to_the_peer():
    request = _Request("172.20.0.1", {"x-forwarded-for": "nonsense, also-nonsense"})
    assert client_ip(request) == "172.20.0.1"


def test_docker_bridge_and_loopback_are_trusted_by_default():
    assert is_trusted_proxy("172.20.0.1")
    assert is_trusted_proxy("127.0.0.1")
    assert not is_trusted_proxy("203.0.113.7")


def test_invalid_configured_network_is_dropped_without_breaking_the_rest(monkeypatch):
    monkeypatch.setattr(settings, "trusted_proxy_networks", "10.0.0.0/8,not-a-network")
    client_address._trusted_networks.cache_clear()
    assert is_trusted_proxy("10.1.2.3")
    assert not is_trusted_proxy("172.20.0.1")


def test_trusted_request_source_accepts_a_configured_frontend_peer():
    request = _Request("172.20.0.1")
    assert is_trusted_request_source(request)


def test_cloudflare_request_source_requires_a_trusted_origin_address(monkeypatch):
    monkeypatch.setattr(settings, "cloudflare_proxy_enabled", True)
    monkeypatch.setattr(settings, "cloudflare_proxy_networks", "198.51.100.0/24")
    monkeypatch.setattr(settings, "trusted_proxy_networks", "192.0.2.10/32")

    frontend = _Request(
        "198.51.100.10",
        {"cf-connecting-ip": "192.0.2.10"},
    )
    browser = _Request(
        "198.51.100.10",
        {"cf-connecting-ip": "203.0.113.7"},
    )
    assert is_trusted_request_source(frontend)
    assert not is_trusted_request_source(browser)


# ─── Production proxy chains through the ASGI middleware ─────────────────────

import httpx
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from app.middleware.forwarded_headers import ForwardedHeadersMiddleware

_NGINX_GATEWAY = "172.18.0.1"
_FRONTEND = "192.0.2.10"
_CLOUDFLARE_NETWORK = "198.51.100.0/24"
_USER = "203.0.113.50"
_ATTACKER = "203.0.113.66"


async def _echo(request):
    return JSONResponse({
        "client_ip": client_ip(request),
        "trusted_source": is_trusted_request_source(request),
        "scope_client": request.client.host,
    })


async def _call(headers, *, peer=_NGINX_GATEWAY):
    app = ForwardedHeadersMiddleware(
        Starlette(routes=[Route("/", _echo)]),
        trusted_hosts=settings.trusted_proxy_networks,
    )
    transport = httpx.ASGITransport(app=app, client=(peer, 50000))
    async with httpx.AsyncClient(transport=transport, base_url="http://backend") as http:
        response = await http.get("/", headers=headers)
    return response.json()


@pytest.fixture
def cloudflare_topology(monkeypatch):
    monkeypatch.setattr(settings, "cloudflare_proxy_enabled", True)
    monkeypatch.setattr(settings, "cloudflare_proxy_networks", _CLOUDFLARE_NETWORK)
    monkeypatch.setattr(
        settings,
        "trusted_proxy_networks",
        f"172.16.0.0/12,{_FRONTEND}/32,{_CLOUDFLARE_NETWORK}",
    )


@pytest.mark.parametrize("edge", ["198.51.100.10", "198.51.100.200"])
async def test_frontend_via_cloudflare_and_nginx_resolves_a_stable_user_ip(cloudflare_topology, edge):
    result = await _call({
        "x-forwarded-for": f"{_USER}, {_FRONTEND}, {edge}",
        "cf-connecting-ip": _FRONTEND,
        "cf-ray": "test",
    })
    assert result == {"client_ip": _USER, "trusted_source": True, "scope_client": _USER}


async def test_browser_directly_via_cloudflare_is_not_a_trusted_source(cloudflare_topology):
    result = await _call({
        "x-forwarded-for": f"{_ATTACKER}, 198.51.100.10",
        "cf-connecting-ip": _ATTACKER,
    })
    assert result["client_ip"] == _ATTACKER
    assert result["trusted_source"] is False


async def test_spoofed_frontend_hop_via_cloudflare_is_not_trusted(cloudflare_topology):
    result = await _call({
        "x-forwarded-for": f"{_USER}, {_FRONTEND}, {_ATTACKER}, 198.51.100.10",
        "cf-connecting-ip": _ATTACKER,
    })
    assert result["client_ip"] == _ATTACKER
    assert result["trusted_source"] is False


async def test_cloudflare_connecting_ip_fills_a_missing_forwarded_hop(cloudflare_topology):
    result = await _call({
        "x-forwarded-for": "198.51.100.10",
        "cf-connecting-ip": _ATTACKER,
    })
    assert result["client_ip"] == _ATTACKER
    assert result["trusted_source"] is False


async def test_frontend_directly_via_nginx_bypassing_cloudflare_is_trusted(cloudflare_topology):
    result = await _call({"x-forwarded-for": f"{_USER}, {_FRONTEND}"})
    assert result == {"client_ip": _USER, "trusted_source": True, "scope_client": _USER}


async def test_unlisted_direct_origin_peer_cannot_claim_a_user_address(cloudflare_topology):
    result = await _call({"x-forwarded-for": f"{_USER}, {_ATTACKER}"})
    assert result["client_ip"] == _ATTACKER


@pytest.fixture
def dns_only_topology(monkeypatch):
    monkeypatch.setattr(settings, "cloudflare_proxy_enabled", False)
    monkeypatch.setattr(settings, "cloudflare_proxy_networks", "")
    monkeypatch.setattr(settings, "trusted_proxy_networks", f"172.16.0.0/12,{_FRONTEND}/32")


async def test_frontend_via_nginx_without_cloudflare_is_trusted(dns_only_topology):
    result = await _call({"x-forwarded-for": f"{_USER}, {_FRONTEND}"})
    assert result == {"client_ip": _USER, "trusted_source": True, "scope_client": _USER}


async def test_direct_caller_via_nginx_is_a_trusted_source(dns_only_topology):
    result = await _call({"x-forwarded-for": _ATTACKER})
    assert result["client_ip"] == _ATTACKER
    assert result["trusted_source"] is True


async def test_cloudflare_worker_cannot_spoof_the_client_without_the_flag(dns_only_topology):
    result = await _call({
        "x-forwarded-for": "198.51.100.10",
        "cf-connecting-ip": _USER,
        "cf-ray": "test",
    })
    assert result["client_ip"] == "198.51.100.10"
    assert result["trusted_source"] is False


async def test_local_frontend_container_is_a_trusted_source():
    result = await _call({"x-forwarded-for": _USER}, peer="172.20.0.5")
    assert result["client_ip"] == _USER
    assert result["trusted_source"] is True


async def test_disabled_cloudflare_proxy_is_reported_once(monkeypatch, caplog):
    monkeypatch.setattr(settings, "cloudflare_proxy_enabled", False)
    monkeypatch.setattr(client_address, "_cloudflare_misconfiguration_reported", False)
    headers = {"x-forwarded-for": f"{_USER}, {_FRONTEND}, 198.51.100.10", "cf-ray": "test"}
    with caplog.at_level("WARNING", logger="app.services.client_address"):
        result = await _call(headers)
        await _call(headers)
    assert result["client_ip"] == "198.51.100.10"
    assert result["trusted_source"] is False
    assert sum("CLOUDFLARE_PROXY_ENABLED=false" in record.message for record in caplog.records) == 1
    warning = next(record.message for record in caplog.records if "CONFIGURATION RISK" in record.message)
    assert "CF-Ray header alone does not establish" in warning
    assert "requests arrive through Cloudflare" not in warning
