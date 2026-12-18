import hmac

from fastapi import Depends, HTTPException, Query, Request, Security, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import AsyncSessionFactory, get_db
from app.models import User
from app.services import telegram_auth, user_service

_api_key_header = APIKeyHeader(name="X-Internal-Key", auto_error=False)
_pitr_key_header = APIKeyHeader(name="X-PITR-Config-Key", auto_error=False)
_bearer = HTTPBearer(auto_error=False)

_MAX_MERGE_REDIRECT_HOPS = 5


async def resolve_session_user(db: AsyncSession, session: dict) -> User | None:
    if session.get("user_id") is not None:
        user = await db.get(User, session["user_id"])
    elif session.get("telegram_id") is not None:
        user = await user_service.get_user_by_telegram_id(db, session["telegram_id"])
    else:
        user = None

    hops = 0
    while user is not None and user.merged_into_user_id is not None and hops < _MAX_MERGE_REDIRECT_HOPS:
        user = await db.get(User, user.merged_into_user_id)
        hops += 1
    return user


async def reject_banned_user(db: AsyncSession, user: User) -> None:
    if await user_service.refresh_ban_state(db, user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="user_banned")


async def require_internal_key(key: str | None = Security(_api_key_header)) -> None:
    if not hmac.compare_digest(key or "", settings.internal_api_key):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")


PITR_CONFIG_KEY_MIN_LENGTH = 32


def pitr_config_key_is_valid(value: str) -> bool:
    return len(value) >= PITR_CONFIG_KEY_MIN_LENGTH and not value.startswith(("change_me", "<"))


async def require_pitr_config_key(key: str | None = Security(_pitr_key_header)) -> None:
    expected = settings.pitr_config_api_key
    if not pitr_config_key_is_valid(expected) or not hmac.compare_digest(key or "", expected):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")


async def get_current_session(creds: HTTPAuthorizationCredentials | None = Security(_bearer)) -> dict:
    if not creds:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    try:
        return telegram_auth.decode_session_token(creds.credentials)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")


async def get_current_user(
    session: dict = Depends(get_current_session), db: AsyncSession = Depends(get_db)
) -> User:
    user = await resolve_session_user(db, session)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user


async def get_optional_current_user(
    creds: HTTPAuthorizationCredentials | None = Security(_bearer), db: AsyncSession = Depends(get_db)
) -> User | None:
    if not creds:
        return None
    try:
        session = telegram_auth.decode_session_token(creds.credentials)
    except ValueError:
        return None
    return await resolve_session_user(db, session)


async def _authorize_admin_request(
    request: Request, session: dict, db: AsyncSession,
) -> dict:
    from app.services import admin_permissions
    from app.services.user.moderation import is_ban_active

    user = await resolve_session_user(db, session)
    if user is not None and getattr(user, "is_banned", False) and is_ban_active(user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="user_banned")
    has_access, permissions, campaign_ids, is_owner = await admin_permissions.admin_access_for_user(db, user)
    if not has_access:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required")
    required = admin_permissions.required_permission(request.method, request.url.path)
    if required is None:
        if not is_owner:
            logger = __import__("logging").getLogger(__name__)
            logger.error(
                "Unmapped admin route denied: method=%s path=%s user=%s",
                request.method, request.url.path, user.id if user else None,
            )
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="admin_permission_required")
    elif not admin_permissions.has_permission(permissions, required):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="admin_permission_required")
    if is_owner:
        return session
    authorized = dict(session)
    authorized["permissions"] = permissions
    authorized["is_owner"] = False
    authorized["admin_campaign_ids"] = campaign_ids
    return authorized


async def require_admin(
    request: Request,
    session: dict = Depends(get_current_session),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await _authorize_admin_request(request, session, db)


async def get_current_session_sse(
    creds: HTTPAuthorizationCredentials | None = Security(_bearer),
    token: str | None = Query(None),
) -> dict:
    raw = creds.credentials if creds else token
    if not raw:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    try:
        return telegram_auth.decode_session_token(raw)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")


async def require_admin_sse(
    request: Request,
    session: dict = Depends(get_current_session_sse),
) -> dict:
    async with AsyncSessionFactory() as db:
        return await _authorize_admin_request(request, session, db)


async def require_internal_or_cabinet_key(
    key: str | None = Security(_api_key_header),
    creds: HTTPAuthorizationCredentials | None = Security(_bearer),
) -> None:
    if key and hmac.compare_digest(key, settings.internal_api_key):
        return
    if creds:
        try:
            telegram_auth.decode_session_token(creds.credentials)
            return
        except ValueError:
            pass
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")


async def get_internal_or_cabinet_session(
    key: str | None = Security(_api_key_header),
    creds: HTTPAuthorizationCredentials | None = Security(_bearer),
) -> dict | None:
    if key and hmac.compare_digest(key, settings.internal_api_key):
        return None
    if creds:
        try:
            return telegram_auth.decode_session_token(creds.credentials)
        except ValueError:
            pass
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")


InternalAuth = Depends(require_internal_key)
PitrConfigAuth = Depends(require_pitr_config_key)
CabinetAuth = Depends(get_current_session)
CurrentUser = Depends(get_current_user)
OptionalCurrentUser = Depends(get_optional_current_user)
AdminAuth = Depends(require_admin)
CabinetAuthSSE = Depends(get_current_session_sse)
AdminAuthSSE = Depends(require_admin_sse)
InternalOrCabinetAuth = Depends(require_internal_or_cabinet_key)
InternalOrCabinetSession = Depends(get_internal_or_cabinet_session)
DB = Depends(get_db)
