import logging
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.deps import DB, AdminAuth
from app.models import AuthProviderAuditLog, AuthProviderSetting
from app.services.external_auth.config import get_effective_provider_config, sole_login_users_count
from app.services.secret_encryption import (
    EncryptionKeyMissing,
    SecretCategory,
    SecretDecryptionError,
    encrypt_secret,
)

router = APIRouter(prefix="/admin/auth-providers", tags=["admin-external-auth"])
logger = logging.getLogger(__name__)

_DB_MANAGEABLE_PROVIDERS = ("google", "yandex", "discord", "github")
_ENCRYPTION_STATUS_ERRORS = {
    "auth_provider_encryption_key_missing": "encryption_key_missing",
    "auth_provider_encryption_key_invalid": "encryption_key_invalid",
    "secret_key_auth_missing": "encryption_key_missing",
    "secret_key_auth_invalid": "encryption_key_invalid",
}


class AdminProviderOut(BaseModel):
    provider: str
    source: str
    enabled: bool
    client_id: str | None
    client_secret_configured: bool
    sole_login_users_count: int
    status: str
    status_error: str | None


class AdminProviderUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    enabled: bool | None = None
    client_id: str | None = Field(default=None, max_length=256)
    client_secret: str | None = Field(default=None, max_length=4096)
    confirm: bool = False


def _provider_configuration_error(
    provider: str, exc: EncryptionKeyMissing | SecretDecryptionError
) -> HTTPException:
    logger.error(
        "Cannot use database credentials for external auth provider %s (%s). "
        "Set the matching APP_ENCRYPTION_KEY_AUTH and restart the backend.",
        provider,
        exc.code,
    )
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=f"configuration_error: {exc.code}",
    )


async def _get_provider_config_or_http_error(db: AsyncSession, provider: str):
    try:
        return await get_effective_provider_config(db, provider)
    except (EncryptionKeyMissing, SecretDecryptionError) as exc:
        raise _provider_configuration_error(provider, exc) from exc


def _provider_status(
    provider: str,
    config,
    row: AuthProviderSetting | None,
    error: EncryptionKeyMissing | SecretDecryptionError | None = None,
) -> tuple[str, str | None]:
    if error is not None:
        return "error", _ENCRYPTION_STATUS_ERRORS.get(error.code, "encryption_key_invalid")

    from app.config import settings

    env_client_id = getattr(settings, f"{provider}_client_id", "") or ""
    env_client_secret = getattr(settings, f"{provider}_client_secret", "") or ""
    if bool(env_client_id) != bool(env_client_secret):
        return "error", "provider_credentials_invalid"

    if row is not None and bool(row.client_id) != bool(row.client_secret_encrypted):
        return "error", "provider_credentials_invalid"

    if config is None or not config.enabled or config.source == "unconfigured":
        return "inactive", None
    if config.client_id and config.client_secret:
        return "active", None
    return "error", "provider_unavailable"


async def _read_provider_for_admin(
    db: AsyncSession, provider: str
) -> tuple[AuthProviderSetting | None, object | None, EncryptionKeyMissing | SecretDecryptionError | None]:
    row = await db.get(AuthProviderSetting, provider)
    try:
        config = await get_effective_provider_config(db, provider)
    except (EncryptionKeyMissing, SecretDecryptionError) as exc:
        logger.error("Cannot read external auth provider %s configuration: %s", provider, exc)
        return row, None, exc
    except Exception as exc:
        logger.error("Cannot read external auth provider %s configuration: %s", provider, exc)
        return row, None, SecretDecryptionError(
            code="auth_provider_encryption_key_invalid",
        )
    return row, config, None


@router.get("", response_model=list[AdminProviderOut])
async def list_admin_providers(db: AsyncSession = DB, session: dict = AdminAuth) -> list[AdminProviderOut]:
    out = []
    for provider in _DB_MANAGEABLE_PROVIDERS:
        row, config, config_error = await _read_provider_for_admin(db, provider)
        provider_status, status_error = _provider_status(provider, config, row, config_error)
        count = await sole_login_users_count(db, provider)
        client_id = config.client_id if config is not None else row.client_id if row is not None else None
        secret_configured = bool(
            config.client_secret if config is not None else row.client_secret_encrypted if row is not None else None
        )
        out.append(AdminProviderOut(
            provider=provider,
            source=config.source if config is not None else "database" if row and row.client_secret_encrypted else "unconfigured",
            enabled=config.enabled if config is not None else row.enabled if row is not None else False,
            client_id=client_id,
            client_secret_configured=secret_configured,
            sole_login_users_count=count,
            status=provider_status,
            status_error=status_error,
        ))
    return out


@router.patch("/{provider}", response_model=AdminProviderOut)
async def update_admin_provider(
    provider: str, body: AdminProviderUpdate, db: AsyncSession = DB, session: dict = AdminAuth
) -> AdminProviderOut:
    if provider not in _DB_MANAGEABLE_PROVIDERS:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="unknown_provider")

    row = await db.get(AuthProviderSetting, provider)
    config = None
    if "client_secret" not in body.model_fields_set:
        config = await _get_provider_config_or_http_error(db, provider)
    else:
        try:
            config = await get_effective_provider_config(db, provider)
        except SecretDecryptionError:
            config = None
        except EncryptionKeyMissing:
            config = None
    if row is None:
        row = AuthProviderSetting(provider=provider, enabled=False)
        db.add(row)
        await db.flush()

    config_source = (
        config.source
        if config is not None
        else "database" if row.client_secret_encrypted else "unconfigured"
    )

    actor = await deps.resolve_session_user(db, session)
    enabled_old = row.enabled
    client_id_changed = False
    secret_changed = False

    if body.enabled is False and enabled_old is True and not body.confirm:
        stranded = await sole_login_users_count(db, provider)
        if stranded > 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "sole_login_lockout_confirmation_required", "sole_login_users_count": stranded},
            )

    if "client_id" in body.model_fields_set:
        client_id_changed = body.client_id != row.client_id
        row.client_id = body.client_id.strip() if body.client_id else None

    if "client_secret" in body.model_fields_set:
        try:
            row.client_secret_encrypted = (
                encrypt_secret(body.client_secret, SecretCategory.AUTH)
                if body.client_secret else None
            )
        except EncryptionKeyMissing as exc:
            await db.rollback()
            raise _provider_configuration_error(provider, exc) from exc
        secret_changed = bool(body.client_secret)
        row.configured_at = datetime.now(timezone.utc) if body.client_secret else None

    if body.enabled is not None:
        row.enabled = body.enabled

    row.updated_by_user_id = actor.id if actor else None

    db.add(AuthProviderAuditLog(
        provider=provider, actor_user_id=actor.id if actor else None,
        enabled_old=enabled_old, enabled_new=row.enabled, source=config_source,
        client_id_changed=client_id_changed, secret_changed=secret_changed,
    ))
    await db.commit()

    new_config = await _get_provider_config_or_http_error(db, provider)
    new_count = await sole_login_users_count(db, provider)
    provider_status, status_error = _provider_status(provider, new_config, row)
    return AdminProviderOut(
        provider=provider, source=new_config.source, enabled=new_config.enabled,
        client_id=new_config.client_id, client_secret_configured=bool(new_config.client_secret),
        sole_login_users_count=new_count,
        status=provider_status,
        status_error=status_error,
    )
