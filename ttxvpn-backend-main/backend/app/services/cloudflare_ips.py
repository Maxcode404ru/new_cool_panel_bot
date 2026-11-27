import ipaddress
import sys
from collections.abc import Iterable

import httpx

_IP_LIST_URLS = (
    ("https://www.cloudflare.com/ips-v4/", 4),
    ("https://www.cloudflare.com/ips-v6/", 6),
)


def parse_networks(raw: str, version: int) -> tuple[str, ...]:
    networks: list[str] = []
    seen: set[str] = set()
    for line in raw.splitlines():
        candidate = line.strip()
        if not candidate or candidate.startswith("#"):
            continue
        network = ipaddress.ip_network(candidate, strict=True)
        if network.version != version:
            raise ValueError(f"unexpected IP version in Cloudflare list: {candidate}")
        normalized = str(network)
        if normalized not in seen:
            seen.add(normalized)
            networks.append(normalized)
    if not networks:
        raise ValueError(f"Cloudflare IP list for IPv{version} is empty")
    return tuple(networks)


def _fetch_networks(client: httpx.Client, url: str, version: int) -> tuple[str, ...]:
    response = client.get(url)
    response.raise_for_status()
    return parse_networks(response.text, version)


def fetch_cloudflare_networks(client: httpx.Client | None = None) -> tuple[str, ...]:
    if client is not None:
        return tuple(
            network
            for url, version in _IP_LIST_URLS
            for network in _fetch_networks(client, url, version)
        )

    with httpx.Client(timeout=10.0, follow_redirects=True) as http_client:
        return fetch_cloudflare_networks(http_client)


def format_networks(networks: Iterable[str]) -> str:
    return ",".join(networks)


def main() -> int:
    try:
        print(format_networks(fetch_cloudflare_networks()))
    except (httpx.HTTPError, ValueError) as exc:
        print(f"Cloudflare IP list fetch failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
