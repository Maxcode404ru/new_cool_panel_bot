import httpx
import pytest

from app.services import cloudflare_ips


class _Response:
    def __init__(self, text: str):
        self.text = text

    def raise_for_status(self):
        return None


class _Client:
    def __init__(self, responses: dict[str, str]):
        self.responses = responses

    def get(self, url: str):
        return _Response(self.responses[url])


def test_parse_networks_validates_ip_version_and_deduplicates():
    assert cloudflare_ips.parse_networks(
        "203.0.113.0/24\n203.0.113.0/24\n", 4
    ) == ("203.0.113.0/24",)

    with pytest.raises(ValueError):
        cloudflare_ips.parse_networks("2001:db8::/32", 4)


def test_fetch_cloudflare_networks_reads_both_official_lists():
    urls = {
        "https://www.cloudflare.com/ips-v4/": "203.0.113.0/24\n",
        "https://www.cloudflare.com/ips-v6/": "2001:db8::/32\n",
    }
    networks = cloudflare_ips.fetch_cloudflare_networks(_Client(urls))
    assert networks == ("203.0.113.0/24", "2001:db8::/32")


def test_fetch_cloudflare_networks_reports_http_failures():
    class _FailingClient:
        def get(self, _url):
            request = httpx.Request("GET", "https://www.cloudflare.com/ips-v4/")
            response = httpx.Response(503, request=request)
            response.raise_for_status()
            return response

    with pytest.raises(httpx.HTTPStatusError):
        cloudflare_ips.fetch_cloudflare_networks(_FailingClient())
