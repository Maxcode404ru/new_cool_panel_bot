import asyncio
import json
import logging
import re
import time
from decimal import Decimal
from typing import Any
from urllib.parse import urlencode, urlsplit

import aiohttp

from config import settings
from services import backend_health

logger = logging.getLogger(__name__)

_BASE = settings.backend_url.rstrip("/")
ERROR_REPORT_PATH = "/api/system/errors"
ERROR_REPORT_MAX_BODY_BYTES = 2 * 1024 * 1024
PAYMENT_CHECK_PROVIDERS = frozenset({
    "heleket", "platega", "moxin", "2328pay", "cispay", "anore", "rollypay",
})
_SAFE_LOG_DETAILS = frozenset({
    "maintenance_active",
    "rate_limit_exceeded",
    "redirect_not_allowed",
    "invalid_branding_response",
    "unexpected_response",
    "report_not_accepted",
    "payment_provider_error",
})
# No "Content-Type" here on purpose — a session-wide default would stick to
# every request (aiohttp only auto-sets Content-Type when it's absent), which
# broke multipart ticket-message uploads: the JSON default silently won the
# multipart boundary contest and the backend couldn't parse the form. `_post`/
# `_patch` pass json=... below, which sets application/json correctly on its own.
_HEADERS = {"X-Internal-Key": settings.internal_api_key.get_secret_value()}
_BRANDING_CACHE_TTL_SECONDS = 60
_TELEGRAM_LINK_HOSTS = frozenset({"t.me", "telegram.me"})
_TELEGRAM_LINK_MAX_LENGTH = 256
_TIMEOUT_HEALTH = aiohttp.ClientTimeout(total=5)
_TIMEOUT_DEFAULT = aiohttp.ClientTimeout(total=15)
_TIMEOUT_PAYMENT = aiohttp.ClientTimeout(total=30)
_TIMEOUT_REPORT = aiohttp.ClientTimeout(total=10)
_SESSION_RESET_AFTER_CONNECTOR_FAILURES = 3
_branding_name_cache: str | None = None
_branding_public_origin_cache: str | None = None
_branding_support_url_cache: str | None = None
_branding_news_url_cache: str | None = None
_branding_name_cached_at = 0.0


_ERROR_NUMBER_RE = re.compile(r"^E\d{4}$")


def _safe_error_number(value: object) -> str | None:
    if isinstance(value, str) and _ERROR_NUMBER_RE.fullmatch(value):
        return value
    return None


def _response_error_number(response) -> str | None:
    return _safe_error_number(response.headers.get("X-Error-Number"))


class ApiCooldownError(Exception):
    """Backend returned 429 — the user is creating payments too fast."""
    def __init__(self, seconds: int = 60, error_number: str | None = None):
        self.seconds = seconds
        self.error_number = _safe_error_number(error_number)
        suffix = f" [{self.error_number}]" if self.error_number else ""
        super().__init__(f"cooldown:{seconds}s{suffix}")


class ApiHttpError(Exception):
    """Backend returned a non-success response; raw details stay out of logs."""

    def __init__(
        self,
        status: int,
        path: str,
        detail: str | None = None,
        error_number: str | None = None,
    ):
        self.status = status
        self.path = path
        self.detail = detail
        self.error_number = _safe_error_number(error_number)
        safe_detail = detail if detail in _SAFE_LOG_DETAILS else None
        suffix = f" [{safe_detail}]" if safe_detail else ""
        if self.error_number:
            suffix += f" [{self.error_number}]"
        super().__init__(f"HTTP {status}{suffix}")


class ApiRateLimitError(ApiHttpError):
    """Backend returned the shared rate-limit response."""

    def __init__(
        self,
        path: str,
        retry_after: int = 60,
        detail: str = "rate_limit_exceeded",
        error_number: str | None = None,
    ):
        self.retry_after = max(1, int(retry_after))
        super().__init__(429, path, detail, error_number)


class ApiInsufficientBalanceError(Exception):
    """Backend returned 402 — balance dropped below the price between the
    screen render and the click (race), or was never enough to begin with.
    `required_topup`/`price` are populated only by endpoints that return a
    structured detail (e.g. device-addon purchase); plain-string-detail
    endpoints (subscription purchase) leave both None."""
    def __init__(
        self,
        required_topup: Decimal | None = None,
        price: Decimal | None = None,
        error_number: str | None = None,
    ):
        self.required_topup = required_topup
        self.price = price
        self.error_number = _safe_error_number(error_number)
        suffix = f" [{self.error_number}]" if self.error_number else ""
        super().__init__(f"insufficient_balance{suffix}")


class ApiDeviceAddonError(Exception):
    """Backend rejected a device-addon purchase for a reason other than
    balance — carries the backend's `detail` code (e.g.
    "no_active_subscription", "device_limit_max_exceeded")."""
    def __init__(self, code: str, error_number: str | None = None):
        self.code = code
        self.error_number = _safe_error_number(error_number)
        suffix = f" [{self.error_number}]" if self.error_number else ""
        super().__init__(f"device_addon_rejected{suffix}")


_SAFE_PATH_SEGMENT = re.compile(r"/\d+(?=/|$)")


def _safe_path(path: str) -> str:
    return _SAFE_PATH_SEGMENT.sub("/{id}", path.split("?", 1)[0])


def _backend_endpoint() -> str:
    parsed = urlsplit(_BASE)
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    return f"{parsed.hostname}:{port}"


def is_payment_provider_error(exc: BaseException | None) -> bool:
    """A permanent provider failure, not a backend outage."""
    return isinstance(exc, ApiHttpError) and exc.status == 502 and (
        exc.detail == "payment_provider_error" or exc.error_number == "E2023"
    )


def is_backend_unavailable(exc: BaseException | None) -> bool:
    if isinstance(exc, ApiHttpError):
        if is_payment_provider_error(exc):
            return False
        return exc.status in {502, 503, 504} and exc.detail != "maintenance_active"
    return isinstance(exc, (aiohttp.ClientError, asyncio.TimeoutError, TimeoutError, ConnectionError))


def was_backend_failure_logged(exc: BaseException | None) -> bool:
    return bool(getattr(exc, "_ttxvpn_backend_logged", False))


def _failure_label(exc: BaseException) -> str:
    return str(exc) if isinstance(exc, ApiHttpError) else type(exc).__name__


async def _note_backend_failure(path: str, exc: BaseException) -> None:
    if was_backend_failure_logged(exc):
        return
    safe_path = _safe_path(path)
    level = backend_health.monitor.note_failure(safe_path, exc)
    logger.log(
        level,
        "Backend request failed: endpoint=%s path=%s error=%s",
        _backend_endpoint(),
        safe_path,
        _failure_label(exc),
    )
    try:
        setattr(exc, "_ttxvpn_backend_logged", True)
    except Exception:
        pass


def _note_backend_success() -> None:
    global _consecutive_connector_failures
    _consecutive_connector_failures = 0
    backend_health.monitor.note_success("api")


# A fresh aiohttp.ClientSession per call meant a new TCP+TLS handshake for
# essentially every Telegram update the bot receives (nearly every handler
# calls the backend at least once). One shared, lazily-created session is
# reused for the process lifetime instead, with keep-alive connection reuse;
# closed via close_session() from main.py's dispatcher shutdown hook.
_session: aiohttp.ClientSession | None = None
_consecutive_connector_failures = 0


def _get_session() -> aiohttp.ClientSession:
    global _session
    if _session is None or _session.closed:
        _session = aiohttp.ClientSession(headers=_HEADERS)
    return _session


async def close_session() -> None:
    global _session, _consecutive_connector_failures
    if _session is not None and not _session.closed:
        await _session.close()
    _session = None
    _consecutive_connector_failures = 0


def _is_connector_failure(exc: BaseException) -> bool:
    return isinstance(
        exc,
        (
            aiohttp.ClientConnectorError,
            aiohttp.ClientOSError,
            aiohttp.ServerDisconnectedError,
            asyncio.TimeoutError,
        ),
    )


async def _note_transport_failure(exc: BaseException) -> None:
    global _consecutive_connector_failures
    if not _is_connector_failure(exc):
        _consecutive_connector_failures = 0
        return
    _consecutive_connector_failures += 1
    if _consecutive_connector_failures >= _SESSION_RESET_AFTER_CONNECTOR_FAILURES:
        await close_session()


def _positive_seconds(value: object, default: int = 60) -> int:
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return default


def _retry_after_seconds(response) -> int:
    return _positive_seconds(response.headers.get("Retry-After"), default=60)


async def _response_detail(response) -> str | None:
    try:
        body = await response.json()
    except Exception:
        try:
            text = await response.text()
        except Exception:
            return None
        return text[:500] or None
    if not isinstance(body, dict) or body.get("detail") is None:
        return None
    return str(body["detail"])[:500] or None


def _reject_redirect(response, path: str) -> None:
    if 300 <= response.status < 400:
        raise ApiHttpError(
            response.status,
            path,
            "redirect_not_allowed",
            _response_error_number(response),
        )


async def _rate_limit_error(response, path: str) -> ApiRateLimitError:
    detail = await _response_detail(response)
    if detail != "rate_limit_exceeded":
        detail = "rate_limit_exceeded"
    return ApiRateLimitError(
        path,
        _retry_after_seconds(response),
        detail,
        _response_error_number(response),
    )


async def _device_addon_error(response, path: str) -> ApiDeviceAddonError | ApiHttpError:
    try:
        body = await response.json()
    except Exception:
        body = None
    detail = body.get("detail") if isinstance(body, dict) else None
    if response.status >= 500:
        return ApiHttpError(
            response.status,
            path,
            detail if isinstance(detail, str) else None,
            _response_error_number(response),
        )
    return ApiDeviceAddonError(
        detail if isinstance(detail, str) else "unknown",
        _response_error_number(response),
    )


async def _get(
    path: str,
    *,
    timeout: aiohttp.ClientTimeout = _TIMEOUT_DEFAULT,
) -> dict[str, Any] | list | None:
    session = _get_session()
    try:
        async with session.get(
            f"{_BASE}{path}", allow_redirects=False, timeout=timeout,
        ) as resp:
            if resp.status < 500:
                _note_backend_success()
            _reject_redirect(resp, path)
            if resp.status == 429:
                raise await _rate_limit_error(resp, path)
            if resp.status == 404:
                return None
            if resp.status >= 400:
                exc = ApiHttpError(
                    resp.status,
                    path,
                    await _response_detail(resp),
                    _response_error_number(resp),
                )
                if is_backend_unavailable(exc):
                    await _note_backend_failure(path, exc)
                raise exc
            return await resp.json()
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        await _note_transport_failure(exc)
        await _note_backend_failure(path, exc)
        raise


async def _post(
    path: str,
    data: dict,
    *,
    params: dict[str, int] | None = None,
    timeout: aiohttp.ClientTimeout = _TIMEOUT_DEFAULT,
) -> dict[str, Any] | None:
    session = _get_session()
    try:
        async with session.post(
            f"{_BASE}{path}", json=data, params=params, allow_redirects=False,
            timeout=timeout,
        ) as resp:
            if resp.status < 500:
                _note_backend_success()
            _reject_redirect(resp, path)
            if resp.status == 429:
                detail = await _response_detail(resp)
                if detail and detail.startswith("cooldown:"):
                    seconds = _positive_seconds(detail.split(":", 1)[1])
                    raise ApiCooldownError(seconds, _response_error_number(resp))
                raise await _rate_limit_error(resp, path)
            if resp.status == 402:
                raise ApiInsufficientBalanceError(
                    error_number=_response_error_number(resp),
                )
            if resp.status >= 400:
                exc = ApiHttpError(
                    resp.status,
                    path,
                    await _response_detail(resp),
                    _response_error_number(resp),
                )
                if is_backend_unavailable(exc):
                    await _note_backend_failure(path, exc)
                raise exc
            return await resp.json()
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        await _note_transport_failure(exc)
        await _note_backend_failure(path, exc)
        raise


async def _patch(
    path: str,
    data: dict,
    *,
    timeout: aiohttp.ClientTimeout = _TIMEOUT_DEFAULT,
) -> dict[str, Any] | None:
    session = _get_session()
    try:
        async with session.patch(
            f"{_BASE}{path}", json=data, allow_redirects=False, timeout=timeout,
        ) as resp:
            if resp.status < 500:
                _note_backend_success()
            _reject_redirect(resp, path)
            if resp.status == 429:
                raise await _rate_limit_error(resp, path)
            if resp.status >= 400:
                exc = ApiHttpError(
                    resp.status,
                    path,
                    await _response_detail(resp),
                    _response_error_number(resp),
                )
                if is_backend_unavailable(exc):
                    await _note_backend_failure(path, exc)
                raise exc
            return await resp.json()
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        await _note_transport_failure(exc)
        await _note_backend_failure(path, exc)
        raise


async def report_error_batch(payload: dict[str, Any]) -> dict[str, Any]:
    if len(json.dumps(payload).encode("utf-8")) > ERROR_REPORT_MAX_BODY_BYTES:
        raise ValueError("error report body exceeds the maximum size")

    session = _get_session()
    try:
        async with session.post(
            f"{_BASE}{ERROR_REPORT_PATH}",
            headers=_HEADERS,
            json=payload,
            allow_redirects=False,
            timeout=_TIMEOUT_REPORT,
        ) as resp:
            if resp.status < 500:
                _note_backend_success()
            _reject_redirect(resp, ERROR_REPORT_PATH)
            if resp.status >= 400:
                raise ApiHttpError(
                    resp.status,
                    ERROR_REPORT_PATH,
                    await _response_detail(resp),
                    _response_error_number(resp),
                )
            if resp.status != 202:
                raise ApiHttpError(
                    resp.status,
                    ERROR_REPORT_PATH,
                    "unexpected_response",
                    _response_error_number(resp),
                )
            body = await resp.json()
            if not isinstance(body, dict) or body.get("accepted") is not True:
                raise ApiHttpError(
                    resp.status,
                    ERROR_REPORT_PATH,
                    "report_not_accepted",
                    _response_error_number(resp),
                )
            return body
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        await _note_transport_failure(exc)
        raise


# ─── Users ───────────────────────────────────────────────────────────────────

async def get_bot_settings() -> dict:
    """Internal runtime settings owned by the backend admin panel."""
    path = "/api/internal/bot/settings"
    result = await _get(path, timeout=_TIMEOUT_HEALTH)
    if not isinstance(result, dict):
        raise ApiHttpError(502, path, "unexpected_response")
    return result


async def get_bot_terms_status(telegram_id: int) -> dict:
    """Read onboarding state without creating a user."""
    path = f"/api/internal/bot/terms/{telegram_id}"
    result = await _get(path)
    if (
        not isinstance(result, dict)
        or not isinstance(result.get("user_exists"), bool)
        or not isinstance(result.get("terms_accepted"), bool)
    ):
        raise ApiHttpError(502, path, "unexpected_response")
    return result


async def accept_bot_terms(
    telegram_id: int,
    username: str | None,
    first_name: str | None,
    last_name: str | None,
    language_code: str | None = None,
    referral_code: str | None = None,
    campaign_label: str | None = None,
) -> dict:
    """Atomically create the user, if absent, with terms already accepted."""
    payload = {
        "telegram_id": telegram_id,
        "username": username,
        "first_name": first_name,
        "last_name": last_name,
        "language_code": language_code,
        "referral_code_used": referral_code,
    }
    if campaign_label is not None:
        payload["campaign_label"] = campaign_label
    return await _post("/api/internal/bot/terms/accept", payload)


async def get_user(telegram_id: int) -> dict | None:
    return await _get(f"/api/users/{telegram_id}")


async def get_device_overview(telegram_id: int) -> dict:
    """Returns the effective device limit and the user's connected devices."""
    return await _get(f"/api/users/{telegram_id}/devices") or {}


async def set_language(telegram_id: int, language_code: str) -> dict:
    return await _patch(f"/api/users/{telegram_id}/language", {"language_code": language_code})


async def update_notifications(telegram_id: int, notifications_muted: bool) -> dict:
    return await _patch(f"/api/users/{telegram_id}/settings", {
        "notifications_muted": notifications_muted,
    })


# ─── Auth ────────────────────────────────────────────────────────────────────

async def confirm_telegram_login_code(telegram_id: int, code: str) -> dict:
    """Bot-based fallback login: confirms the code the cabinet showed a user
    whose browser can't reach oauth.telegram.org. Always HTTP 200 — the
    response's status/reason fields carry success/failure, not the status
    code (see ttxvpn-backend's `POST /internal/auth/telegram/login-code/confirm`)."""
    return await _post("/api/internal/auth/telegram/login-code/confirm", {
        "telegram_id": telegram_id,
        "code": code,
    })


# ─── Plans ───────────────────────────────────────────────────────────────────

async def get_plans(lang: str | None = None, telegram_id: int | None = None) -> list:
    path = "/api/plans"
    params: dict[str, str | int] = {}
    if lang in {"ru", "en"}:
        params["lang"] = lang
    if isinstance(telegram_id, int) and not isinstance(telegram_id, bool) and telegram_id > 0:
        params["telegram_id"] = telegram_id
    if params:
        path += "?" + urlencode(params)
    result = await _get(path)
    return result or []


async def get_documents(lang: str) -> list[dict]:
    """Returns the backend document catalog with canonical public URLs."""
    language = lang if lang in {"ru", "en"} else "ru"
    result = await _get(f"/api/information/documents?lang={language}")
    return result or []


async def get_information_visibility() -> dict[str, bool]:
    """Returns backend-managed visibility flags for public information menus."""
    result = await _get("/api/information/visibility", timeout=_TIMEOUT_HEALTH)
    if not isinstance(result, dict):
        return {"news": True, "faq": True, "documents": True}
    return {key: bool(result.get(key, True)) for key in ("news", "faq", "documents")}


def _validated_public_origin(value: object) -> str | None:
    if not isinstance(value, str) or any(char.isspace() or ord(char) < 33 for char in value):
        return None
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme.lower() != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
        or port == 0
        or parsed.netloc.endswith(":")
        or "\\" in value
    ):
        return None
    return f"{parsed.scheme.lower()}://{parsed.netloc}"


def _validated_telegram_link(value: object) -> str | None:
    """Backend-branding support/news link: public HTTPS t.me/telegram.me URL."""
    if not isinstance(value, str):
        return None
    link = value.strip()
    if not link or len(link) > _TELEGRAM_LINK_MAX_LENGTH:
        return None
    if any(char.isspace() or ord(char) < 33 for char in link) or "\\" in link:
        return None
    try:
        parsed = urlsplit(link)
        port = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme.lower() != "https"
        or (parsed.hostname or "").casefold() not in _TELEGRAM_LINK_HOSTS
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
        or port is not None
        or parsed.path in {"", "/"}
    ):
        return None
    return link


def get_cached_public_origin() -> str | None:
    """Return the last backend-provided public frontend origin, if available."""
    return _branding_public_origin_cache


def get_cached_support_url() -> str | None:
    """Return the backend-configured Telegram support link, if available."""
    return _branding_support_url_cache


def get_cached_news_url() -> str | None:
    """Return the backend-configured Telegram news channel, if available."""
    return _branding_news_url_cache


class PublicOriginUnavailableError(Exception):
    """No validated backend public origin is available yet."""


def require_public_origin() -> str:
    if not _branding_public_origin_cache:
        raise PublicOriginUnavailableError("public_origin unavailable")
    return _branding_public_origin_cache


async def get_branding_qr(data: str) -> bytes:
    """Fetch the backend-rendered branded QR PNG for an already encoded value."""
    if not isinstance(data, str) or not data or len(data) > 2048:
        raise ValueError("QR data must contain 1 to 2048 characters")
    path = "/api/branding/qr?" + urlencode({"data": data})
    session = _get_session()
    try:
        async with session.get(
            f"{_BASE}{path}", allow_redirects=False, timeout=_TIMEOUT_DEFAULT,
        ) as resp:
            if resp.status < 500:
                _note_backend_success()
            _reject_redirect(resp, "/api/branding/qr")
            if resp.status == 429:
                raise await _rate_limit_error(resp, "/api/branding/qr")
            if resp.status >= 400:
                exc = ApiHttpError(
                    resp.status,
                    "/api/branding/qr",
                    await _response_detail(resp),
                    _response_error_number(resp),
                )
                if is_backend_unavailable(exc):
                    await _note_backend_failure("/api/branding/qr", exc)
                raise exc
            content_type = resp.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
            if content_type != "image/png":
                raise ApiHttpError(502, "/api/branding/qr", "unexpected_response")
            image = await resp.read()
            if not image:
                raise ApiHttpError(502, "/api/branding/qr", "unexpected_response")
            return image
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        await _note_transport_failure(exc)
        await _note_backend_failure("/api/branding/qr", exc)
        raise


async def get_branding_name() -> str:
    """Return the backend-owned public project name, refreshing it at most once per minute."""
    global _branding_name_cache, _branding_public_origin_cache, _branding_name_cached_at
    global _branding_support_url_cache, _branding_news_url_cache

    if (
        _branding_name_cache is not None
        and time.monotonic() - _branding_name_cached_at < _BRANDING_CACHE_TTL_SECONDS
    ):
        return _branding_name_cache

    try:
        result = await _get("/api/branding", timeout=_TIMEOUT_HEALTH)
        name = result.get("name") if isinstance(result, dict) else None
        if not isinstance(name, str) or not name.strip():
            raise ApiHttpError(502, "/api/branding", "invalid_branding_response")
        name = name.strip()
        public_origin = _validated_public_origin(result.get("public_origin"))
        support_url = _validated_telegram_link(result.get("support_url"))
        news_url = _validated_telegram_link(result.get("news_channel_url"))
    except Exception:
        if _branding_name_cache is not None:
            return _branding_name_cache
        raise

    _branding_name_cache = name
    if public_origin is not None:
        _branding_public_origin_cache = public_origin
    _branding_support_url_cache = support_url
    _branding_news_url_cache = news_url
    _branding_name_cached_at = time.monotonic()
    return name


# ─── Payment methods ─────────────────────────────────────────────────────────

async def get_payment_methods() -> list[dict]:
    """Admin-managed payment method catalog (GET /internal/payment-methods,
    scope bot/both, already priority-ordered and enabled-only) — replaces
    the old .env-driven method/min-amount config. Fetched fresh on every
    relevant screen so an admin change takes effect without a bot restart."""
    result = await _get("/api/internal/payment-methods")
    return result or []


# ─── System ──────────────────────────────────────────────────────────────────

async def get_maintenance(lang: str = "ru") -> dict:
    """Returns the localized public maintenance status from the backend."""
    language = lang if lang in {"ru", "en"} else "ru"
    result = await _get(f"/api/maintenance?lang={language}", timeout=_TIMEOUT_HEALTH)
    return result if isinstance(result, dict) else {"active": False}


async def get_system_status() -> dict:
    return await _get("/api/system/status") or {"remnawave_online": False}


async def send_heartbeat() -> None:
    await _post("/api/system/heartbeat", {}, timeout=_TIMEOUT_HEALTH)


async def report_service_version(version: str) -> dict:
    """Report the bot release and return the backend's display-only status."""
    return await _post("/api/system/version", {
        "service": "bot",
        "version": version,
    }) or {}


async def mark_bot_unblocked(telegram_id: int) -> None:
    await _post(f"/api/users/{telegram_id}/bot-unblocked", {})


# ─── Subscription abuse ──────────────────────────────────────────────────────

ABUSE_ACTIONS = frozenset({"ban", "ban_period", "reissue", "dismiss"})


async def act_on_abuse_alert(
    alert_id: int,
    actor_telegram_id: int,
    action: str,
    duration_days: int | None = None,
) -> dict:
    """Apply an owner action to a subscription-abuse alert through the bot API."""
    if action not in ABUSE_ACTIONS:
        raise ValueError("unsupported abuse action")
    body: dict[str, Any] = {
        "actor_telegram_id": actor_telegram_id,
        "action": action,
    }
    if action == "ban_period":
        if not isinstance(duration_days, int) or isinstance(duration_days, bool):
            raise ValueError("ban period requires duration_days")
        if not 1 <= duration_days <= 3650:
            raise ValueError("invalid ban duration")
        body["duration_days"] = duration_days
    return await _post(f"/api/users/abuse/{alert_id}/action", body)


# ─── Promo ───────────────────────────────────────────────────────────────────

async def apply_promo(telegram_id: int, code: str, confirm: bool = False) -> dict:
    return await _post(
        "/api/promo/apply",
        {"telegram_id": telegram_id, "code": code, "confirm": confirm},
    )


# ─── Telegram community offer ────────────────────────────────────────────────

async def get_telegram_community_offer(telegram_id: int) -> dict:
    return await _get(f"/api/internal/promo/telegram-community?telegram_id={telegram_id}") or {}


async def check_telegram_community_membership(telegram_id: int) -> dict:
    return await _post("/api/internal/promo/telegram-community/check", {"telegram_id": telegram_id}) or {}


async def report_telegram_community_member_update(
    telegram_id: int, chat_id: str, is_member: bool, update_id: int
) -> dict:
    return await _post("/api/internal/promo/telegram-community/member-update", {
        "telegram_id": telegram_id,
        "chat_id": chat_id,
        "is_member": is_member,
        "update_id": update_id,
    }) or {}


# ─── Referral ────────────────────────────────────────────────────────────────

async def get_referral_info(telegram_id: int) -> dict:
    return await _get(f"/api/referral/{telegram_id}") or {}


# ─── Payments ────────────────────────────────────────────────────────────────

async def activate_balance_stars(
    telegram_id: int,
    telegram_charge_id: str,
    stars_amount: int,
) -> dict:
    return await _post("/api/payments/stars/topup", {
        "telegram_id": telegram_id,
        "telegram_charge_id": telegram_charge_id,
        "stars_amount": stars_amount,
    }, timeout=_TIMEOUT_PAYMENT)


async def activate_subscription_stars(
    telegram_id: int,
    plan_id: int,
    telegram_charge_id: str,
    stars_amount: int,
    period_id: int | None = None,
    quoted_plan_price_rub: str | None = None,
    promo_code: str | None = None,
    *,
    is_gift: bool = False,
    device_addon_quantity: int = 0,
    quoted_total_rub: str | None = None,
) -> dict:
    body = {
        "telegram_id": telegram_id,
        "plan_id": plan_id,
        "telegram_charge_id": telegram_charge_id,
        "stars_amount": stars_amount,
    }
    if period_id is not None:
        body["period_id"] = period_id
    if is_gift:
        body["is_gift"] = True
        body["device_addon_quantity"] = max(0, int(device_addon_quantity))
        if quoted_total_rub is not None:
            body["quoted_total_rub"] = quoted_total_rub
            body["promo_code"] = promo_code
    elif quoted_plan_price_rub is not None:
        body["quoted_plan_price_rub"] = quoted_plan_price_rub
        body["promo_code"] = promo_code
    return await _post("/api/payments/stars/activate", body, timeout=_TIMEOUT_PAYMENT)


def _amount_string(value: object) -> str:
    amount = Decimal(str(value))
    if not amount.is_finite() or amount <= 0:
        raise ValueError("amount must be positive")
    return str(amount.quantize(Decimal("0.01")))


async def reserve_stars(
    request_id: str,
    telegram_id: int,
    payment_type: str,
    *,
    plan_id: int | None = None,
    period_id: int | None = None,
    amount_rub: object | None = None,
    device_addon_quantity: int = 0,
) -> dict:
    """Create or idempotently reuse a backend Stars reservation.

    The same request id with the same payload returns the same reservation;
    a changed payload or owner is a 409 `stars_request_conflict`. Never
    retry a timeout with a different request id.
    """
    if payment_type not in {"subscription", "gift", "balance"}:
        raise ValueError("unsupported Stars payment type")
    path = "/api/payments/stars/reserve"
    body: dict[str, Any] = {
        "request_id": str(request_id),
        "telegram_id": telegram_id,
        "payment_type": payment_type,
    }
    if payment_type == "balance":
        if amount_rub is None:
            raise ValueError("balance Stars reservation requires an amount")
        body["amount_rub"] = _amount_string(amount_rub)
    else:
        if plan_id is None:
            raise ValueError("plan Stars reservation requires a plan")
        body["plan_id"] = int(plan_id)
        if period_id is not None:
            body["period_id"] = int(period_id)
        if device_addon_quantity:
            body["device_addon_quantity"] = max(0, int(device_addon_quantity))
    result = await _post(path, body, timeout=_TIMEOUT_PAYMENT)
    if (
        not isinstance(result, dict)
        or not isinstance(result.get("reservation_id"), str)
        or not result["reservation_id"]
        or isinstance(result.get("stars_amount"), bool)
        or not isinstance(result.get("stars_amount"), int)
        or result["stars_amount"] <= 0
    ):
        raise ApiHttpError(502, path, "unexpected_response")
    return result


async def stars_pre_checkout(
    reservation_id: str,
    telegram_id: int,
    stars_amount: int,
    pre_checkout_id: str,
) -> dict:
    """Bind this pre-checkout to the reservation before Telegram charges."""
    path = "/api/payments/stars/pre-checkout"
    result = await _post(path, {
        "reservation_id": str(reservation_id),
        "telegram_id": telegram_id,
        "stars_amount": int(stars_amount),
        "pre_checkout_id": str(pre_checkout_id),
    }, timeout=_TIMEOUT_PAYMENT)
    if not isinstance(result, dict):
        raise ApiHttpError(502, path, "unexpected_response")
    return result


async def settle_stars(
    reservation_id: str,
    telegram_id: int,
    stars_amount: int,
    telegram_charge_id: str,
) -> dict:
    """Deliver an already-charged Stars payment; idempotent per charge."""
    path = "/api/payments/stars/settle"
    result = await _post(path, {
        "reservation_id": str(reservation_id),
        "telegram_id": telegram_id,
        "stars_amount": int(stars_amount),
        "telegram_charge_id": str(telegram_charge_id),
    }, timeout=_TIMEOUT_PAYMENT)
    if (
        not isinstance(result, dict)
        or result.get("status") not in {"completed", "balance_refunded"}
    ):
        raise ApiHttpError(502, path, "unexpected_response")
    return result


def _gift_purchase_fields(is_gift: bool, device_addon_quantity: int) -> dict:
    if not is_gift:
        return {}
    return {
        "is_gift": True,
        "device_addon_quantity": max(0, int(device_addon_quantity)),
    }


async def create_heleket_invoice(
    telegram_id: int,
    plan_id: int,
    currency: str = "USDT",
    network: str | None = None,
    period_id: int | None = None,
    *,
    is_gift: bool = False,
    device_addon_quantity: int = 0,
) -> dict:
    body: dict = {"telegram_id": telegram_id, "plan_id": plan_id, "currency": currency}
    if network:
        body["network"] = network
    if period_id is not None:
        body["period_id"] = period_id
    body.update(_gift_purchase_fields(is_gift, device_addon_quantity))
    return await _post("/api/payments/heleket/create", body, timeout=_TIMEOUT_PAYMENT)


async def create_platega_invoice(
    telegram_id: int,
    plan_id: int,
    method_id: int = 2,
    period_id: int | None = None,
    *,
    is_gift: bool = False,
    device_addon_quantity: int = 0,
) -> dict:
    body: dict = {"telegram_id": telegram_id, "plan_id": plan_id, "method_id": method_id}
    if period_id is not None:
        body["period_id"] = period_id
    body.update(_gift_purchase_fields(is_gift, device_addon_quantity))
    return await _post("/api/payments/platega/create", body, timeout=_TIMEOUT_PAYMENT)


async def purchase_balance(
    telegram_id: int,
    plan_id: int,
    period_id: int | None = None,
    *,
    is_gift: bool = False,
    device_addon_quantity: int = 0,
) -> dict:
    body: dict = {"telegram_id": telegram_id, "plan_id": plan_id}
    if period_id is not None:
        body["period_id"] = period_id
    body.update(_gift_purchase_fields(is_gift, device_addon_quantity))
    return await _post("/api/payments/balance/purchase", body, timeout=_TIMEOUT_PAYMENT)


async def quote_subscription(
    telegram_id: int,
    plan_id: int,
    period_id: int | None = None,
    *,
    is_gift: bool = False,
    device_addon_quantity: int = 0,
) -> dict:
    """Price preview for a subscription purchase/renewal/switch — same
    pricing helper the actual purchase endpoints charge from, so `total`
    here always matches the real charge. No side effects."""
    body: dict = {"telegram_id": telegram_id, "plan_id": plan_id}
    if period_id is not None:
        body["period_id"] = period_id
    body.update(_gift_purchase_fields(is_gift, device_addon_quantity))
    return await _post("/api/payments/subscription/quote", body, timeout=_TIMEOUT_PAYMENT)


async def quote_device_addon(telegram_id: int, quantity: int = 1) -> dict:
    """Price preview for a device-addon purchase — no charge, no Remnawave
    call. `error_code` (not an HTTP error) carries the same reason codes as
    purchase_device_addon's rejection cases."""
    return await _post("/api/payments/device-addon/quote", {
        "telegram_id": telegram_id, "quantity": quantity,
    }, timeout=_TIMEOUT_PAYMENT)


async def decrease_device_addon(telegram_id: int, target_count: int) -> dict:
    """Schedules a device-addon decrease — never immediate, never refunds;
    takes effect at the user's next renewal/autopay charge. Bespoke request
    (not `_post`) — a rejected target (negative, or above the user's current
    addon count) comes back as a plain-string 400 detail ("not_a_decrease"),
    same shape as purchase_device_addon's other rejection codes."""
    session = _get_session()
    path = "/api/payments/device-addon/decrease"
    try:
        async with session.post(
            f"{_BASE}{path}",
            json={"telegram_id": telegram_id, "target_count": target_count},
            allow_redirects=False,
            timeout=_TIMEOUT_PAYMENT,
        ) as resp:
            if resp.status < 500:
                _note_backend_success()
            _reject_redirect(resp, path)
            if resp.status == 429:
                raise await _rate_limit_error(resp, path)
            if resp.status >= 400:
                exc = await _device_addon_error(resp, path)
                if isinstance(exc, ApiHttpError) and is_backend_unavailable(exc):
                    await _note_backend_failure(path, exc)
                raise exc
            return await resp.json()
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        await _note_transport_failure(exc)
        await _note_backend_failure(path, exc)
        raise


async def purchase_device_addon(telegram_id: int, quantity: int = 1) -> dict:
    """Bespoke request (not `_post`) — needs the structured 402 body
    (required_topup/price) and distinct 400/409/503 reason codes that the
    generic helper doesn't surface."""
    session = _get_session()
    path = "/api/payments/device-addon/purchase"
    try:
        async with session.post(
            f"{_BASE}{path}",
            json={"telegram_id": telegram_id, "quantity": quantity},
            allow_redirects=False,
            timeout=_TIMEOUT_PAYMENT,
        ) as resp:
            if resp.status < 500:
                _note_backend_success()
            _reject_redirect(resp, path)
            if resp.status == 429:
                raise await _rate_limit_error(resp, path)
            if resp.status == 402:
                body = await resp.json()
                detail = body.get("detail")
                required_topup = price = None
                if isinstance(detail, dict):
                    if detail.get("required_topup"):
                        required_topup = Decimal(detail["required_topup"])
                    if detail.get("price"):
                        price = Decimal(detail["price"])
                raise ApiInsufficientBalanceError(
                    required_topup,
                    price,
                    _response_error_number(resp),
                )
            if resp.status >= 400:
                exc = await _device_addon_error(resp, path)
                if isinstance(exc, ApiHttpError) and is_backend_unavailable(exc):
                    await _note_backend_failure(path, exc)
                raise exc
            return await resp.json()
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        await _note_transport_failure(exc)
        await _note_backend_failure(path, exc)
        raise


async def create_heleket_topup(
    telegram_id: int,
    amount_rub: float,
    currency: str = "USDT",
    network: str | None = None,
) -> dict:
    body: dict = {"telegram_id": telegram_id, "amount_rub": amount_rub, "currency": currency}
    if network:
        body["network"] = network
    return await _post("/api/payments/heleket/topup", body, timeout=_TIMEOUT_PAYMENT)


async def create_platega_topup(telegram_id: int, amount_rub: float, method_id: int = 2) -> dict:
    return await _post("/api/payments/platega/topup", {
        "telegram_id": telegram_id,
        "amount_rub": amount_rub,
        "method_id": method_id,
    }, timeout=_TIMEOUT_PAYMENT)


async def create_moxin_invoice(
    telegram_id: int,
    plan_id: int,
    method_key: str,
    period_id: int | None = None,
    *,
    is_gift: bool = False,
    device_addon_quantity: int = 0,
) -> dict:
    body = {
        "telegram_id": telegram_id,
        "plan_id": plan_id,
        "period_id": period_id,
        "method_key": method_key,
    }
    body.update(_gift_purchase_fields(is_gift, device_addon_quantity))
    return await _post("/api/payments/moxin/create", body, timeout=_TIMEOUT_PAYMENT)


async def create_moxin_topup(telegram_id: int, amount_rub: Decimal, method_key: str) -> dict:
    return await _post("/api/payments/moxin/topup", {
        "telegram_id": telegram_id,
        "amount_rub": str(amount_rub.quantize(Decimal("0.01"))),
        "method_key": method_key,
    }, timeout=_TIMEOUT_PAYMENT)


async def create_pay2328_invoice(
    telegram_id: int,
    plan_id: int,
    period_id: int | None = None,
    *,
    is_gift: bool = False,
    device_addon_quantity: int = 0,
) -> dict:
    body: dict = {"telegram_id": telegram_id, "plan_id": plan_id}
    if period_id is not None:
        body["period_id"] = period_id
    body.update(_gift_purchase_fields(is_gift, device_addon_quantity))
    return await _post("/api/payments/2328pay/create", body, timeout=_TIMEOUT_PAYMENT)


async def create_pay2328_topup(telegram_id: int, amount_rub: Decimal) -> dict:
    return await _post("/api/payments/2328pay/topup", {
        "telegram_id": telegram_id,
        "amount_rub": str(amount_rub.quantize(Decimal("0.01"))),
    }, timeout=_TIMEOUT_PAYMENT)


async def create_cispay_invoice(
    telegram_id: int,
    plan_id: int,
    method_key: str,
    period_id: int | None = None,
    *,
    is_gift: bool = False,
    device_addon_quantity: int = 0,
) -> dict:
    body: dict = {
        "telegram_id": telegram_id,
        "plan_id": plan_id,
        "payment_method": method_key,
    }
    if period_id is not None:
        body["period_id"] = period_id
    body.update(_gift_purchase_fields(is_gift, device_addon_quantity))
    return await _post("/api/payments/cispay/create", body, timeout=_TIMEOUT_PAYMENT)


async def create_cispay_topup(telegram_id: int, amount_rub: Decimal, method_key: str) -> dict:
    return await _post("/api/payments/cispay/topup", {
        "telegram_id": telegram_id,
        "amount_rub": str(amount_rub.quantize(Decimal("0.01"))),
        "payment_method": method_key,
    }, timeout=_TIMEOUT_PAYMENT)


async def create_anore_invoice(
    telegram_id: int,
    plan_id: int,
    method_key: str,
    period_id: int | None = None,
    *,
    is_gift: bool = False,
    device_addon_quantity: int = 0,
) -> dict:
    body: dict = {
        "telegram_id": telegram_id,
        "plan_id": plan_id,
        "payment_method": method_key,
    }
    if period_id is not None:
        body["period_id"] = period_id
    body.update(_gift_purchase_fields(is_gift, device_addon_quantity))
    return await _post("/api/payments/anore/create", body, timeout=_TIMEOUT_PAYMENT)


async def create_anore_topup(telegram_id: int, amount_rub: Decimal, method_key: str) -> dict:
    return await _post("/api/payments/anore/topup", {
        "telegram_id": telegram_id,
        "amount_rub": str(amount_rub.quantize(Decimal("0.01"))),
        "payment_method": method_key,
    }, timeout=_TIMEOUT_PAYMENT)


async def create_rollypay_invoice(
    telegram_id: int,
    plan_id: int,
    method_key: str,
    period_id: int | None = None,
    *,
    is_gift: bool = False,
    device_addon_quantity: int = 0,
) -> dict:
    body: dict = {
        "telegram_id": telegram_id,
        "plan_id": plan_id,
        "payment_method": method_key,
    }
    if period_id is not None:
        body["period_id"] = period_id
    body.update(_gift_purchase_fields(is_gift, device_addon_quantity))
    return await _post("/api/payments/rollypay/create", body, timeout=_TIMEOUT_PAYMENT)


async def create_rollypay_topup(telegram_id: int, amount_rub: Decimal, method_key: str) -> dict:
    return await _post("/api/payments/rollypay/topup", {
        "telegram_id": telegram_id,
        "amount_rub": str(amount_rub.quantize(Decimal("0.01"))),
        "payment_method": method_key,
    }, timeout=_TIMEOUT_PAYMENT)


async def check_payment(provider: str, payment_id: int, telegram_id: int) -> dict:
    if provider not in PAYMENT_CHECK_PROVIDERS:
        raise ValueError("unsupported payment provider")
    return await _post(
        f"/api/payments/{provider}/check/{payment_id}",
        {},
        params={"telegram_id": telegram_id},
        timeout=_TIMEOUT_PAYMENT,
    )
