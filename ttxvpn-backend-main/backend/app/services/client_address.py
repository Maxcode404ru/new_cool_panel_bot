import ipaddress
import logging
from functools import lru_cache

from starlette.requests import Request

from app.config import settings

logger = logging.getLogger(__name__)

UNKNOWN_CLIENT = "unknown"


@lru_cache(maxsize=4)
def _trusted_networks(raw: str) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    networks = []
    for item in raw.split(","):
        candidate = item.strip()
        if not candidate:
            continue
        try:
            networks.append(ipaddress.ip_network(candidate, strict=False))
        except ValueError:
            logger.warning("Ignoring invalid TRUSTED_PROXY_NETWORKS entry: %r", candidate)
    return tuple(networks)


def _is_in_networks(raw: str | None, address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return any(address in network for network in _trusted_networks(raw or ""))


def _parse_address(raw: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    candidate = raw.strip()
    if not candidate:
        return None
    if candidate.startswith("["):
        candidate = candidate[1:].partition("]")[0]
    elif candidate.count(":") == 1:
        candidate = candidate.partition(":")[0]
    try:
        return ipaddress.ip_address(candidate)
    except ValueError:
        return None


def is_trusted_proxy(raw: str | None) -> bool:
    address = _parse_address(raw or "")
    if address is None:
        return False
    return _is_in_networks(settings.trusted_proxy_networks, address)


SOCKET_PEER_SCOPE_KEY = "twentur.socket_peer"

_cloudflare_misconfiguration_reported = False


def _is_cloudflare_hop(address: str) -> bool:
    parsed = _parse_address(address)
    return (
        settings.cloudflare_proxy_enabled
        and parsed is not None
        and _is_in_networks(settings.cloudflare_proxy_networks, parsed)
    )


def _is_proxy_hop(address: str) -> bool:
    return is_trusted_proxy(address) or _is_cloudflare_hop(address)


def _socket_peer(request: Request) -> str | None:
    scope = getattr(request, "scope", None)
    if isinstance(scope, dict) and scope.get(SOCKET_PEER_SCOPE_KEY):
        return scope[SOCKET_PEER_SCOPE_KEY]
    return request.client.host if request.client else None


def _report_cloudflare_misconfiguration(request: Request) -> None:
    global _cloudflare_misconfiguration_reported
    if _cloudflare_misconfiguration_reported or settings.cloudflare_proxy_enabled:
        return
    if not request.headers.get("cf-ray"):
        return
    _cloudflare_misconfiguration_reported = True
    logger.warning(
        "CONFIGURATION RISK: CF-Ray header observed while CLOUDFLARE_PROXY_ENABLED=false. "
        "A CF-Ray header alone does not establish that this request passed through Cloudflare; "
        "verify the ingress topology. If requests do pass through Cloudflare, client IPs may "
        "resolve to edge addresses and affect Turnstile challenges and per-client rate limits. "
        "Enable CLOUDFLARE_PROXY_ENABLED only when Cloudflare is part of the ingress, and keep "
        "the frontend egress IP in TRUSTED_PROXY_NETWORKS."
    )


def _forwarding_chain(request: Request) -> list[str]:
    peer = _socket_peer(request)
    if not peer:
        return []

    chain: list[str] = []
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded and _is_proxy_hop(peer):
        chain = [str(address) for item in forwarded.split(",") if (address := _parse_address(item))]
    elif is_trusted_proxy(peer) and not _is_cloudflare_hop(peer):
        real_ip = _parse_address(request.headers.get("x-real-ip", ""))
        if real_ip is not None:
            chain = [str(real_ip)]
    chain.append(peer)
    return chain


def _resolve_chain(request: Request) -> tuple[list[str], int]:
    chain = _forwarding_chain(request)
    if not chain:
        return chain, -1

    cloudflare_client = _parse_address(request.headers.get("cf-connecting-ip", ""))
    index = len(chain) - 1
    while index >= 0 and _is_proxy_hop(chain[index]):
        if _is_cloudflare_hop(chain[index]) and cloudflare_client is not None:
            if index == 0 or chain[index - 1] != str(cloudflare_client):
                chain.insert(index, str(cloudflare_client))
                index += 1
            cloudflare_client = None
        if index == 0:
            break
        index -= 1
    return chain, index


def client_ip(request: Request) -> str:
    _report_cloudflare_misconfiguration(request)
    chain, index = _resolve_chain(request)
    if index < 0:
        return UNKNOWN_CLIENT
    return chain[index]


def is_trusted_request_source(request: Request) -> bool:
    if not settings.cloudflare_proxy_enabled and request.headers.get("cf-ray"):
        return False
    chain, index = _resolve_chain(request)
    if index < 0:
        return False
    if _is_proxy_hop(chain[index]) or index + 1 == len(chain):
        source = chain[index]
    else:
        source = chain[index + 1]
    return is_trusted_proxy(source) and not _is_cloudflare_hop(source)
