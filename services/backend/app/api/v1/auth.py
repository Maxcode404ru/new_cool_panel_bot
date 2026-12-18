import logging
from html import escape

from fastapi import APIRouter, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, OptionalCurrentUser, reject_banned_user
from app.api.v1.external_auth import LinkResult, resolve_canonical
from app.models import ExternalLogin, User
from app.schemas.auth import (
    SessionResponse,
    TelegramAuthorizationUrl,
    TelegramLoginCodeResponse,
    TelegramLoginCodeStatusRequest,
    TelegramLoginCodeStatusResponse,
    TelegramOidcCallback,
    TelegramWebAppAuth,
)
from app.schemas.user import UserCreate
from app.services import account_merge, admin_permissions, branding, campaigns, telegram_auth, telegram_login_code, telegram_oidc, telegram_webapp, user_service
from app.services import terms_consent
from app.services.client_address import client_ip as resolve_client_ip
from app.services.telegram_notify import send_to_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

_PROVIDER = "telegram"


@router.get("/telegram/login", response_model=TelegramAuthorizationUrl)
async def telegram_login(
    trust_device: bool = False,
    mode: str = Query("login", pattern="^(login|link)$"),
    campaign_label: str | None = Query(default=None, max_length=128),
    return_path: str | None = None,
    terms_accepted: str | None = Query(default=None),
    db: AsyncSession = DB,
    current_user: User | None = OptionalCurrentUser,
) -> TelegramAuthorizationUrl:
    if mode == "login":
        terms_consent.require_query_consent(terms_accepted)
    initiator_user_id = None
    if mode == "link":
        if current_user is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
        await reject_banned_user(db, current_user)
        initiator_user_id = current_user.id

    campaign_id = await campaigns.resolve_campaign_id(db, campaign_label) if mode == "login" else None

    try:
        url = await telegram_oidc.build_authorization_url(
            db,
            trust_device,
            mode=mode,
            initiator_user_id=initiator_user_id,
            campaign_id=campaign_id,
            return_path=return_path,
            terms_accepted=mode == "login",
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    return TelegramAuthorizationUrl(authorization_url=url)


def _extract_telegram_id(claims: dict) -> int | None:
    raw = claims.get("id")
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


@router.post("/telegram/callback")
async def telegram_callback(body: TelegramOidcCallback, db: AsyncSession = DB):
    try:
        claims, trust_device, mode, initiator_user_id, campaign_id, terms_accepted = await telegram_oidc.exchange_code(
            db, body.code, body.state
        )
    except telegram_oidc.ProviderUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc))

    logger.info("Telegram OIDC callback: mode=%s, numeric id present=%s", mode, _extract_telegram_id(claims) is not None)

    if mode == "link":
        if initiator_user_id is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="link_state_missing_initiator")
        return await _handle_telegram_link(db, claims, initiator_user_id)
    return await _handle_telegram_login(db, claims, trust_device, campaign_id, terms_accepted)


async def _handle_telegram_link(db: AsyncSession, claims: dict, initiator_user_id: int) -> LinkResult:
    initiator = await db.get(User, initiator_user_id)
    if initiator is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="initiator_not_found")
    initiator = await resolve_canonical(db, initiator)
    await reject_banned_user(db, initiator)

    provider_subject = str(claims["sub"])
    telegram_id = _extract_telegram_id(claims)

    existing_owner = await user_service.get_user_by_external_login(db, _PROVIDER, provider_subject)
    if existing_owner is None and telegram_id is not None:
        existing_owner = await user_service.get_user_by_telegram_id(db, telegram_id)

    if existing_owner is None:
        if initiator.telegram_id is not None and initiator.telegram_id != telegram_id:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="provider_already_connected")
        already = await db.execute(
            select(ExternalLogin).where(ExternalLogin.user_id == initiator.id, ExternalLogin.provider == _PROVIDER)
        )
        if already.scalar_one_or_none() is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="provider_already_connected")
        await user_service.link_external_login(db, initiator, _PROVIDER, provider_subject)
        if initiator.telegram_id is None and telegram_id is not None:
            initiator.telegram_id = telegram_id
            await db.commit()
        return LinkResult(result="linked")

    existing_owner = await resolve_canonical(db, existing_owner)
    if existing_owner.id == initiator.id:
        return LinkResult(result="already_connected")
    await reject_banned_user(db, existing_owner)

    conflict = await account_merge.check_merge_conflicts(
        db, initiator, existing_owner, requested_provider=_PROVIDER
    )
    if conflict is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=conflict.code)

    challenge_token = await account_merge.create_merge_challenge(db, initiator, existing_owner, _PROVIDER)
    return LinkResult(result="merge_confirmation_required", challenge_token=challenge_token)


async def _handle_telegram_login(
    db: AsyncSession,
    claims: dict,
    trust_device: bool,
    campaign_id: int | None = None,
    terms_accepted: bool = False,
) -> SessionResponse:
    if not terms_accepted:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="terms_required")
    provider_subject = str(claims["sub"])
    username = claims.get("preferred_username")
    telegram_id = _extract_telegram_id(claims)
    photo_url = claims.get("picture")

    user = await user_service.get_user_by_external_login(db, _PROVIDER, provider_subject)

    if user:
        if user_service.apply_telegram_profile_fields(
            user, username=username, first_name=claims.get("given_name") or claims.get("name"),
            last_name=claims.get("family_name") or None, photo_url=photo_url,
        ):
            await db.commit()
            await db.refresh(user)

    if not user and telegram_id is not None:
        user = await user_service.get_user_by_telegram_id(db, telegram_id)
        if user:
            if user_service.apply_telegram_profile_fields(
                user, username=username, first_name=claims.get("given_name") or claims.get("name"),
                last_name=claims.get("family_name") or None, photo_url=photo_url,
            ):
                await db.commit()
                await db.refresh(user)
            await user_service.link_external_login(db, user, _PROVIDER, provider_subject)
            brand_name = escape(await branding.get_project_brand_name(db))
            await db.commit()
            if not user.is_banned:
                await send_to_user(
                    user.telegram_id,
                    "🔐 <b>Вход в веб-кабинет</b>\n\nК вашему аккаунту только что впервые "
                    f"привязан вход через веб-кабинет {brand_name}. Если это были не вы — "
                    "обратитесь в поддержку.",
                )
        else:
            first_name = claims.get("given_name") or claims.get("name")
            last_name = claims.get("family_name") or None
            user, _ = await user_service.get_or_create_user(
                db,
                UserCreate(
                    telegram_id=telegram_id,
                    username=username,
                    first_name=first_name,
                    last_name=last_name,
                ),
                campaign_id=campaign_id,
            )
            if user_service.apply_telegram_profile_fields(
                user, username=None, first_name=None, last_name=None, photo_url=photo_url,
            ):
                await db.commit()
                await db.refresh(user)
            await user_service.link_external_login(db, user, _PROVIDER, provider_subject)

    if not user:
        logger.warning("Telegram OIDC login rejected: no linked subject and no numeric Telegram id in claims")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="unknown_user: сначала напишите боту /start, затем повторите вход",
        )

    if await user_service.refresh_ban_state(db, user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=user_service.ban_detail(user))

    if terms_consent.record_terms_accepted(user):
        await db.commit()
        await db.refresh(user)

    is_admin, permissions = await admin_permissions.admin_session_access(db, user)
    expire_hours = telegram_auth.session_expire_hours(trust_device)
    token = telegram_auth.create_session_token(user.id, user.telegram_id, permissions, expire_hours=expire_hours)

    return SessionResponse(
        access_token=token,
        user_id=user.id,
        telegram_id=user.telegram_id,
        is_admin=is_admin,
        username=user.username,
        first_name=user.first_name,
    )


@router.post("/telegram/webapp", response_model=SessionResponse)
async def telegram_webapp_auth(body: TelegramWebAppAuth, db: AsyncSession = DB):
    terms_consent.require_json_consent(body.terms_accepted)
    try:
        webapp_user = telegram_webapp.validate_init_data(body.init_data)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc))

    user, _ = await user_service.get_or_create_user(
        db,
        UserCreate(
            telegram_id=webapp_user["id"],
            username=webapp_user.get("username"),
            first_name=webapp_user.get("first_name"),
            last_name=webapp_user.get("last_name"),
            campaign_label=body.campaign_label,
        ),
    )
    if user_service.apply_telegram_profile_fields(
        user, username=None, first_name=None, last_name=None, photo_url=webapp_user.get("photo_url"),
    ):
        await db.commit()
        await db.refresh(user)

    if await user_service.refresh_ban_state(db, user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=user_service.ban_detail(user))

    if terms_consent.record_terms_accepted(user):
        await db.commit()
        await db.refresh(user)

    is_admin, permissions = await admin_permissions.admin_session_access(db, user)
    expire_hours = telegram_auth.session_expire_hours(trust_device=False)
    token = telegram_auth.create_session_token(
        user.id,
        user.telegram_id,
        permissions,
        expire_hours=expire_hours,
        client_context=telegram_auth.TELEGRAM_MINI_APP_CONTEXT,
    )

    return SessionResponse(
        access_token=token,
        user_id=user.id,
        telegram_id=user.telegram_id,
        is_admin=is_admin,
        username=user.username,
        first_name=user.first_name,
    )


@router.post("/telegram/login-code", response_model=TelegramLoginCodeResponse)
async def create_telegram_login_code(
    request: Request,
    campaign_label: str | None = Query(default=None, max_length=128),
    terms_accepted: str | None = Query(default=None),
    db: AsyncSession = DB,
) -> TelegramLoginCodeResponse:
    terms_consent.require_query_consent(terms_accepted)
    client_address = resolve_client_ip(request)
    if not await telegram_login_code.check_rate_limit(db, client_address):
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="rate_limited")

    campaign_id = await campaigns.resolve_campaign_id(db, campaign_label)
    code, poll_token, expires_at = await telegram_login_code.create_login_code(
        db, campaign_id=campaign_id, terms_accepted=True
    )
    return TelegramLoginCodeResponse(code=code, poll_token=poll_token, expires_at=expires_at)


@router.post("/telegram/login-code/status", response_model=TelegramLoginCodeStatusResponse)
async def telegram_login_code_status(
    body: TelegramLoginCodeStatusRequest, db: AsyncSession = DB
) -> TelegramLoginCodeStatusResponse:
    status_value, user_id = await telegram_login_code.poll_login_code(db, body.poll_token)
    if status_value != "confirmed":
        return TelegramLoginCodeStatusResponse(status=status_value)

    user = await db.get(User, user_id) if user_id is not None else None
    if user is None or user.is_banned:
        return TelegramLoginCodeStatusResponse(status="expired")

    is_admin, permissions = await admin_permissions.admin_session_access(db, user)
    expire_hours = telegram_auth.session_expire_hours(trust_device=False)
    token = telegram_auth.create_session_token(user.id, user.telegram_id, permissions, expire_hours=expire_hours)

    session = SessionResponse(
        access_token=token,
        user_id=user.id,
        telegram_id=user.telegram_id,
        is_admin=is_admin,
        username=user.username,
        first_name=user.first_name,
    )
    return TelegramLoginCodeStatusResponse(status="confirmed", session=session)
