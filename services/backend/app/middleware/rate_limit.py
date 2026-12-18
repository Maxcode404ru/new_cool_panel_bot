import asyncio
import hmac
import json
import logging
import re
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.api.v1.health import LIVENESS_PATH, READINESS_PATH
from app.config import settings
from app.database import AsyncSessionFactory, get_db
from app.middleware.error_numbers import ERROR_NUMBER_HEADER
from app.services import error_codes
from app.services import telegram_auth
from app.services.client_address import client_ip, is_trusted_request_source
from app.services.rate_limit import (
    canonical_user_id,
    consume_policy,
    get_rate_limit_policy,
    safe_ip,
    user_id_from_path,
    user_id_from_telegram_id,
)
from app.services.turnstile import (
    TURNSTILE_CLEARANCE_HEADER,
    TURNSTILE_ALWAYS_EXEMPT_PATHS,
    TURNSTILE_TELEGRAM_MINI_APP_CONTEXT,
    TURNSTILE_MODE_ALWAYS,
    TURNSTILE_MODE_ON_RATE_LIMIT,
    TURNSTILE_PATHS,
    client_context_present,
    clearance_is_valid,
    get_turnstile_settings,
    issue_challenge,
    scope_applies,
    ui_context_present,
)

logger = logging.getLogger(__name__)

_PROBE_PATHS = {LIVENESS_PATH, READINESS_PATH}
_INTERNAL_BYPASS_PATHS = {"/api/system/heartbeat"}
_BOT_BODY_MAX_BYTES = 64 * 1024
_RATE_LIMIT_TIMEOUT_SECONDS = 1.0
_TELEGRAM_LOGIN_STATUS_PATH = "/api/auth/telegram/login-code/status"

_CABINET_REFERRAL_READ_PATHS = {
    "/api/me/referral",
    "/api/me/referral/invited",
    "/api/me/referral/operations",
}
_CABINET_BALANCE_READ_PATHS = {
    "/api/me/balance/history",
    "/api/me/balance/payment-methods",
}
_CABINET_PROMO_READ_PATHS = {
    "/api/me/promo/telegram-community",
}
_CABINET_PAYMENT_DETAIL_PATH = re.compile(
    r"^/api/me/payments/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?:/check)?/?\Z",
    re.IGNORECASE,
)
_CABINET_PLAN_READ_PATH = re.compile(r"^/api/plans(?:/[0-9]+(?:/locations/[0-9]+)?/icon)?/?$")


@asynccontextmanager
async def _request_db(request: Request) -> AsyncIterator:
    override = request.app.dependency_overrides.get(get_db)
    if override is not None:
        generator = override()
        db = await anext(generator)
        try:
            yield db
        finally:
            await generator.aclose()
        return
    async with AsyncSessionFactory() as db:
        yield db


def _route_group(path: str, method: str) -> str:
    if path.endswith("/stream"):
        return "sse"
    if path == _TELEGRAM_LOGIN_STATUS_PATH:
        return "public"
    if path in {"/api/auth/telegram/login", "/api/auth/telegram/callback", "/api/auth/telegram/webapp", "/api/auth/telegram/login-code"}:
        return "telegram_login"
    if path.startswith("/api/auth/"):
        return "auth"
    if path.startswith("/api/admin/") or path == "/api/admin":
        return "admin"
    if _CABINET_PAYMENT_DETAIL_PATH.match(path):
        return "cabinet_read"
    if method == "GET" and path.rstrip("/") in _CABINET_BALANCE_READ_PATHS:
        return "cabinet_read"
    if path.startswith("/api/me/payments") or path.startswith("/api/me/balance") or path.startswith("/api/payments"):
        return "payments"
    if method == "GET" and path.rstrip("/") in _CABINET_PROMO_READ_PATHS:
        return "cabinet_read"
    if path.startswith("/api/me/promo") or path.startswith("/api/promo"):
        return "promotions"
    if path.startswith("/api/me/referral"):
        if method == "GET" and path.rstrip("/") in _CABINET_REFERRAL_READ_PATHS:
            return "cabinet_read"
        return "referrals"
    if path.startswith("/api/referral"):
        return "referrals"
    if path.startswith("/api/me/support"):
        return "support"
    if path.startswith("/api/me/"):
        return "cabinet_read" if method == "GET" else "cabinet_write"
    if path.startswith("/api/users/"):
        return "cabinet_read" if method == "GET" else "cabinet_write"
    if method == "GET" and _CABINET_PLAN_READ_PATH.match(path):
        return "cabinet_read"
    return "public"


def _is_internal_request(request: Request) -> bool:
    key = request.headers.get("x-internal-key") or ""
    expected = settings.internal_api_key or ""
    if not key or not expected:
        return False
    return hmac.compare_digest(key.encode("utf-8"), expected.encode("utf-8"))


def _client_type(request: Request) -> str:
    return "bot" if _is_internal_request(request) else "frontend"


def _token_claims(request: Request) -> tuple[int | None, int | None, str | None, bool]:
    authorization = request.headers.get("authorization") or ""
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None, None, None, False
    try:
        session = telegram_auth.decode_session_token(token)
    except ValueError:
        return None, None, None, True
    user_id = session.get("user_id")
    if not isinstance(user_id, int):
        user_id = None
    telegram_id = session.get("telegram_id")
    if not isinstance(telegram_id, int):
        telegram_id = None
    client_context = session.get("client_context")
    if not isinstance(client_context, str):
        client_context = None
    return user_id, telegram_id, client_context, True


async def _body_telegram_id(request: Request) -> int | None:
    if request.method not in {"POST", "PATCH", "PUT"}:
        return None
    if "application/json" not in (request.headers.get("content-type") or ""):
        return None
    try:
        length = int(request.headers.get("content-length") or "0")
    except ValueError:
        return None
    if length <= 0 or length > _BOT_BODY_MAX_BYTES:
        return None
    try:
        payload = json.loads(await request.body())
    except ValueError:
        return None
    value = payload.get("telegram_id") if isinstance(payload, dict) else None
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


class RateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.method == "OPTIONS" or not request.url.path.startswith("/api/"):
            return await call_next(request)
        if request.url.path in _PROBE_PATHS:
            return await call_next(request)
        if request.url.path in TURNSTILE_PATHS:
            return await call_next(request)
        if _is_internal_request(request) and request.url.path in _INTERNAL_BYPASS_PATHS:
            return await call_next(request)

        ip_value = safe_ip(client_ip(request))
        route_group = _route_group(request.url.path, request.method)
        client_type = _client_type(request)
        allowed = True
        retry_after = 0
        turnstile = None
        turnstile_applies = False
        user_id: int | None = None
        captcha_challenge: str | None = None
        db = None

        async def _rollback_quietly() -> None:
            # A cancelled DB call leaves an invalid transaction. Roll it back
            # with its own bound so a wedged connection cannot extend the
            # request beyond the rate-limit budget; failures stay diagnostic.
            if db is None:
                return
            try:
                await asyncio.wait_for(db.rollback(), timeout=5)
            except Exception:
                logger.debug("Rate-limit session rollback failed", exc_info=True)

        try:
            async with _request_db(request) as db:
                try:
                    async with asyncio.timeout(_RATE_LIMIT_TIMEOUT_SECONDS):
                        policy = await get_rate_limit_policy(db)
                        turnstile = await get_turnstile_settings(db)
                        user_id, telegram_id, session_client_context, token_present = _token_claims(request)
                        if user_id is None:
                            user_id = await user_id_from_telegram_id(db, telegram_id)
                        if user_id is None and client_type == "bot":
                            user_id = await user_id_from_path(db, request.url.path)
                        if user_id is None and client_type == "bot":
                            user_id = await user_id_from_telegram_id(db, await _body_telegram_id(request))
                        user_id = await canonical_user_id(db, user_id)

                        telegram_mini_app_context = (
                            client_context_present(request.headers)
                            and is_trusted_request_source(request)
                            and (
                                not token_present
                                or session_client_context == TURNSTILE_TELEGRAM_MINI_APP_CONTEXT
                            )
                        )

                        turnstile_applies = turnstile.ready and scope_applies(
                            turnstile.scope,
                            client_type=client_type,
                            ui_context=ui_context_present(request.headers),
                        )
                        if (
                            turnstile_applies
                            and turnstile.mode == TURNSTILE_MODE_ALWAYS
                            and request.url.path not in TURNSTILE_ALWAYS_EXEMPT_PATHS
                            and not (
                                telegram_mini_app_context
                                and not turnstile.telegram_mini_app_enabled
                            )
                            and not clearance_is_valid(
                                request.headers.get(TURNSTILE_CLEARANCE_HEADER),
                                ip_value=ip_value,
                                user_id=user_id,
                                scope=turnstile.scope,
                            )
                        ):
                            captcha_challenge = issue_challenge(
                                ip_value=ip_value,
                                user_id=user_id,
                                route_group="ui",
                                client_type=client_type,
                                scope=turnstile.scope,
                                purpose="always",
                            )
                        else:
                            allowed, retry_after = await consume_policy(
                                db,
                                policy,
                                route_group,
                                client_type,
                                ip_value,
                                user_id,
                            )
                except TimeoutError:
                    logger.debug("Rate-limit check timed out; failing open")
                    # The request session must be usable by the endpoint
                    # (in tests it is the very same session).
                    await _rollback_quietly()
        except Exception:
            logger.debug("Rate-limit check failed open", exc_info=True)
            await _rollback_quietly()

        if captcha_challenge is not None:
            return JSONResponse(
                status_code=403,
                content={
                    "detail": "turnstile_required",
                    "captcha_required": True,
                    "captcha_challenge": captcha_challenge,
                },
            )
        if not allowed:
            content = {"detail": "rate_limit_exceeded"}
            if turnstile_applies and turnstile is not None and turnstile.mode in {
                TURNSTILE_MODE_ON_RATE_LIMIT,
                TURNSTILE_MODE_ALWAYS,
            }:
                content.update({
                    "captcha_required": True,
                    "captcha_challenge": issue_challenge(
                        ip_value=ip_value,
                        user_id=user_id,
                        route_group=route_group,
                        client_type=client_type,
                        scope=turnstile.scope,
                        purpose="rate_limit",
                    ),
                })
            return JSONResponse(
                status_code=429,
                content=content,
                headers={
                    "Retry-After": str(retry_after),
                    ERROR_NUMBER_HEADER: error_codes.number_for("rate_limit_exceeded") or "E5006",
                },
            )
        return await call_next(request)
