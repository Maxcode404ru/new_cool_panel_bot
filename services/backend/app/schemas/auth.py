from datetime import datetime
from typing import Any

from pydantic import BaseModel


class TelegramAuthorizationUrl(BaseModel):
    authorization_url: str


class TelegramOidcCallback(BaseModel):
    code: str
    state: str


class TelegramWebAppAuth(BaseModel):
    init_data: str
    campaign_label: str | None = None
    terms_accepted: Any = None


class SessionResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: int
    telegram_id: int | None = None
    is_admin: bool
    username: str | None = None
    first_name: str | None = None


class TelegramLoginCodeResponse(BaseModel):
    code: str
    poll_token: str
    expires_at: datetime


class TelegramLoginCodeStatusRequest(BaseModel):
    poll_token: str


class TelegramLoginCodeStatusResponse(BaseModel):
    status: str
    session: SessionResponse | None = None


class TelegramLoginCodeConfirmRequest(BaseModel):
    code: str
    telegram_id: int


class TelegramLoginCodeConfirmResponse(BaseModel):
    status: str
    reason: str | None = None
    ban_reason: str | None = None
    ban_until: datetime | None = None
