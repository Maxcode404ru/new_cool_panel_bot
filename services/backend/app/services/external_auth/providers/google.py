import time
from typing import Any, ClassVar
from urllib.parse import urlencode

import httpx
import jwt

from app.services.external_auth.providers import NormalizedIdentity, ProviderConfig

_AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
_DISCOVERY_ENDPOINT = "https://accounts.google.com/.well-known/openid-configuration"
_ISSUER = "https://accounts.google.com"
_ID_TOKEN_ALGORITHM = "RS256"
_SCOPE = "openid email profile"

_jwks_cache: dict[str, Any] = {"keys": None, "jwks_uri": None, "fetched_at": 0.0}
_JWKS_CACHE_TTL_SECONDS = 3600


class GoogleProvider:
    name: ClassVar[str] = "google"
    required_credential_fields: ClassVar[tuple[str, ...]] = ("client_id", "client_secret")

    def is_configured(self, config: ProviderConfig) -> bool:
        return bool(config.client_id and config.client_secret)

    async def build_authorization_url(
        self, state: str, pkce_challenge: str | None, nonce: str | None, redirect_uri: str, config: ProviderConfig
    ) -> str:
        params = {
            "client_id": config.client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": _SCOPE,
            "state": state,
            "access_type": "online",
        }
        if pkce_challenge:
            params["code_challenge"] = pkce_challenge
            params["code_challenge_method"] = "S256"
        if nonce:
            params["nonce"] = nonce
        return f"{_AUTH_ENDPOINT}?{urlencode(params)}"

    async def exchange_code(
        self, code: str, pkce_verifier: str | None, redirect_uri: str, config: ProviderConfig
    ) -> dict:
        data = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": config.client_id,
            "client_secret": config.client_secret,
        }
        if pkce_verifier:
            data["code_verifier"] = pkce_verifier
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(_TOKEN_ENDPOINT, data=data)
        if resp.status_code != 200:
            raise ValueError(f"Google token exchange failed: {resp.status_code} {resp.text}")
        return resp.json()

    async def fetch_identity(
        self, token_response: dict, config: ProviderConfig, expected_nonce: str | None = None
    ) -> NormalizedIdentity:
        id_token = token_response.get("id_token")
        if not id_token:
            raise ValueError("Google token response has no id_token")
        claims = await _verify_id_token(id_token, config.client_id)
        if expected_nonce is not None and claims.get("nonce") != expected_nonce:
            raise ValueError("Google id_token nonce mismatch")
        return NormalizedIdentity(
            provider="google",
            provider_subject=str(claims["sub"]),
            email=claims.get("email") if claims.get("email_verified") else None,
            email_verified=bool(claims.get("email_verified")),
            display_name=claims.get("name"),
            avatar_url=claims.get("picture"),
        )


async def _get_jwks(force_refresh: bool = False) -> list[dict]:
    now = time.time()
    if not force_refresh and _jwks_cache["keys"] is not None and now - _jwks_cache["fetched_at"] < _JWKS_CACHE_TTL_SECONDS:
        return _jwks_cache["keys"]

    async with httpx.AsyncClient(timeout=10) as client:
        if _jwks_cache["jwks_uri"] is None or force_refresh:
            discovery_resp = await client.get(_DISCOVERY_ENDPOINT)
            discovery_resp.raise_for_status()
            _jwks_cache["jwks_uri"] = discovery_resp.json()["jwks_uri"]
        jwks_resp = await client.get(_jwks_cache["jwks_uri"])
        jwks_resp.raise_for_status()
    keys = jwks_resp.json().get("keys", [])
    _jwks_cache["keys"] = keys
    _jwks_cache["fetched_at"] = now
    return keys


async def _verify_id_token(id_token: str, client_id: str) -> dict:
    unverified_header = jwt.get_unverified_header(id_token)
    kid = unverified_header.get("kid")
    if unverified_header.get("alg") != _ID_TOKEN_ALGORITHM:
        raise ValueError("unsupported Google id_token signing algorithm")

    keys = await _get_jwks()
    matching = next((k for k in keys if k.get("kid") == kid), None)
    if not matching:
        keys = await _get_jwks(force_refresh=True)
        matching = next((k for k in keys if k.get("kid") == kid), None)
    if not matching:
        raise ValueError("no matching JWKS key for Google id_token kid")

    signing_key = jwt.PyJWK.from_dict(matching, algorithm=_ID_TOKEN_ALGORITHM).key
    return jwt.decode(id_token, signing_key, algorithms=[_ID_TOKEN_ALGORITHM], audience=client_id, issuer=_ISSUER)
