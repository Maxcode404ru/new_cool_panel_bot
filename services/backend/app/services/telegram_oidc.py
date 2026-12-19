import base64
import logging
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.external_auth import state as auth_state
from app.services.external_auth.config import get_effective_provider_config
from app.services.external_auth.redirects import provider_callback_url
from app.services.secret_encryption import EncryptionKeyMissing, SecretDecryptionError

logger = logging.getLogger(__name__)

_AUTH_ENDPOINT = "https://oauth.telegram.org/auth"
_TOKEN_ENDPOINT = "https://oauth.telegram.org/token"
_JWKS_ENDPOINT = "https://oauth.telegram.org/.well-known/jwks.json"
_ISSUER = "https://oauth.telegram.org"

_PROVIDER = "telegram"

_jwks_cache: dict[str, Any] = {"keys": None, "fetched_at": 0.0}
_JWKS_CACHE_TTL_SECONDS = 3600


class ProviderUnavailableError(ValueError):
    pass


async def _provider_config(db: AsyncSession):
    try:
        config = await get_effective_provider_config(db, _PROVIDER)
    except (EncryptionKeyMissing, SecretDecryptionError) as exc:
        logger.warning("Telegram OIDC credentials are unavailable (%s)", getattr(exc, "code", type(exc).__name__))
        raise ProviderUnavailableError("provider_unavailable") from exc
    except Exception as exc:  # noqa: BLE001 — fail closed without exposing details
        logger.warning("Telegram OIDC configuration could not be read (%s)", type(exc).__name__)
        raise ProviderUnavailableError("provider_unavailable") from exc
    if not config.enabled or not config.client_id or not config.client_secret:
        raise ProviderUnavailableError("provider_unavailable")
    return config


async def _callback_url() -> str:
    try:
        return provider_callback_url(_PROVIDER)
    except RuntimeError as exc:
        logger.error("OAuth redirect configuration is invalid: %s", exc)
        raise ProviderUnavailableError("provider_unavailable") from exc


async def build_authorization_url(
    db: AsyncSession,
    trust_device: bool = False,
    mode: str = "login",
    initiator_user_id: int | None = None,
    campaign_id: int | None = None,
    return_path: str | None = None,
    terms_accepted: bool = False,
) -> str:
    from app.config import settings

    config = await _provider_config(db)
    redirect_uri = await _callback_url()
    verifier, challenge = auth_state.generate_pkce_pair()
    nonce = secrets.token_urlsafe(16)
    raw_state = await auth_state.create_state(
        db, provider=_PROVIDER, mode=mode, ttl_seconds=settings.telegram_oidc_state_ttl_seconds,
        pkce_verifier=verifier, nonce=nonce, initiator_user_id=initiator_user_id,
        campaign_id=campaign_id,
        trust_device=trust_device, return_path=return_path,
        terms_accepted=terms_accepted,
    )

    params = {
        "client_id": config.client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid profile",
        "state": raw_state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "nonce": nonce,
    }
    return f"{_AUTH_ENDPOINT}?{urlencode(params)}"


async def _get_jwks(force_refresh: bool = False) -> list[dict]:
    now = time.time()
    if not force_refresh and _jwks_cache["keys"] is not None and now - _jwks_cache["fetched_at"] < _JWKS_CACHE_TTL_SECONDS:
        return _jwks_cache["keys"]

    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.get(_JWKS_ENDPOINT)
        resp.raise_for_status()
    keys = resp.json().get("keys", [])
    _jwks_cache["keys"] = keys
    _jwks_cache["fetched_at"] = now
    return keys


_SUPPORTED_ALGORITHMS = {"RS256", "ES256", "EdDSA"}


async def _verify_id_token(id_token: str, client_id: str) -> dict:
    unverified_header = jwt.get_unverified_header(id_token)
    kid = unverified_header.get("kid")
    alg = unverified_header.get("alg", "RS256")

    if alg not in _SUPPORTED_ALGORITHMS:
        raise ValueError(
            f"unsupported id_token signing algorithm: {alg}. "
            f"Set @BotFather -> Web Login -> Advanced -> Signing Algorithm to RS256 or ES256."
        )

    keys = await _get_jwks()
    matching = next((k for k in keys if k.get("kid") == kid), None)
    if not matching:
        keys = await _get_jwks(force_refresh=True)
        matching = next((k for k in keys if k.get("kid") == kid), None)
    if not matching:
        raise ValueError("no matching JWKS key for id_token kid")

    signing_key = jwt.PyJWK.from_dict(matching, algorithm=alg).key

    return jwt.decode(
        id_token,
        signing_key,
        algorithms=[alg],
        audience=client_id,
        issuer=_ISSUER,
    )


def _check_nonce(claims: dict, expected_nonce: str | None) -> None:
    if expected_nonce is not None and claims.get("nonce") != expected_nonce:
        raise ValueError("Telegram id_token nonce mismatch")


async def exchange_code(
    db: AsyncSession, code: str, state: str
) -> tuple[dict, bool, str, int | None, int | None, bool]:
    config = await _provider_config(db)
    redirect_uri = await _callback_url()

    state_row = await auth_state.consume_state(db, state, _PROVIDER)
    if state_row is None:
        raise ValueError("unknown or expired state")

    trust_device = bool(state_row.trust_device)
    mode = state_row.mode or "login"
    initiator_user_id = state_row.initiator_user_id
    campaign_id = state_row.campaign_id
    terms_accepted = bool(state_row.terms_accepted)

    basic = base64.b64encode(
        f"{config.client_id}:{config.client_secret}".encode()
    ).decode()

    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.post(
            _TOKEN_ENDPOINT,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "client_id": config.client_id,
                "code_verifier": state_row.pkce_verifier,
            },
            headers={"Authorization": f"Basic {basic}"},
        )
    if resp.status_code != 200:
        logger.warning("Telegram token exchange failed with status %s", resp.status_code)
        raise ValueError("token exchange failed")

    id_token = resp.json().get("id_token")
    if not id_token:
        raise ValueError("token endpoint response has no id_token")

    claims = await _verify_id_token(id_token, config.client_id)
    _check_nonce(claims, state_row.nonce)
    return claims, trust_device, mode, initiator_user_id, campaign_id, terms_accepted
