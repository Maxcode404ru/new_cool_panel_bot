from __future__ import annotations

import base64
import binascii
from datetime import datetime, timezone
import hashlib
import hmac
import json
import logging
import secrets
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx
from sqlalchemy import delete, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import AdminTurnstileSettings, ApplicationSecret, RateLimitCounter
from app.services.rate_limit import get_rate_limit_policy, identity_hash, plan_buckets, window_start
from app.services.secret_encryption import SecretCategory
from app.services.secret_store import get_secret

logger = logging.getLogger(__name__)

TURNSTILE_SITEVERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
TURNSTILE_SECRET_NAME = "turnstile_secret_key"
TURNSTILE_ACTION = "ttxvpn"
TURNSTILE_TOKEN_MAX_LENGTH = 2048
TURNSTILE_CHALLENGE_TTL_SECONDS = 300
TURNSTILE_MODE_DISABLED = "disabled"
TURNSTILE_MODE_ON_RATE_LIMIT = "on_rate_limit"
TURNSTILE_MODE_ALWAYS = "always"
TURNSTILE_MODES = (
    TURNSTILE_MODE_DISABLED,
    TURNSTILE_MODE_ON_RATE_LIMIT,
    TURNSTILE_MODE_ALWAYS,
)
TURNSTILE_SCOPE_USER_INTERFACE = "user_interface"
TURNSTILE_SCOPE_GLOBAL = "global"
TURNSTILE_SCOPES = (TURNSTILE_SCOPE_USER_INTERFACE, TURNSTILE_SCOPE_GLOBAL)
TURNSTILE_DEFAULT_COOLDOWN_MINUTES = 10
TURNSTILE_MIN_COOLDOWN_MINUTES = 1
TURNSTILE_MAX_COOLDOWN_MINUTES = 24 * 60
TURNSTILE_UI_CONTEXT_HEADER = "x-twentur-ui-context"
TURNSTILE_CLIENT_CONTEXT_HEADER = "x-twentur-client-context"
TURNSTILE_TELEGRAM_MINI_APP_CONTEXT = "telegram_mini_app"
TURNSTILE_CLEARANCE_HEADER = "x-twentur-turnstile-clearance"

TURNSTILE_CONFIG_PATH = "/api/security/turnstile/config"
TURNSTILE_CHALLENGE_PATH = "/api/security/turnstile/challenge"
TURNSTILE_VERIFY_PATH = "/api/security/turnstile/verify"
TURNSTILE_ALWAYS_EXEMPT_PATHS = {"/api/auth/telegram/webapp"}
TURNSTILE_PATHS = {
    TURNSTILE_CONFIG_PATH,
    TURNSTILE_CHALLENGE_PATH,
    TURNSTILE_VERIFY_PATH,
}


@dataclass(frozen=True)
class TurnstileSettingsSnapshot:
    mode: str
    scope: str
    cooldown_minutes: int
    telegram_mini_app_enabled: bool
    site_key: str | None
    secret_configured: bool
    status: str
    updated_at: datetime | None

    @property
    def ready(self) -> bool:
        return self.mode != TURNSTILE_MODE_DISABLED and self.status == "ready"


@dataclass(frozen=True)
class TurnstileChallenge:
    route_group: str
    client_type: str
    user_id: int | None
    scope: str
    purpose: str
    expires_at: int


@dataclass(frozen=True)
class TurnstileValidation:
    valid: bool
    unavailable: bool = False
    reason: str | None = None


_SETTINGS_CACHE_TTL = 5.0
_settings_cache: tuple[float, TurnstileSettingsSnapshot] | None = None


def validate_mode(value: str) -> str:
    if value not in TURNSTILE_MODES:
        raise ValueError("invalid_turnstile_mode")
    return value


def validate_scope(value: str) -> str:
    if value not in TURNSTILE_SCOPES:
        raise ValueError("invalid_turnstile_scope")
    return value


def validate_cooldown_minutes(value: int) -> int:
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not TURNSTILE_MIN_COOLDOWN_MINUTES <= value <= TURNSTILE_MAX_COOLDOWN_MINUTES
    ):
        raise ValueError("invalid_turnstile_cooldown_minutes")
    return value


def invalidate_turnstile_cache() -> None:
    global _settings_cache
    _settings_cache = None


async def get_turnstile_settings(
    db: AsyncSession, *, force_refresh: bool = False
) -> TurnstileSettingsSnapshot:
    global _settings_cache
    now = time.monotonic()
    if not force_refresh and _settings_cache is not None and now - _settings_cache[0] < _SETTINGS_CACHE_TTL:
        return _settings_cache[1]

    row = await db.get(AdminTurnstileSettings, 1)
    secret = await db.get(ApplicationSecret, TURNSTILE_SECRET_NAME)
    mode = row.mode if row is not None else TURNSTILE_MODE_DISABLED
    scope = row.scope if row is not None else TURNSTILE_SCOPE_USER_INTERFACE
    cooldown = row.cooldown_minutes if row is not None else TURNSTILE_DEFAULT_COOLDOWN_MINUTES
    telegram_mini_app_enabled = row.telegram_mini_app_enabled if row is not None else False
    site_key = row.site_key.strip() if row and row.site_key else None
    secret_configured = bool(secret and secret.ciphertext)

    if mode == TURNSTILE_MODE_DISABLED:
        status = TURNSTILE_MODE_DISABLED
    elif site_key and secret_configured:
        status = "ready"
    else:
        status = "incomplete"

    snapshot = TurnstileSettingsSnapshot(
        mode=mode,
        scope=scope,
        cooldown_minutes=cooldown,
        telegram_mini_app_enabled=telegram_mini_app_enabled,
        site_key=site_key,
        secret_configured=secret_configured,
        status=status,
        updated_at=row.updated_at if row is not None else None,
    )
    _settings_cache = (now, snapshot)
    return snapshot


def public_config(snapshot: TurnstileSettingsSnapshot) -> dict[str, object]:
    if not snapshot.ready:
        return {
            "enabled": False,
            "mode": TURNSTILE_MODE_DISABLED,
            "scope": snapshot.scope,
            "site_key": None,
            "telegram_mini_app_enabled": snapshot.telegram_mini_app_enabled,
        }
    return {
        "enabled": True,
        "mode": snapshot.mode,
        "scope": snapshot.scope,
        "site_key": snapshot.site_key,
        "telegram_mini_app_enabled": snapshot.telegram_mini_app_enabled,
    }


def ui_context_present(headers) -> bool:
    return (headers.get(TURNSTILE_UI_CONTEXT_HEADER) or "").strip().lower() == "1"


def client_context_present(headers) -> bool:
    return (headers.get(TURNSTILE_CLIENT_CONTEXT_HEADER) or "").strip().lower() == TURNSTILE_TELEGRAM_MINI_APP_CONTEXT


def scope_applies(scope: str, *, client_type: str, ui_context: bool) -> bool:
    if client_type == "bot":
        return False
    return scope == TURNSTILE_SCOPE_GLOBAL or ui_context


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _b64decode(value: str) -> bytes:
    if not value or len(value) > 4096:
        raise ValueError("invalid_turnstile_token")
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _sign_payload(payload: dict[str, object]) -> str:
    encoded = _b64encode(
        json.dumps(payload, ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    signature = hmac.new(settings.jwt_secret.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256).digest()
    return f"{encoded}.{_b64encode(signature)}"


def _read_signed_payload(token: str, *, kind: str) -> dict[str, object] | None:
    try:
        encoded, signature = token.split(".", 1)
        expected = hmac.new(settings.jwt_secret.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256).digest()
        if not hmac.compare_digest(_b64decode(signature), expected):
            return None
        payload = json.loads(_b64decode(encoded))
    except (binascii.Error, ValueError, TypeError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or payload.get("kind") != kind:
        return None
    expires_at = payload.get("exp")
    if isinstance(expires_at, bool) or not isinstance(expires_at, int) or expires_at < int(time.time()):
        return None
    return payload


def _ip_digest(ip_value: str) -> str:
    return hmac.new(
        settings.jwt_secret.encode("utf-8"),
        f"turnstile-ip:{ip_value}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def issue_challenge(
    *,
    ip_value: str,
    user_id: int | None,
    route_group: str,
    client_type: str,
    scope: str,
    purpose: str,
) -> str:
    now = int(time.time())
    payload = {
        "kind": "turnstile_challenge",
        "v": 1,
        "nonce": secrets.token_urlsafe(12),
        "ip": _ip_digest(ip_value),
        "uid": user_id,
        "route": route_group,
        "client": client_type,
        "scope": scope,
        "purpose": purpose,
        "iat": now,
        "exp": now + TURNSTILE_CHALLENGE_TTL_SECONDS,
    }
    return _sign_payload(payload)


def read_challenge(token: str, *, ip_value: str, user_id: int | None, client_type: str) -> TurnstileChallenge | None:
    payload = _read_signed_payload(token, kind="turnstile_challenge")
    if payload is None:
        logger.warning("Turnstile challenge rejected: reason=invalid_or_expired")
        return None
    if payload.get("ip") != _ip_digest(ip_value):
        logger.warning(
            "Turnstile challenge rejected: reason=client_ip_changed; check "
            "CLOUDFLARE_PROXY_ENABLED and TRUSTED_PROXY_NETWORKS"
        )
        return None
    challenge_user_id = payload.get("uid")
    if challenge_user_id is not None and challenge_user_id != user_id:
        logger.warning("Turnstile challenge rejected: reason=user_changed")
        return None
    if payload.get("client") != client_type:
        logger.warning("Turnstile challenge rejected: reason=client_type_changed")
        return None
    route_group = payload.get("route")
    scope = payload.get("scope")
    purpose = payload.get("purpose")
    expires_at = payload.get("exp")
    if not all(isinstance(value, str) and value for value in (route_group, scope, purpose)):
        return None
    if isinstance(expires_at, bool) or not isinstance(expires_at, int):
        return None
    return TurnstileChallenge(
        route_group=route_group,
        client_type=client_type,
        user_id=user_id,
        scope=scope,
        purpose=purpose,
        expires_at=expires_at,
    )


def issue_clearance(*, ip_value: str, user_id: int | None, scope: str, cooldown_minutes: int) -> tuple[str, int]:
    now = int(time.time())
    expires_at = now + cooldown_minutes * 60
    payload = {
        "kind": "turnstile_clearance",
        "v": 1,
        "nonce": secrets.token_urlsafe(12),
        "ip": _ip_digest(ip_value),
        "uid": user_id,
        "scope": scope,
        "iat": now,
        "exp": expires_at,
    }
    return _sign_payload(payload), expires_at


def clearance_is_valid(
    token: str | None,
    *,
    ip_value: str,
    user_id: int | None,
    scope: str,
) -> bool:
    if not token:
        return False
    payload = _read_signed_payload(token, kind="turnstile_clearance")
    return bool(
        payload
        and payload.get("ip") == _ip_digest(ip_value)
        and (payload.get("uid") is None or payload.get("uid") == user_id)
        and payload.get("scope") == scope
    )


def expected_hostnames() -> set[str]:
    hosts: set[str] = set()
    for origin in settings.get_allowed_origins():
        hostname = urlsplit(origin).hostname
        if hostname:
            hosts.add(hostname.rstrip(".").lower())
    return hosts


async def validate_token(
    db: AsyncSession,
    token: str,
    *,
    ip_value: str,
) -> TurnstileValidation:
    if not isinstance(token, str) or not token.strip() or len(token) > TURNSTILE_TOKEN_MAX_LENGTH:
        return TurnstileValidation(valid=False, reason="invalid_input_response")

    try:
        secret = await get_secret(db, TURNSTILE_SECRET_NAME, SecretCategory.INTEGRATIONS)
    except Exception as exc:
        logger.error("Turnstile secret cannot be read: %s", type(exc).__name__)
        return TurnstileValidation(valid=False, unavailable=True, reason="configuration_error")
    if not secret:
        return TurnstileValidation(valid=False, unavailable=True, reason="not_configured")

    payload: dict[str, str] = {"secret": secret, "response": token.strip()}
    if ip_value != "unknown":
        payload["remoteip"] = ip_value

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(TURNSTILE_SITEVERIFY_URL, json=payload)
            response.raise_for_status()
            result = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("Turnstile siteverify unavailable: %s", type(exc).__name__)
        return TurnstileValidation(valid=False, unavailable=True, reason="provider_unavailable")

    if not isinstance(result, dict):
        return TurnstileValidation(valid=False, unavailable=True, reason="invalid_provider_response")
    if result.get("success") is not True:
        errors = result.get("error-codes")
        reason = errors[0] if isinstance(errors, list) and errors and isinstance(errors[0], str) else "verification_failed"
        return TurnstileValidation(valid=False, reason=reason)

    action = result.get("action")
    hostname = result.get("hostname")
    if action != TURNSTILE_ACTION:
        return TurnstileValidation(valid=False, reason="action_mismatch")
    if not isinstance(hostname, str) or hostname.rstrip(".").lower() not in expected_hostnames():
        return TurnstileValidation(valid=False, reason="hostname_mismatch")
    return TurnstileValidation(valid=True)


async def clear_rate_limit_buckets(
    db: AsyncSession,
    challenge: TurnstileChallenge,
    *,
    ip_value: str,
    user_id: int | None,
) -> int:
    if challenge.route_group == "ui":
        return 0
    policy = await get_rate_limit_policy(db, force_refresh=True)
    buckets = plan_buckets(
        policy,
        challenge.route_group,
        challenge.client_type,
        ip_value,
        user_id,
    )
    if not buckets:
        return 0

    now = datetime.now(timezone.utc)
    keys = []
    for bucket in buckets:
        keys.append((
            bucket.counter_key,
            identity_hash(bucket.counter_key, bucket.identity),
            window_start(now, bucket.window_seconds),
        ))
    result = await db.execute(
        delete(RateLimitCounter).where(
            tuple_(
                RateLimitCounter.rule_key,
                RateLimitCounter.identity_hash,
                RateLimitCounter.window_start,
            ).in_(keys)
        )
    )
    await db.commit()
    return result.rowcount or 0
