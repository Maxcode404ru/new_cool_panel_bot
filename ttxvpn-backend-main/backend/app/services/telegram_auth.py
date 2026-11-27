import logging
from datetime import datetime, timedelta, timezone
from functools import lru_cache

import jwt

from app.config import is_placeholder

logger = logging.getLogger(__name__)

_JWT_ALGORITHM = "HS256"
JWT_SECRET_MIN_LENGTH = 32

TRUST_DEVICE_EXPIRE_HOURS = 24 * 30
NO_TRUST_EXPIRE_HOURS = 24
TELEGRAM_MINI_APP_CONTEXT = "telegram_mini_app"


def jwt_secret_is_valid(value: str) -> bool:
    return (
        len(value) >= JWT_SECRET_MIN_LENGTH
        and not value.startswith("change_me")
        and not is_placeholder(value)
    )


def session_expire_hours(trust_device: bool) -> int:
    return TRUST_DEVICE_EXPIRE_HOURS if trust_device else NO_TRUST_EXPIRE_HOURS


@lru_cache(maxsize=4)
def parse_owner_id(raw: str) -> int | None:
    owner_id = raw.strip()
    if not owner_id:
        return None
    try:
        return int(owner_id)
    except ValueError:
        logger.error(
            "OWNER_ID is set to %r, which is not a Telegram ID — admin access "
            "is disabled until it is corrected in .env",
            raw,
        )
        return None


def is_admin_telegram_id(telegram_id: int | None) -> bool:
    from app.config import settings

    owner_id = parse_owner_id(settings.owner_id)
    return owner_id is not None and telegram_id == owner_id


def create_session_token(
    user_id: int,
    telegram_id: int | None,
    permissions: list[str],
    expire_hours: int | None = None,
    *,
    client_context: str | None = None,
) -> str:
    from app.config import settings

    hours = expire_hours if expire_hours is not None else settings.jwt_expire_hours
    expire = datetime.now(timezone.utc) + timedelta(hours=hours)
    payload = {
        "sub": str(user_id), "user_id": user_id, "telegram_id": telegram_id,
        "permissions": permissions, "exp": expire,
    }
    if client_context is not None:
        if client_context != TELEGRAM_MINI_APP_CONTEXT:
            raise ValueError("unsupported client context")
        payload["client_context"] = client_context
    return jwt.encode(payload, settings.jwt_secret, algorithm=_JWT_ALGORITHM)


def decode_session_token(token: str) -> dict:
    from app.config import settings

    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[_JWT_ALGORITHM])
    except jwt.PyJWTError as exc:
        raise ValueError("invalid or expired token") from exc
    if "permissions" in payload:
        permissions = payload["permissions"]
    else:
        permissions = ["*"] if payload.get("is_admin") else []
    if "user_id" in payload:
        session = {
            "user_id": payload["user_id"],
            "telegram_id": payload.get("telegram_id"),
            "permissions": permissions,
        }
    else:
        session = {"user_id": None, "telegram_id": int(payload["sub"]), "permissions": permissions}
    if payload.get("client_context") == TELEGRAM_MINI_APP_CONTEXT:
        session["client_context"] = TELEGRAM_MINI_APP_CONTEXT
    return session
