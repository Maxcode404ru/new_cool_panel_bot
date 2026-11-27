from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuthProviderSetting, ExternalLogin
from app.services.secret_encryption import SecretCategory, decrypt_secret


@dataclass
class ProviderConfig:
    provider: str
    source: str
    client_id: str | None
    client_secret: str | None
    enabled: bool


async def get_effective_provider_config(db: AsyncSession, provider: str) -> ProviderConfig:
    from app.config import settings

    env_client_id = getattr(settings, f"{provider}_client_id", "") or None
    env_client_secret = getattr(settings, f"{provider}_client_secret", "") or None
    row = await db.get(AuthProviderSetting, provider)

    if row is not None and row.client_id and row.client_secret_encrypted:
        secret = decrypt_secret(row.client_secret_encrypted, SecretCategory.AUTH)
        return ProviderConfig(provider=provider, source="database", client_id=row.client_id, client_secret=secret, enabled=row.enabled)

    if env_client_id and env_client_secret:
        enabled = row.enabled if row is not None else True
        return ProviderConfig(
            provider=provider, source="env", client_id=env_client_id,
            client_secret=env_client_secret, enabled=enabled,
        )

    if env_client_id or env_client_secret:
        return ProviderConfig(
            provider=provider, source="unconfigured", client_id=None, client_secret=None,
            enabled=row.enabled if row is not None else False,
        )

    return ProviderConfig(
        provider=provider, source="unconfigured", client_id=None, client_secret=None,
        enabled=row.enabled if row is not None else False,
    )


async def sole_login_users_count(db: AsyncSession, provider: str) -> int:
    from app.models import User

    result = await db.execute(
        select(ExternalLogin.user_id).where(ExternalLogin.provider == provider)
    )
    candidate_user_ids = [row[0] for row in result.all()]
    if not candidate_user_ids:
        return 0

    other_logins = await db.execute(
        select(ExternalLogin.user_id, ExternalLogin.provider).where(
            ExternalLogin.user_id.in_(candidate_user_ids), ExternalLogin.provider != provider
        )
    )
    users_with_other_login = {row[0] for row in other_logins.all()}

    telegram_ids = await db.execute(
        select(User.id).where(User.id.in_(candidate_user_ids), User.telegram_id.isnot(None))
    )
    users_with_telegram_id = {row[0] for row in telegram_ids.all()}

    sole = {
        uid for uid in candidate_user_ids
        if uid not in users_with_other_login and uid not in users_with_telegram_id
    }
    return len(sole)
