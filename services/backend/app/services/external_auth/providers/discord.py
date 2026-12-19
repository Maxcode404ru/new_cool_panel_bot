from typing import ClassVar
from urllib.parse import urlencode

import httpx

from app.services.external_auth.providers import NormalizedIdentity, ProviderConfig

_AUTH_ENDPOINT = "https://discord.com/oauth2/authorize"
_TOKEN_ENDPOINT = "https://discord.com/api/oauth2/token"
_USERINFO_ENDPOINT = "https://discord.com/api/users/@me"
_SCOPE = "identify email"


class DiscordProvider:
    name: ClassVar[str] = "discord"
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
        }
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
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(
                _TOKEN_ENDPOINT, data=data, headers={"Content-Type": "application/x-www-form-urlencoded"}
            )
        if resp.status_code != 200:
            raise ValueError(f"Discord token exchange failed: {resp.status_code} {resp.text}")
        return resp.json()

    async def fetch_identity(
        self, token_response: dict, config: ProviderConfig, expected_nonce: str | None = None
    ) -> NormalizedIdentity:
        access_token = token_response.get("access_token")
        if not access_token:
            raise ValueError("Discord token response has no access_token")
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get(_USERINFO_ENDPOINT, headers={"Authorization": f"Bearer {access_token}"})
        if resp.status_code != 200:
            raise ValueError(f"Discord userinfo request failed: {resp.status_code} {resp.text}")
        data = resp.json()

        avatar_hash = data.get("avatar")
        avatar_url = None
        if avatar_hash:
            avatar_url = f"https://cdn.discordapp.com/avatars/{data['id']}/{avatar_hash}.png"

        return NormalizedIdentity(
            provider="discord",
            provider_subject=str(data["id"]),
            email=data.get("email") if data.get("verified") else None,
            email_verified=bool(data.get("verified")),
            display_name=data.get("global_name") or data.get("username"),
            avatar_url=avatar_url,
        )
