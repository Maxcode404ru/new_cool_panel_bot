import base64
import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ExternalAuthState
from app.services import redis_client

_ALLOWED_RETURN_PATH_PREFIXES = ("/",)

_STATE_KEY_PREFIX = "oidcstate"


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def generate_pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:128]
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
    return verifier, challenge


def validate_return_path(return_path: str | None) -> str | None:
    if not return_path:
        return None
    parsed = urlparse(return_path)
    if parsed.scheme or parsed.netloc:
        return None
    if not return_path.startswith(_ALLOWED_RETURN_PATH_PREFIXES):
        return None
    return return_path


async def create_state(
    db: AsyncSession,
    provider: str,
    mode: str,
    ttl_seconds: int,
    pkce_verifier: str | None = None,
    nonce: str | None = None,
    initiator_user_id: int | None = None,
    campaign_id: int | None = None,
    trust_device: bool = False,
    return_path: str | None = None,
    terms_accepted: bool = False,
) -> str:
    client = await redis_client.get_redis()
    if client is not None:
        try:
            raw_state = secrets.token_urlsafe(32)
            now = datetime.now(timezone.utc)
            payload = json.dumps({
                "provider": provider,
                "mode": mode,
                "terms_accepted": bool(terms_accepted),
                "pkce_verifier": pkce_verifier,
                "nonce": nonce,
                "initiator_user_id": initiator_user_id,
                "campaign_id": campaign_id,
                "trust_device": trust_device,
                "return_path": validate_return_path(return_path),
                "expires_at": int((now + timedelta(seconds=ttl_seconds)).timestamp()),
            })
            await client.set(f"{_STATE_KEY_PREFIX}:{_hash(raw_state)}", payload, ex=ttl_seconds)
            return raw_state
        except Exception:
            redis_client.note_fallback("auth-state creation")

    raw_state = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    db.add(ExternalAuthState(
        state_hash=_hash(raw_state),
        provider=provider,
        mode=mode,
        terms_accepted=terms_accepted,
        pkce_verifier=pkce_verifier,
        nonce=nonce,
        initiator_user_id=initiator_user_id,
        campaign_id=campaign_id,
        trust_device=trust_device,
        return_path=validate_return_path(return_path),
        expires_at=now + timedelta(seconds=ttl_seconds),
    ))
    await db.commit()
    return raw_state


async def _consume_state_redis(client, raw_state: str, provider: str) -> ExternalAuthState | None:
    payload = await client.getdel(f"{_STATE_KEY_PREFIX}:{_hash(raw_state)}")
    if not payload:
        return None
    data = json.loads(payload)
    if data.get("provider") != provider:
        return None
    expires_at = datetime.fromtimestamp(data["expires_at"], tz=timezone.utc)
    if expires_at < datetime.now(timezone.utc):
        return None
    return ExternalAuthState(
        provider=data["provider"],
        mode=data["mode"],
        terms_accepted=bool(data.get("terms_accepted")),
        pkce_verifier=data.get("pkce_verifier"),
        nonce=data.get("nonce"),
        initiator_user_id=data.get("initiator_user_id"),
        campaign_id=data.get("campaign_id"),
        trust_device=bool(data.get("trust_device")),
        return_path=data.get("return_path"),
        expires_at=expires_at,
    )


async def consume_state(db: AsyncSession, raw_state: str, provider: str) -> ExternalAuthState | None:
    client = await redis_client.get_redis()
    if client is not None:
        try:
            return await _consume_state_redis(client, raw_state, provider)
        except Exception:
            redis_client.note_fallback("auth-state consumption")

    state_hash = _hash(raw_state)
    result = await db.execute(select(ExternalAuthState).where(ExternalAuthState.state_hash == state_hash))
    row = result.scalar_one_or_none()
    if row is None or row.provider != provider:
        return None
    if row.consumed_at is not None or row.expires_at < datetime.now(timezone.utc):
        return None

    claim = await db.execute(
        update(ExternalAuthState)
        .where(ExternalAuthState.id == row.id, ExternalAuthState.consumed_at.is_(None))
        .values(consumed_at=datetime.now(timezone.utc))
    )
    await db.commit()
    if claim.rowcount == 0:
        return None
    return row
