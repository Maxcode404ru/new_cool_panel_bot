import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
import logging
import random
import socket
import time
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.config import settings
from app.services import http_clients

logger = logging.getLogger(__name__)


class RemnawaveError(Exception):
    pass


class RemnawaveUnavailable(RemnawaveError):
    def __init__(self, message: str, *, kind: str = "http") -> None:
        super().__init__(message)
        self.kind = kind


class RemnawaveNotFound(RemnawaveError):
    pass


class RemnawaveDeviceNotFound(RemnawaveNotFound):
    pass


class RemnawaveJobNotFound(RemnawaveNotFound):
    pass


class RemnawaveSquadNotFound(RemnawaveError):
    pass


class RemnawaveShortUuidTaken(RemnawaveError):
    pass


class RemnawaveUsernameTaken(RemnawaveError):
    pass


class RemnawaveSubscriptionUuidTaken(RemnawaveError):
    pass


class RemnawaveAlreadyDisabled(RemnawaveError):
    pass


class RemnawaveAuthError(RemnawaveError):
    pass


class RemnawaveUnexpectedResponse(RemnawaveError):
    pass


def normalize_panel_traffic_limit(value: int | None) -> int | None:
    return None if not value else int(value)


def traffic_limit_matches(panel_value: int | None, desired: int | None) -> bool:
    return (panel_value or 0) == (desired or 0)


MAX_ERROR_BODY_LENGTH = 512
_TRANSIENT_FAILURE_KINDS = frozenset({"dns", "connect", "timeout", "network", "transport"})
_device_cache: dict[int, tuple[float, list[dict[str, Any]]]] = {}
_remnawave_circuit_open = False
_last_ping_failure_kind: str | None = None


def _exception_kind(exc: BaseException) -> str:
    seen: set[int] = set()
    pending: list[BaseException | None] = [exc]
    while pending:
        current = pending.pop()
        if current is None or id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, socket.gaierror):
            return "dns"
        if isinstance(current, httpx.TimeoutException):
            return "timeout"
        if isinstance(current, httpx.ConnectError):
            return "connect"
        if isinstance(current, httpx.NetworkError):
            return "network"
        if isinstance(current, httpx.TransportError):
            return "transport"
        pending.extend((current.__cause__, current.__context__))

    message = str(exc).lower()
    if any(value in message for value in (
        "temporary failure in name resolution",
        "name or service not known",
        "nodename nor servname provided",
        "getaddrinfo failed",
    )):
        return "dns"
    return "unknown"


def _unavailable(exc: BaseException) -> RemnawaveUnavailable:
    return RemnawaveUnavailable(str(exc) or type(exc).__name__, kind=_exception_kind(exc))


def is_transient_unavailable(exc: BaseException) -> bool:
    return isinstance(exc, RemnawaveUnavailable) and exc.kind in _TRANSIENT_FAILURE_KINDS


def unavailable_http_status(exc: BaseException) -> int:
    return 503 if is_transient_unavailable(exc) else 502


def _target_host() -> str:
    parsed = urlsplit(settings.remnawave_url.strip())
    return parsed.hostname or "unconfigured"


def _copy_devices(devices: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [dict(device) for device in devices]


def _cache_devices(user_id: int, devices: list[dict[str, Any]]) -> None:
    max_entries = settings.remnawave_devices_cache_max_entries
    if max_entries <= 0:
        return
    if len(_device_cache) >= max_entries and user_id not in _device_cache:
        oldest_user_id = min(_device_cache, key=lambda cached_id: _device_cache[cached_id][0])
        _device_cache.pop(oldest_user_id, None)
    _device_cache[user_id] = (time.monotonic(), _copy_devices(devices))


def _cached_devices(user_id: int, *, allow_stale: bool) -> list[dict[str, Any]] | None:
    cached = _device_cache.get(user_id)
    if cached is None:
        return None
    fetched_at, devices = cached
    age = time.monotonic() - fetched_at
    ttl = settings.remnawave_devices_stale_ttl_seconds if allow_stale else settings.remnawave_devices_cache_ttl_seconds
    if age > ttl:
        if allow_stale:
            _device_cache.pop(user_id, None)
        return None
    return _copy_devices(devices)


def invalidate_user_hwid_devices_cache(user_id: int) -> None:
    _device_cache.pop(user_id, None)


def clear_user_hwid_devices_cache() -> None:
    _device_cache.clear()


def parse_datetime(raw: str | None) -> datetime | None:
    if not raw:
        return None
    return datetime.fromisoformat(raw.replace("Z", "+00:00"))


def last_ping_failure_kind() -> str | None:
    return _last_ping_failure_kind


def _retry_delay(attempt: int) -> float:
    base = settings.remnawave_retry_base_delay_seconds * (2 ** attempt)
    jitter = random.uniform(0, base * 0.25) if base else 0.0
    return min(settings.remnawave_retry_max_delay_seconds, base + jitter)


def _response_retry_delay(response: httpx.Response, attempt: int) -> float | None:
    retry_after = response.headers.get("retry-after")
    if retry_after:
        try:
            delay = float(retry_after)
        except ValueError:
            delay = None
        if delay is not None:
            if delay < 0 or delay > settings.remnawave_retry_max_delay_seconds:
                return None
            return delay
    return _retry_delay(attempt)


def _close_response(response: httpx.Response) -> None:
    try:
        response.close()
    except Exception:  # pragma: no cover
        logger.debug("Failed to close a retryable Remnawave response")


async def _request_with_retry(
    request: Callable[..., Awaitable[httpx.Response]],
    method: str,
    path: str,
    **kwargs: Any,
) -> httpx.Response:
    max_attempts = settings.remnawave_max_retries + 1 if method == "GET" else 1
    for attempt in range(max_attempts):
        try:
            response = await request(path, **kwargs)
        except httpx.TransportError as exc:
            if attempt + 1 >= max_attempts:
                logger.warning(
                    "Remnawave request failed: method=%s path=%s host=%s kind=%s attempts=%d",
                    method, path, _target_host(), _exception_kind(exc), attempt + 1,
                )
                raise
            delay = _retry_delay(attempt)
            logger.warning(
                "Remnawave request retry: method=%s path=%s host=%s kind=%s attempt=%d/%d delay=%.2fs",
                method, path, _target_host(), _exception_kind(exc), attempt + 1, max_attempts, delay,
            )
            await asyncio.sleep(delay)
            continue

        if method == "GET" and (response.status_code == 429 or response.status_code >= 500):
            if attempt + 1 < max_attempts:
                delay = _response_retry_delay(response, attempt)
                if delay is not None:
                    logger.warning(
                        "Remnawave request retry: method=%s path=%s host=%s status=%d attempt=%d/%d delay=%.2fs",
                        method, path, _target_host(), response.status_code, attempt + 1, max_attempts, delay,
                    )
                    _close_response(response)
                    await asyncio.sleep(delay)
                    continue
        return response

    raise AssertionError("Remnawave request loop exited without a response")


async def _request_once(
    request: Callable[..., Awaitable[httpx.Response]],
    method: str,
    path: str,
    **kwargs: Any,
) -> httpx.Response:
    try:
        return await request(path, **kwargs)
    except httpx.TransportError as exc:
        logger.warning(
            "Remnawave request failed: method=%s path=%s host=%s kind=%s attempts=1",
            method, path, _target_host(), _exception_kind(exc),
        )
        raise


class _ResilientClient:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def __aenter__(self) -> "_ResilientClient":
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    async def aclose(self) -> None:
        return None

    async def _send(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        headers = httpx.Headers(kwargs.pop("headers", None))
        headers.update(_auth_headers())
        kwargs.setdefault(
            "timeout",
            httpx.Timeout(
                connect=settings.remnawave_connect_timeout_seconds,
                read=settings.remnawave_read_timeout_seconds,
                write=settings.remnawave_write_timeout_seconds,
                pool=settings.remnawave_pool_timeout_seconds,
            ),
        )
        url = _base_url().rstrip("/") + path
        return await getattr(self._client, method.lower())(
            url,
            headers=headers,
            **kwargs,
        )

    async def _get(self, path: str, **kwargs: Any) -> httpx.Response:
        return await self._send("GET", path, **kwargs)

    async def _post(self, path: str, **kwargs: Any) -> httpx.Response:
        return await self._send("POST", path, **kwargs)

    async def _patch(self, path: str, **kwargs: Any) -> httpx.Response:
        return await self._send("PATCH", path, **kwargs)

    async def _delete(self, path: str, **kwargs: Any) -> httpx.Response:
        return await self._send("DELETE", path, **kwargs)

    async def get(self, path: str, **kwargs: Any) -> httpx.Response:
        return await _request_with_retry(self._get, "GET", path, **kwargs)

    async def post(self, path: str, **kwargs: Any) -> httpx.Response:
        return await _request_once(self._post, "POST", path, **kwargs)

    async def patch(self, path: str, **kwargs: Any) -> httpx.Response:
        return await _request_once(self._patch, "PATCH", path, **kwargs)

    async def delete(self, path: str, **kwargs: Any) -> httpx.Response:
        return await _request_once(self._delete, "DELETE", path, **kwargs)


def remnawave_url_value() -> str:
    return settings.remnawave_url


def remnawave_api_key_value() -> str:
    return settings.remnawave_api_key


def set_runtime_credentials(url: str, api_key: str) -> None:
    global _last_ping_failure_kind, _remnawave_circuit_open
    settings.remnawave_url = url
    settings.remnawave_api_key = api_key
    _remnawave_circuit_open = False
    _last_ping_failure_kind = None
    clear_user_hwid_devices_cache()


def _response_error(action: str, resp: httpx.Response) -> str:
    ray_id = resp.headers.get("cf-ray")
    content_type = resp.headers.get("content-type", "").lower()
    if "html" in content_type:
        detail = "HTML error response"
    else:
        body = " ".join(resp.text.split())
        detail = body[:MAX_ERROR_BODY_LENGTH]
        if len(body) > MAX_ERROR_BODY_LENGTH:
            detail += "…"
    suffix = f" cf_ray={ray_id}" if ray_id else ""
    return f"{action} [{resp.status_code}]: {detail}{suffix}"


def _response_error_code(resp: httpx.Response) -> str | None:
    try:
        return resp.json().get("errorCode")
    except Exception:
        return None


def _raise_for_response(action: str, resp: httpx.Response) -> None:
    # A gateway or server failure does not prove that the mutation was rejected,
    # even if the body happens to carry an application error code.
    if resp.status_code in (408, 429) or resp.status_code >= 500:
        raise RemnawaveUnavailable(_response_error(action, resp))
    error_code = _response_error_code(resp)
    if error_code == "A018":
        raise RemnawaveSquadNotFound(_response_error(action, resp))
    if error_code == "A019":
        raise RemnawaveUsernameTaken(_response_error(action, resp))
    if error_code == "A020":
        raise RemnawaveShortUuidTaken(_response_error(action, resp))
    if error_code == "A021":
        raise RemnawaveSubscriptionUuidTaken(_response_error(action, resp))
    if error_code == "A029":
        raise RemnawaveAlreadyDisabled(_response_error(action, resp))
    raise RemnawaveError(_response_error(action, resp))


def _base_url() -> str:
    return settings.remnawave_url.rstrip("/") + "/api"


def get_user_admin_url(remnawave_id: int | None) -> str | None:
    if remnawave_id is None or remnawave_id <= 0:
        return None
    parsed = urlsplit(settings.remnawave_url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.query or parsed.fragment:
        return None
    return f"{settings.remnawave_url.rstrip('/')}/users/{remnawave_id}"


def _auth_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {settings.remnawave_api_key}"}


def _client() -> _ResilientClient:
    return _ResilientClient(http_clients.remnawave_client())


# ─── Users ───────────────────────────────────────────────────────────────────

async def create_user(
    username: str,
    expire_at: datetime,
    telegram_id: int | None = None,
    email: str | None = None,
    traffic_limit_bytes: int | None = None,
    traffic_limit_strategy: str = "NO_RESET",
    hwid_device_limit: int | None = None,
    active_internal_squads: list[str] | None = None,
    description: str | None = None,
    tag: str | None = None,
    short_uuid: str | None = None,
    status: str = "ACTIVE",
    vless_uuid: str | None = None,
    trojan_password: str | None = None,
    ss_password: str | None = None,
    created_at: datetime | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "username": username,
        "expireAt": expire_at.isoformat(),
        "status": status,
        "trafficLimitStrategy": traffic_limit_strategy,
    }
    if telegram_id is not None:
        payload["telegramId"] = telegram_id
    if email is not None:
        payload["email"] = email
    if traffic_limit_bytes is not None:
        payload["trafficLimitBytes"] = traffic_limit_bytes
    if hwid_device_limit is not None:
        payload["hwidDeviceLimit"] = hwid_device_limit
    if active_internal_squads is not None:
        payload["activeInternalSquads"] = active_internal_squads
    if description is not None:
        payload["description"] = description
    if tag is not None:
        payload["tag"] = tag
    if short_uuid is not None:
        payload["shortUuid"] = short_uuid
    if vless_uuid is not None:
        payload["vlessUuid"] = vless_uuid
    if trojan_password is not None:
        payload["trojanPassword"] = trojan_password
    if ss_password is not None:
        payload["ssPassword"] = ss_password
    if created_at is not None:
        payload["createdAt"] = created_at.isoformat()

    try:
        async with _client() as c:
            resp = await c.post("/users", json=payload)
            if resp.status_code == 201:
                return resp.json()["response"]
            _raise_for_response("create_user", resp)
    except RemnawaveError:
        raise
    except Exception as exc:
        raise _unavailable(exc) from exc


async def update_user(
    remnawave_id: int,
    expire_at: datetime | None = None,
    email: str | None = None,
    traffic_limit_bytes: int | None = None,
    status: str | None = None,
    traffic_limit_strategy: str | None = None,
    hwid_device_limit: int | None = None,
    active_internal_squads: list[str] | None = None,
    description: str | None = None,
    tag: str | None = None,
    clear_traffic_limit: bool = False,
) -> dict[str, Any]:
    payload: dict[str, Any] = {"id": remnawave_id}
    if expire_at is not None:
        payload["expireAt"] = expire_at.isoformat()
    if email is not None:
        payload["email"] = email
    if clear_traffic_limit:
        payload["trafficLimitBytes"] = 0
    elif traffic_limit_bytes is not None:
        payload["trafficLimitBytes"] = traffic_limit_bytes
    if status is not None:
        payload["status"] = status
    if traffic_limit_strategy is not None:
        payload["trafficLimitStrategy"] = traffic_limit_strategy
    if hwid_device_limit is not None:
        payload["hwidDeviceLimit"] = hwid_device_limit
    if active_internal_squads is not None:
        payload["activeInternalSquads"] = active_internal_squads
    if description is not None:
        payload["description"] = description
    if tag is not None:
        payload["tag"] = tag

    try:
        async with _client() as c:
            resp = await c.patch("/users", json=payload)
            if resp.status_code == 200:
                return resp.json()["response"]
            if resp.status_code == 404:
                raise RemnawaveNotFound(f"update_user [404]: no Remnawave user with id={remnawave_id}")
            _raise_for_response("update_user", resp)
    except RemnawaveError:
        raise
    except Exception as exc:
        raise _unavailable(exc) from exc


async def disable_user(user_id: int) -> dict[str, Any]:
    try:
        async with _client() as c:
            resp = await c.post(f"/users/{user_id}/actions/disable")
            if resp.status_code == 200:
                return resp.json()["response"]
            if resp.status_code == 404:
                raise RemnawaveNotFound(f"disable_user [404]: no Remnawave user with id={user_id}")
            _raise_for_response("disable_user", resp)
    except RemnawaveError:
        raise
    except Exception as exc:
        raise _unavailable(exc) from exc


async def get_user_by_id(user_id: int) -> dict[str, Any]:
    try:
        async with _client() as c:
            resp = await c.get(f"/users/{user_id}")
            if resp.status_code == 200:
                return resp.json()["response"]
            if resp.status_code == 404:
                raise RemnawaveNotFound(f"get_user_by_id [404]: no Remnawave user with id={user_id}")
            _raise_for_response("get_user_by_id", resp)
    except RemnawaveError:
        raise
    except Exception as exc:
        raise _unavailable(exc) from exc


async def revoke_subscription(user_id: int) -> dict[str, Any]:
    try:
        async with _client() as c:
            resp = await c.post(f"/users/{user_id}/actions/revoke")
            if resp.status_code in (200, 201):
                return resp.json()["response"]
            if resp.status_code == 404:
                raise RemnawaveNotFound(f"revoke_subscription [404]: no Remnawave user with id={user_id}")
            raise RemnawaveError(f"revoke_subscription [{resp.status_code}]: {resp.text}")
    except RemnawaveError:
        raise
    except Exception as exc:
        raise _unavailable(exc) from exc


async def reset_user_traffic(user_id: int) -> dict[str, Any]:
    try:
        async with _client() as c:
            resp = await c.post(f"/users/{user_id}/actions/reset-traffic")
            if resp.status_code in (200, 201):
                return resp.json()["response"]
            if resp.status_code == 404:
                raise RemnawaveNotFound(f"reset_user_traffic [404]: no Remnawave user with id={user_id}")
            raise RemnawaveError(f"reset_user_traffic [{resp.status_code}]: {resp.text}")
    except RemnawaveError:
        raise
    except Exception as exc:
        raise _unavailable(exc) from exc


async def delete_user(user_id: int) -> bool:
    try:
        async with _client() as c:
            resp = await c.delete(f"/users/{user_id}")
            if resp.status_code in (200, 204):
                return True
            if resp.status_code == 404:
                return True
            raise RemnawaveError(f"delete_user [{resp.status_code}]: {resp.text}")
    except RemnawaveError:
        raise
    except Exception as exc:
        raise _unavailable(exc) from exc


def _strict_response_error_code(resp: httpx.Response) -> str | None:
    try:
        body = resp.json()
    except Exception:
        return None
    if not isinstance(body, dict):
        return None
    value = body.get("errorCode")
    return value if isinstance(value, str) else None


async def get_user_for_cleanup(user_id: int) -> dict[str, Any] | None:
    """Read one profile by numeric id, distinguishing confirmed absence (A025).

    The regular ``get_user_by_id`` treats every 404 as absence.  Profile
    cleanup must only complete on the panel's explicit ``A025``
    ``USER_NOT_FOUND`` response; a generic route/gateway 404 is ambiguous.
    """
    if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
        raise RemnawaveError("get_user_for_cleanup: invalid numeric id")
    try:
        async with _client() as c:
            resp = await c.get(f"/users/{user_id}")
            if resp.status_code == 200:
                try:
                    raw = resp.json()
                except Exception as exc:
                    raise RemnawaveUnexpectedResponse(
                        "get_user_for_cleanup: invalid JSON response"
                    ) from exc
                data = raw.get("response") if isinstance(raw, dict) else None
                if not isinstance(data, dict):
                    raise RemnawaveUnexpectedResponse(
                        "get_user_for_cleanup: response has no profile object"
                    )
                response_id = data.get("id")
                if isinstance(response_id, bool) or not isinstance(response_id, int):
                    raise RemnawaveUnexpectedResponse(
                        "get_user_for_cleanup: profile id is invalid"
                    )
                return data
            if resp.status_code == 404:
                if _strict_response_error_code(resp) == "A025":
                    return None
                raise RemnawaveUnexpectedResponse(
                    "get_user_for_cleanup: ambiguous 404 response"
                )
            if resp.status_code in (401, 403):
                raise RemnawaveAuthError(
                    f"get_user_for_cleanup [{resp.status_code}]: authentication failed"
                )
            if resp.status_code in (408, 429) or resp.status_code >= 500:
                raise RemnawaveUnavailable(
                    f"get_user_for_cleanup [{resp.status_code}]", kind="http"
                )
            raise RemnawaveUnexpectedResponse(
                f"get_user_for_cleanup [{resp.status_code}]: unexpected response"
            )
    except RemnawaveError:
        raise
    except Exception as exc:
        raise _unavailable(exc) from exc


async def delete_user_for_cleanup(user_id: int) -> str:
    """Delete one numeric profile id and return ``deleted``/``already_absent``.

    Only HTTP 204 confirms deletion and only HTTP 404 with error code
    ``A025`` confirms that the exact profile is already absent.  Every other
    response is reported as an error so a durable cleanup worker can retry or
    stop for operator review without suppressing ambiguous outcomes.
    """
    if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
        raise RemnawaveError("delete_user_for_cleanup: invalid numeric id")
    try:
        async with _client() as c:
            resp = await c.delete(f"/users/{user_id}")
            if resp.status_code == 204:
                return "deleted"
            if resp.status_code == 200:
                raise RemnawaveUnexpectedResponse(
                    "delete_user_for_cleanup: ambiguous 200 response"
                )
            if resp.status_code == 404:
                if _strict_response_error_code(resp) == "A025":
                    return "already_absent"
                raise RemnawaveUnexpectedResponse(
                    "delete_user_for_cleanup: ambiguous 404 response"
                )
            if resp.status_code in (401, 403):
                raise RemnawaveAuthError(
                    f"delete_user_for_cleanup [{resp.status_code}]: authentication failed"
                )
            if resp.status_code in (408, 429) or resp.status_code >= 500:
                raise RemnawaveUnavailable(
                    f"delete_user_for_cleanup [{resp.status_code}]", kind="http"
                )
            raise RemnawaveError(
                f"delete_user_for_cleanup [{resp.status_code}]: rejected"
            )
    except RemnawaveError:
        raise
    except Exception as exc:
        raise _unavailable(exc) from exc


async def get_user_subscription_request_history(user_id: int) -> dict[str, Any]:
    try:
        async with _client() as c:
            resp = await c.get(f"/users/{user_id}/subscription-request-history")
            if resp.status_code == 200:
                return resp.json()["response"]
            if resp.status_code == 404:
                raise RemnawaveNotFound(
                    f"get_user_subscription_request_history [404]: no Remnawave user with id={user_id}"
                )
            raise RemnawaveError(f"get_user_subscription_request_history [{resp.status_code}]: {resp.text}")
    except RemnawaveError:
        raise
    except Exception as exc:
        raise _unavailable(exc) from exc


# ─── Subscription Page configs ──────────────────────────────────────────────

async def get_subscription_page_configs() -> list[dict[str, Any]]:
    try:
        async with _client() as c:
            resp = await c.get("/subscription-page-configs")
            if resp.status_code == 200:
                payload = resp.json().get("response", {})
                configs = payload.get("configs", [])
                if not isinstance(configs, list):
                    raise RemnawaveError("get_subscription_page_configs: invalid configs response")
                return configs
            if resp.status_code == 404:
                raise RemnawaveNotFound("get_subscription_page_configs [404]")
            _raise_for_response("get_subscription_page_configs", resp)
    except RemnawaveError:
        raise
    except Exception as exc:
        raise _unavailable(exc) from exc


async def get_subscription_page_config(page_id: str) -> dict[str, Any]:
    try:
        async with _client() as c:
            resp = await c.get(f"/subscription-page-configs/{page_id}")
            if resp.status_code == 200:
                payload = resp.json().get("response")
                if not isinstance(payload, dict) or not isinstance(payload.get("config"), dict):
                    raise RemnawaveError(
                        "get_subscription_page_config: response has no object config"
                    )
                return payload
            if resp.status_code == 404:
                raise RemnawaveNotFound(
                    f"get_subscription_page_config [404]: no config with uuid={page_id}"
                )
            _raise_for_response("get_subscription_page_config", resp)
    except RemnawaveError:
        raise
    except Exception as exc:
        raise _unavailable(exc) from exc


# ─── HWID devices ───────────────────────────────────────────────────────────

async def get_user_hwid_devices(user_id: int, *, fresh: bool = False) -> list[dict[str, Any]]:
    global _last_ping_failure_kind, _remnawave_circuit_open
    cached = None if fresh else _cached_devices(user_id, allow_stale=False)
    if cached is not None:
        return cached
    if _remnawave_circuit_open:
        cached = None if fresh else _cached_devices(user_id, allow_stale=True)
        if cached is not None:
            return cached
        raise RemnawaveUnavailable(
            "Remnawave circuit is open",
            kind=_last_ping_failure_kind or "transport",
        )
    try:
        async with _client() as c:
            resp = await c.get(f"/hwid/devices/{user_id}")
            if resp.status_code == 200:
                devices = resp.json()["response"]["devices"]
                _cache_devices(user_id, devices)
                return _copy_devices(devices)
            if resp.status_code == 404:
                raise RemnawaveNotFound(f"get_user_hwid_devices [404]: no Remnawave user with id={user_id}")
            _raise_for_response("get_user_hwid_devices", resp)
    except RemnawaveUnavailable as exc:
        _remnawave_circuit_open = True
        _last_ping_failure_kind = exc.kind
        cached = None if fresh else _cached_devices(user_id, allow_stale=True)
        if cached is not None:
            logger.warning(
                "Remnawave devices request degraded to cache: user_id=%s kind=%s",
                user_id, exc.kind,
            )
            return cached
        raise
    except RemnawaveError:
        raise
    except Exception as exc:
        unavailable = _unavailable(exc)
        _remnawave_circuit_open = True
        _last_ping_failure_kind = unavailable.kind
        cached = None if fresh else _cached_devices(user_id, allow_stale=True)
        if cached is not None:
            logger.warning(
                "Remnawave devices request degraded to cache: user_id=%s kind=%s",
                user_id, unavailable.kind,
            )
            return cached
        raise unavailable from exc


async def delete_user_hwid_device(user_id: int, hwid: str) -> None:
    try:
        async with _client() as c:
            resp = await c.post("/hwid/devices/delete", json={"userId": user_id, "hwid": hwid})
            if resp.status_code in (200, 201, 204):
                invalidate_user_hwid_devices_cache(user_id)
                return
            if resp.status_code == 404:
                try:
                    error_code = resp.json().get("errorCode")
                except Exception:
                    error_code = None
                if error_code == "A204":
                    invalidate_user_hwid_devices_cache(user_id)
                    raise RemnawaveDeviceNotFound(
                        f"delete_user_hwid_device [404/A204]: {resp.text}"
                    )
            raise RemnawaveError(f"delete_user_hwid_device [{resp.status_code}]: {resp.text}")
    except RemnawaveError:
        raise
    except Exception as exc:
        raise _unavailable(exc) from exc


async def delete_all_user_hwid_devices(user_id: int) -> int:
    try:
        async with _client() as c:
            resp = await c.post("/hwid/devices/delete-all", json={"userId": user_id})
            if resp.status_code in (200, 201):
                invalidate_user_hwid_devices_cache(user_id)
                return resp.json()["response"]["total"]
            if resp.status_code == 204:
                invalidate_user_hwid_devices_cache(user_id)
                return 0
            raise RemnawaveError(f"delete_all_user_hwid_devices [{resp.status_code}]: {resp.text}")
    except RemnawaveError:
        raise
    except Exception as exc:
        raise _unavailable(exc) from exc


async def get_all_hwid_devices_page(start: int = 0, size: int = 500) -> tuple[list[dict[str, Any]], int]:
    try:
        async with _client() as c:
            resp = await c.get("/hwid/devices", params={"start": start, "size": size})
            if resp.status_code == 200:
                data = resp.json()["response"]
                return data["devices"], data["total"]
            raise RemnawaveError(f"get_all_hwid_devices_page [{resp.status_code}]: {resp.text}")
    except RemnawaveError:
        raise
    except Exception as exc:
        raise _unavailable(exc) from exc


# ─── Nodes ───────────────────────────────────────────────────────────────────

async def get_all_nodes() -> list[dict[str, Any]]:
    try:
        async with _client() as c:
            resp = await c.get("/nodes/")
            if resp.status_code == 200:
                return resp.json()["response"]
            _raise_for_response("get_all_nodes", resp)
    except RemnawaveError:
        raise
    except Exception as exc:
        raise _unavailable(exc) from exc


async def enable_node(uuid: str) -> dict[str, Any]:
    try:
        async with _client() as c:
            resp = await c.post(f"/nodes/{uuid}/actions/enable")
            if resp.status_code == 200:
                return resp.json()["response"]
            raise RemnawaveError(f"enable_node [{resp.status_code}]: {resp.text}")
    except RemnawaveError:
        raise
    except Exception as exc:
        raise _unavailable(exc) from exc


async def disable_node(uuid: str) -> dict[str, Any]:
    try:
        async with _client() as c:
            resp = await c.post(f"/nodes/{uuid}/actions/disable")
            if resp.status_code == 200:
                return resp.json()["response"]
            raise RemnawaveError(f"disable_node [{resp.status_code}]: {resp.text}")
    except RemnawaveError:
        raise
    except Exception as exc:
        raise _unavailable(exc) from exc


async def restart_node(uuid: str) -> bool:
    try:
        async with _client() as c:
            resp = await c.post(
                f"/nodes/{uuid}/actions/restart",
                json={"forceRestart": True},
            )
            if resp.status_code == 202:
                return True
            if resp.status_code == 200:
                return bool((resp.json().get("response") or {}).get("eventSent", True))
            raise RemnawaveError(f"restart_node [{resp.status_code}]: {resp.text}")
    except RemnawaveError:
        raise
    except Exception as exc:
        raise _unavailable(exc) from exc


# ─── Connections ─────────────────────────────────────────────────────────────

_JOB_CREATION_FAILED = "A217"


async def trigger_fetch_node_connections(node_uuid: str) -> str:
    try:
        async with _client() as c:
            resp = await c.post(f"/connections/by-node/{node_uuid}")
            if resp.status_code in (200, 201):
                return resp.json()["response"]["jobId"]
            if _response_error_code(resp) == _JOB_CREATION_FAILED:
                raise RemnawaveError(_response_error("trigger_fetch_node_connections", resp))
            _raise_for_response("trigger_fetch_node_connections", resp)
    except RemnawaveError:
        raise
    except Exception as exc:
        raise _unavailable(exc) from exc


async def get_node_connections_result(
    job_id: str, client: httpx.AsyncClient | None = None
) -> dict[str, Any]:
    owns_client = client is None
    c = client or _client()
    try:
        resp = await c.get(f"/connections/by-node/{job_id}")
        if resp.status_code == 200:
            return resp.json()["response"]
        if resp.status_code == 404:
            raise RemnawaveJobNotFound(_response_error("get_node_connections_result", resp))
        _raise_for_response("get_node_connections_result", resp)
    except RemnawaveError:
        raise
    except Exception as exc:
        raise _unavailable(exc) from exc
    finally:
        if owns_client:
            await c.aclose()


# ─── Squads ──────────────────────────────────────────────────────────────────


def normalize_squad_uuids(raw_squads: Any) -> set[str]:
    if not raw_squads:
        return set()
    uuids: set[str] = set()
    for entry in raw_squads:
        if isinstance(entry, str):
            uuids.add(entry)
        elif isinstance(entry, dict):
            uuid = entry.get("uuid")
            if uuid:
                uuids.add(uuid)
    return uuids


async def get_internal_squads() -> list[dict[str, Any]]:
    try:
        async with _client() as c:
            resp = await c.get("/internal-squads")
            if resp.status_code == 200:
                return resp.json()["response"]["internalSquads"]
            raise RemnawaveError(f"get_internal_squads [{resp.status_code}]: {resp.text}")
    except RemnawaveError:
        raise
    except Exception as exc:
        raise _unavailable(exc) from exc


# ─── Stats ───────────────────────────────────────────────────────────────────

async def get_all_users_batch(start: int = 0, size: int = 500) -> list[dict[str, Any]]:
    try:
        async with _client() as c:
            resp = await c.get("/users", params={"start": start, "size": size})
            if resp.status_code == 200:
                return resp.json()["response"]["users"]
            raise RemnawaveError(f"get_all_users [{resp.status_code}]: {resp.text}")
    except RemnawaveError:
        raise
    except Exception as exc:
        raise _unavailable(exc) from exc


async def iter_all_users(size: int = 500) -> AsyncIterator[list[dict[str, Any]]]:
    start = 0
    while True:
        batch = await get_all_users_batch(start, size)
        if not batch:
            return
        yield batch
        if len(batch) < size:
            return
        start += len(batch)


async def find_user_by_short_uuid(short_uuid: str) -> dict[str, Any] | None:
    start = 0
    size = 500
    while True:
        batch = await get_all_users_batch(start, size)
        if not batch:
            return None
        for user in batch:
            if user.get("shortUuid") == short_uuid:
                return user
        if len(batch) < size:
            return None
        start += size


async def find_user_by_username(username: str) -> dict[str, Any] | None:
    start = 0
    size = 500
    while True:
        batch = await get_all_users_batch(start, size)
        if not batch:
            return None
        for user in batch:
            if user.get("username") == username:
                return user
        if len(batch) < size:
            return None
        start += size


async def get_system_stats() -> dict[str, Any]:
    try:
        async with _client() as c:
            resp = await c.get("/system/stats")
            if resp.status_code == 200:
                return resp.json()["response"]
            raise RemnawaveError(f"get_system_stats [{resp.status_code}]: {resp.text}")
    except RemnawaveError:
        raise
    except Exception as exc:
        raise _unavailable(exc) from exc


async def get_bandwidth_overview() -> dict[str, Any]:
    try:
        async with _client() as c:
            resp = await c.get("/system/stats/bandwidth")
            if resp.status_code == 200:
                return resp.json()["response"]
            raise RemnawaveError(f"get_bandwidth_overview [{resp.status_code}]: {resp.text}")
    except RemnawaveError:
        raise
    except Exception as exc:
        raise _unavailable(exc) from exc


async def get_system_recap() -> dict[str, Any]:
    try:
        async with _client() as c:
            resp = await c.get("/system/stats/recap")
            if resp.status_code == 200:
                return resp.json()["response"]
            raise RemnawaveError(f"get_system_recap [{resp.status_code}]: {resp.text}")
    except RemnawaveError:
        raise
    except Exception as exc:
        raise _unavailable(exc) from exc


# ─── Health ───────────────────────────────────────────────────────────────────

async def ping() -> tuple[bool, str | None]:
    global _last_ping_failure_kind, _remnawave_circuit_open
    try:
        async with _client() as c:
            resp = await c.get("/auth/status")
            if resp.status_code == 200:
                _last_ping_failure_kind = None
                _remnawave_circuit_open = False
                version = resp.json().get("response", {}).get("appVersion")
                return True, version
            _last_ping_failure_kind = "http"
            _remnawave_circuit_open = True
            logger.warning(
                "Remnawave health probe failed: host=%s kind=http status=%d",
                _target_host(), resp.status_code,
            )
    except Exception as exc:
        _last_ping_failure_kind = _exception_kind(exc)
        _remnawave_circuit_open = True
        logger.warning(
            "Remnawave health probe failed: host=%s kind=%s error=%s",
            _target_host(), _last_ping_failure_kind, exc,
        )
    return False, None
