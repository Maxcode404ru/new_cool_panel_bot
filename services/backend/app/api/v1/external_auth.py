import logging
import secrets

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, OptionalCurrentUser, reject_banned_user
from app.api.exceptions import ExpectedHTTPException
from app.models import ExternalLogin, LegacyProviderIdentity, User
from app.schemas.auth import SessionResponse
from app.services import admin_permissions, account_merge, campaigns, telegram_auth, user_service
from app.services import terms_consent
from app.services.external_auth import state as auth_state
from app.services.external_auth.config import get_effective_provider_config
from app.services.external_auth.providers import PROVEN_LEGACY_EQUIVALENCE_PROVIDERS, PROVIDER_NAMES
from app.services.external_auth.redirects import provider_callback_url
from app.services.external_auth.providers.discord import DiscordProvider
from app.services.external_auth.providers.github import GitHubProvider
from app.services.external_auth.providers.google import GoogleProvider
from app.services.external_auth.providers.yandex import YandexProvider
from app.services.secret_encryption import EncryptionKeyMissing

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["external-auth"])

_ADAPTERS = {
    "google": GoogleProvider(),
    "yandex": YandexProvider(),
    "discord": DiscordProvider(),
    "github": GitHubProvider(),
}

_MAX_MERGE_REDIRECT_HOPS = 5


async def resolve_canonical(db: AsyncSession, user: User) -> User:
    hops = 0
    while user.merged_into_user_id is not None and hops < _MAX_MERGE_REDIRECT_HOPS:
        next_user = await db.get(User, user.merged_into_user_id)
        if next_user is None:
            break
        user = next_user
        hops += 1
    return user


def _redirect_uri(provider: str) -> str:
    try:
        return provider_callback_url(provider)
    except RuntimeError as exc:
        logger.error("OAuth redirect configuration is invalid: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="provider_unavailable",
        ) from exc


class AuthorizationUrlResponse(BaseModel):
    authorization_url: str


class ProviderStatus(BaseModel):
    provider: str
    enabled: bool
    available: bool


class ExternalAuthCallbackBody(BaseModel):
    code: str
    state: str


class LinkResult(BaseModel):
    result: str
    challenge_token: str | None = None


@router.get("/providers", response_model=list[ProviderStatus])
async def list_providers(db: AsyncSession = DB) -> list[ProviderStatus]:
    result = []
    for provider in PROVIDER_NAMES:
        try:
            config = await get_effective_provider_config(db, provider)
        except EncryptionKeyMissing as exc:
            logger.error("External auth provider %s is unavailable: %s", provider, exc)
            result.append(ProviderStatus(provider=provider, enabled=False, available=False))
            continue
        except Exception as exc:
            logger.error("External auth provider %s configuration could not be read: %s", provider, exc)
            result.append(ProviderStatus(provider=provider, enabled=False, available=False))
            continue
        if provider == "telegram":
            configured = bool(config.client_id and config.client_secret)
            result.append(ProviderStatus(
                provider=provider,
                enabled=config.enabled,
                available=config.enabled and configured,
            ))
            continue
        adapter = _ADAPTERS[provider]
        result.append(ProviderStatus(
            provider=provider, enabled=config.enabled,
            available=config.enabled and adapter.is_configured(config),
        ))
    return result


@router.get("/{provider}/login", response_model=AuthorizationUrlResponse)
async def external_login(
    provider: str,
    mode: str = Query("login", pattern="^(login|link)$"),
    trust_device: bool = False,
    campaign_label: str | None = Query(default=None, max_length=128),
    return_path: str | None = None,
    terms_accepted: str | None = Query(default=None),
    db: AsyncSession = DB,
    current_user: User | None = OptionalCurrentUser,
) -> AuthorizationUrlResponse:
    from app.config import settings

    adapter = _ADAPTERS.get(provider)
    if adapter is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="unknown_provider")
    if mode == "login":
        terms_consent.require_query_consent(terms_accepted)

    try:
        config = await get_effective_provider_config(db, provider)
    except EncryptionKeyMissing as exc:
        logger.error("External auth provider %s configuration could not be read: %s", provider, exc)
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="provider_unavailable") from exc
    except Exception as exc:
        logger.error("External auth provider %s configuration could not be read: %s", provider, exc)
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="provider_unavailable") from exc
    if not config.enabled:
        raise ExpectedHTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="provider_unavailable"
        )
    if not adapter.is_configured(config):
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="provider_unavailable")
    redirect_uri = _redirect_uri(provider)

    initiator_user_id = None
    if mode == "link":
        if current_user is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
        await reject_banned_user(db, current_user)
        initiator_user_id = current_user.id

    campaign_id = await campaigns.resolve_campaign_id(db, campaign_label) if mode == "login" else None

    pkce_verifier, pkce_challenge = auth_state.generate_pkce_pair()
    nonce = secrets.token_urlsafe(16) if provider == "google" else None
    raw_state = await auth_state.create_state(
        db, provider=provider, mode=mode, ttl_seconds=settings.telegram_oidc_state_ttl_seconds,
        pkce_verifier=pkce_verifier, nonce=nonce, initiator_user_id=initiator_user_id,
        campaign_id=campaign_id,
        trust_device=trust_device, return_path=return_path,
        terms_accepted=mode == "login",
    )
    url = await adapter.build_authorization_url(raw_state, pkce_challenge, nonce, redirect_uri, config)
    return AuthorizationUrlResponse(authorization_url=url)


@router.post("/{provider}/callback")
async def external_callback(provider: str, body: ExternalAuthCallbackBody, db: AsyncSession = DB):
    adapter = _ADAPTERS.get(provider)
    if adapter is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="unknown_provider")

    try:
        config = await get_effective_provider_config(db, provider)
    except EncryptionKeyMissing as exc:
        logger.error("External auth provider %s configuration could not be read: %s", provider, exc)
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="provider_unavailable") from exc
    except Exception as exc:
        logger.error("External auth provider %s configuration could not be read: %s", provider, exc)
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="provider_unavailable") from exc
    if not config.enabled:
        raise ExpectedHTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="provider_unavailable"
        )
    if not adapter.is_configured(config):
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="provider_unavailable")
    redirect_uri = _redirect_uri(provider)

    state_row = await auth_state.consume_state(db, body.state, provider)
    if state_row is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid_or_expired_state")
    if state_row.mode != "link" and not state_row.terms_accepted:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="terms_required")

    try:
        token_response = await adapter.exchange_code(body.code, state_row.pkce_verifier, redirect_uri, config)
        identity = await adapter.fetch_identity(token_response, config, expected_nonce=state_row.nonce)
    except ValueError as exc:
        logger.warning("external auth (%s) callback failed: %s", provider, exc)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="provider_exchange_failed")

    if state_row.mode == "link":
        return await _handle_link(db, provider, identity, state_row)
    return await _handle_login(
        db, provider, identity, campaign_id=state_row.campaign_id, terms_accepted=state_row.terms_accepted
    )


async def _handle_login(
    db: AsyncSession,
    provider: str,
    identity,
    *,
    campaign_id: int | None = None,
    terms_accepted: bool = False,
) -> SessionResponse:
    if not terms_accepted:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="terms_required")
    user = await user_service.get_user_by_external_login(db, provider, identity.provider_subject)
    existing_external_login = user is not None

    if user is None:
        legacy_result = await db.execute(
            select(LegacyProviderIdentity).where(
                LegacyProviderIdentity.provider == provider,
                LegacyProviderIdentity.legacy_subject == identity.provider_subject,
            )
        )
        legacy_row = legacy_result.scalar_one_or_none()

        if legacy_row is not None and provider not in PROVEN_LEGACY_EQUIVALENCE_PROVIDERS:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="potential_legacy_identity_support_required",
            )

        if legacy_row is not None:
            bound_user = await db.get(User, legacy_row.user_id)
            if bound_user is None:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="legacy_identity_user_missing")
            user = bound_user
            await user_service.link_external_login(
                db, user, provider, identity.provider_subject,
                email=identity.email, email_verified=identity.email_verified,
                display_name=identity.display_name, avatar_url=identity.avatar_url,
            )
        else:
            user = await user_service.create_user_from_external_identity(
                db, identity, campaign_id=campaign_id
            )

    user = await resolve_canonical(db, user)

    if user.is_banned:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account banned")

    if existing_external_login:
        await user_service.refresh_external_login(
            db,
            provider,
            identity.provider_subject,
            email=identity.email,
            email_verified=identity.email_verified,
            display_name=identity.display_name,
            avatar_url=identity.avatar_url,
        )

    if terms_consent.record_terms_accepted(user):
        await db.commit()
        await db.refresh(user)

    is_admin, permissions = await admin_permissions.admin_session_access(db, user)
    token = telegram_auth.create_session_token(user.id, user.telegram_id, permissions)

    return SessionResponse(
        access_token=token, user_id=user.id, telegram_id=user.telegram_id,
        is_admin=is_admin, username=user.username, first_name=user.first_name,
    )


async def _handle_link(db: AsyncSession, provider: str, identity, state_row) -> LinkResult:
    if state_row.initiator_user_id is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="link_state_missing_initiator")

    initiator = await db.get(User, state_row.initiator_user_id)
    if initiator is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="initiator_not_found")
    initiator = await resolve_canonical(db, initiator)
    await reject_banned_user(db, initiator)

    existing_owner = await user_service.get_user_by_external_login(db, provider, identity.provider_subject)

    if existing_owner is None:
        already = await db.execute(
            select(ExternalLogin).where(ExternalLogin.user_id == initiator.id, ExternalLogin.provider == provider)
        )
        if already.scalar_one_or_none() is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="provider_already_connected")
        await user_service.link_external_login(
            db, initiator, provider, identity.provider_subject,
            email=identity.email, email_verified=identity.email_verified,
            display_name=identity.display_name, avatar_url=identity.avatar_url,
        )
        return LinkResult(result="linked")

    existing_owner = await resolve_canonical(db, existing_owner)
    if existing_owner.id == initiator.id:
        return LinkResult(result="already_connected")
    await reject_banned_user(db, existing_owner)

    conflict = await account_merge.check_merge_conflicts(
        db, initiator, existing_owner, requested_provider=provider
    )
    if conflict is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=conflict.code)

    challenge_token = await account_merge.create_merge_challenge(db, initiator, existing_owner, provider)
    return LinkResult(result="merge_confirmation_required", challenge_token=challenge_token)
