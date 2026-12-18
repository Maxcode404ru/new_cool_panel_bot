from typing import ClassVar
from urllib.parse import urlencode

import httpx

from app.services.external_auth.providers import NormalizedIdentity, ProviderConfig

_AUTH_ENDPOINT = "https://oauth.yandex.ru/authorize"
_TOKEN_ENDPOINT = "https://oauth.yandex.ru/token"
_USERINFO_ENDPOINT = "https://login.yandex.ru/info"
_SCOPE = "login:info login:email"


class YandexProvider:
    name: ClassVar[str] = "yandex"
    required_credential_fields: ClassVar[tuple[str, ...]] = ("client_id", "client_secret")

    def is_configured(self, config: ProviderConfig) -> bool:
        return bool(config.client_id and config.client_secret)

    async def build_authorization_url(
        self, state: str, pkce_challenge: str | None, nonce: str | None, redirect_uri: str, config: ProviderConfig
    ) -> str:
        params = {
            "response_type": "code",
            "client_id": config.client_id,
            "redirect_uri": redirect_uri,
            "scope": _SCOPE,
            "state": state,
        }
        if pkce_challenge:
            params["code_challenge"] = pkce_challenge
            params["code_challenge_method"] = "S256"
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
            raise ValueError(f"Yandex token exchange failed: {resp.status_code} {resp.text}")
        return resp.json()

    async def fetch_identity(
        self, token_response: dict, config: ProviderConfig, expected_nonce: str | None = None
    ) -> NormalizedIdentity:
        access_token = token_response.get("access_token")
        if not access_token:
            raise ValueError("Yandex token response has no access_token")
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get(_USERINFO_ENDPOINT, headers={"Authorization": f"OAuth {access_token}"})
        if resp.status_code != 200:
            raise ValueError(f"Yandex userinfo request failed: {resp.status_code} {resp.text}")
        data = resp.json()

        email = data.get("default_email")
        return NormalizedIdentity(
            provider="yandex",
            provider_subject=str(data["id"]),
            email=email,
            email_verified=bool(email),
            display_name=data.get("display_name") or data.get("real_name"),
            avatar_url=(
                f"https://avatars.yandex.net/get-yapic/{data['default_avatar_id']}/islands-200"
                if data.get("default_avatar_id") and not data.get("is_avatar_empty", True)
                else None
            ),
        )
