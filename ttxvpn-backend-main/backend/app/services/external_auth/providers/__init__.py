from dataclasses import dataclass
from typing import ClassVar, Protocol

PROVIDER_NAMES: tuple[str, ...] = ("telegram", "google", "yandex", "discord", "github")

PROVEN_LEGACY_EQUIVALENCE_PROVIDERS: frozenset[str] = frozenset()


@dataclass(frozen=True)
class NormalizedIdentity:
    provider: str
    provider_subject: str
    email: str | None = None
    email_verified: bool = False
    display_name: str | None = None
    avatar_url: str | None = None


class ProviderConfig(Protocol):
    source: str
    client_id: str | None
    client_secret: str | None


class ExternalAuthProvider(Protocol):
    name: ClassVar[str]
    required_credential_fields: ClassVar[tuple[str, ...]]

    def is_configured(self, config: ProviderConfig) -> bool: ...

    async def build_authorization_url(
        self, state: str, pkce_challenge: str | None, nonce: str | None, redirect_uri: str, config: ProviderConfig
    ) -> str: ...

    async def exchange_code(
        self, code: str, pkce_verifier: str | None, redirect_uri: str, config: ProviderConfig
    ) -> dict: ...

    async def fetch_identity(
        self, token_response: dict, config: ProviderConfig, expected_nonce: str | None = None
    ) -> NormalizedIdentity: ...
