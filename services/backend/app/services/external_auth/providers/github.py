from typing import ClassVar
from urllib.parse import urlencode

import httpx

from app.services.external_auth.providers import NormalizedIdentity, ProviderConfig

_AUTH_ENDPOINT = "https://github.com/login/oauth/authorize"
_TOKEN_ENDPOINT = "https://github.com/login/oauth/access_token"
_USER_ENDPOINT = "https://api.github.com/user"
_EMAILS_ENDPOINT = "https://api.github.com/user/emails"
_SCOPE = "read:user user:email"


class GitHubProvider:
    name: ClassVar[str] = "github"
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
        payload = {
            "client_id": config.client_id,
            "client_secret": config.client_secret,
            "code": code,
            "redirect_uri": redirect_uri,
        }
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(
                _TOKEN_ENDPOINT,
                data=payload,
                headers={"Accept": "application/json"},
            )
        if response.status_code != 200:
            raise ValueError(f"GitHub token exchange failed: {response.status_code}")
        data = response.json()
        if not data.get("access_token"):
            raise ValueError("GitHub token response has no access_token")
        return data

    async def fetch_identity(
        self, token_response: dict, config: ProviderConfig, expected_nonce: str | None = None
    ) -> NormalizedIdentity:
        access_token = token_response.get("access_token")
        if not access_token:
            raise ValueError("GitHub token response has no access_token")
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {access_token}",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        async with httpx.AsyncClient(timeout=15) as client:
            user_response = await client.get(_USER_ENDPOINT, headers=headers)
            if user_response.status_code != 200:
                raise ValueError(f"GitHub user request failed: {user_response.status_code}")
            data = user_response.json()

            email = data.get("email")
            email_verified = bool(email)
            if not email:
                emails_response = await client.get(_EMAILS_ENDPOINT, headers=headers)
                if emails_response.status_code == 200:
                    emails = emails_response.json()
                    verified = next(
                        (item for item in emails if item.get("primary") and item.get("verified") and item.get("email")),
                        next((item for item in emails if item.get("verified") and item.get("email")), None),
                    )
                    if verified:
                        email = verified["email"]
                        email_verified = True

        if data.get("id") is None:
            raise ValueError("GitHub user response has no id")
        return NormalizedIdentity(
            provider="github",
            provider_subject=str(data["id"]),
            email=email if email_verified else None,
            email_verified=email_verified,
            display_name=data.get("name") or data.get("login"),
            avatar_url=data.get("avatar_url"),
        )
