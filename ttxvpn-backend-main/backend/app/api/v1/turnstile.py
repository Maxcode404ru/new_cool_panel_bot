from __future__ import annotations

import hmac
import logging
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB
from app.config import settings
from app.services.client_address import client_ip
from app.services.rate_limit import canonical_user_id, consume_counter, safe_ip
from app.services import telegram_auth
from app.services.turnstile import (
    TURNSTILE_MODE_ALWAYS,
    TURNSTILE_MODE_DISABLED,
    TURNSTILE_SCOPE_USER_INTERFACE,
    TURNSTILE_UI_CONTEXT_HEADER,
    clear_rate_limit_buckets,
    get_turnstile_settings,
    issue_challenge,
    issue_clearance,
    public_config,
    read_challenge,
    scope_applies,
    validate_token,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/security/turnstile", tags=["turnstile"])


class TurnstilePublicConfig(BaseModel):
    enabled: bool
    mode: Literal["disabled", "on_rate_limit", "always"]
    scope: Literal["user_interface", "global"]
    site_key: str | None
    telegram_mini_app_enabled: bool


class TurnstileChallengeOut(BaseModel):
    required: bool
    challenge: str | None = None
    expires_at: int | None = None


class TurnstileVerifyIn(BaseModel):
    token: str = Field(min_length=1, max_length=2048)
    challenge: str = Field(min_length=1, max_length=4096)


class TurnstileVerifyOut(BaseModel):
    verified: bool
    cleared: bool
    clearance: str | None = None
    clearance_expires_at: int | None = None


def _client_type(request: Request) -> str:
    key = request.headers.get("x-internal-key") or ""
    return "bot" if hmac.compare_digest(key, settings.internal_api_key) else "frontend"


async def _user_id(request: Request, db: AsyncSession) -> int | None:
    authorization = request.headers.get("authorization") or ""
    scheme, _, raw_token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not raw_token:
        return None
    try:
        session = telegram_auth.decode_session_token(raw_token)
    except ValueError:
        return None
    user_id = session.get("user_id")
    if isinstance(user_id, bool) or not isinstance(user_id, int):
        return None
    return await canonical_user_id(db, user_id)


async def _consume_turnstile_endpoint_limit(
    db: AsyncSession,
    *,
    key: str,
    ip_value: str,
    limit: int,
    window_seconds: int,
) -> None:
    allowed, retry_after = await consume_counter(
        db,
        key,
        f"ip:{ip_value}",
        datetime.now(timezone.utc),
        window_seconds,
        limit,
    )
    await db.commit()
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="turnstile_endpoint_rate_limited",
            headers={"Retry-After": str(retry_after)},
        )


@router.get("/config", response_model=TurnstilePublicConfig)
async def get_public_turnstile_config(db: AsyncSession = DB) -> TurnstilePublicConfig:
    snapshot = await get_turnstile_settings(db)
    return TurnstilePublicConfig(**public_config(snapshot))


@router.post("/challenge", response_model=TurnstileChallengeOut)
async def create_turnstile_challenge(
    request: Request,
    db: AsyncSession = DB,
) -> TurnstileChallengeOut:
    ip_value = safe_ip(client_ip(request))
    await _consume_turnstile_endpoint_limit(
        db,
        key="turnstile_challenge",
        ip_value=ip_value,
        limit=60,
        window_seconds=600,
    )
    snapshot = await get_turnstile_settings(db)
    client_type = _client_type(request)
    if not snapshot.ready or snapshot.mode == TURNSTILE_MODE_DISABLED:
        return TurnstileChallengeOut(required=False)

    user_id = await _user_id(request, db)
    if not scope_applies(
        snapshot.scope,
        client_type=client_type,
        ui_context=(request.headers.get(TURNSTILE_UI_CONTEXT_HEADER) or "").strip() == "1",
    ):
        return TurnstileChallengeOut(required=False)

    challenge = issue_challenge(
        ip_value=ip_value,
        user_id=user_id,
        route_group="ui",
        client_type=client_type,
        scope=snapshot.scope,
        purpose="always",
    )
    return TurnstileChallengeOut(
        required=True,
        challenge=challenge,
        expires_at=int(datetime.now(timezone.utc).timestamp()) + 300,
    )


@router.post("/verify", response_model=TurnstileVerifyOut)
async def verify_turnstile(
    body: TurnstileVerifyIn,
    request: Request,
    db: AsyncSession = DB,
) -> TurnstileVerifyOut:
    ip_value = safe_ip(client_ip(request))
    await _consume_turnstile_endpoint_limit(
        db,
        key="turnstile_verify",
        ip_value=ip_value,
        limit=20,
        window_seconds=600,
    )
    snapshot = await get_turnstile_settings(db)
    if not snapshot.ready or snapshot.mode == TURNSTILE_MODE_DISABLED:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="turnstile_not_configured")

    client_type = _client_type(request)
    user_id = await _user_id(request, db)
    challenge = read_challenge(
        body.challenge,
        ip_value=ip_value,
        user_id=user_id,
        client_type=client_type,
    )
    if challenge is None or challenge.scope != snapshot.scope:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="turnstile_challenge_invalid")
    if snapshot.scope == TURNSTILE_SCOPE_USER_INTERFACE and (
        request.headers.get(TURNSTILE_UI_CONTEXT_HEADER) or ""
    ).strip() != "1":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="turnstile_context_invalid")

    validation = await validate_token(db, body.token, ip_value=ip_value)
    if not validation.valid:
        logger.warning(
            "Turnstile verification rejected: reason=%s unavailable=%s",
            validation.reason,
            validation.unavailable,
        )
    if validation.unavailable:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="turnstile_unavailable")
    if not validation.valid:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="turnstile_verification_failed")

    cleared = await clear_rate_limit_buckets(db, challenge, ip_value=ip_value, user_id=user_id)
    clearance = None
    clearance_expires_at = None
    if snapshot.mode == TURNSTILE_MODE_ALWAYS:
        clearance, clearance_expires_at = issue_clearance(
            ip_value=ip_value,
            user_id=user_id,
            scope=snapshot.scope,
            cooldown_minutes=snapshot.cooldown_minutes,
        )
    return TurnstileVerifyOut(
        verified=True,
        cleared=bool(cleared),
        clearance=clearance,
        clearance_expires_at=clearance_expires_at,
    )
