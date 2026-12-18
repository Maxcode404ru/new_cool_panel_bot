from datetime import datetime, timezone

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, InternalAuth
from app.api.v1.users_common import bot_user_read
from app.schemas.user import UserCreate, UserRead
from app.services import user_service
from app.services.bot_runtime_settings import get_bot_runtime_settings

router = APIRouter(prefix="/internal/bot", tags=["internal-bot"])


class BotRuntimeSettingsOut(BaseModel):
    stars_min_amount: int
    heartbeat_interval_seconds: int


@router.get("/settings", response_model=BotRuntimeSettingsOut, dependencies=[InternalAuth])
async def get_internal_bot_settings(db: AsyncSession = DB) -> BotRuntimeSettingsOut:
    snapshot = await get_bot_runtime_settings(db)
    return BotRuntimeSettingsOut(
        stars_min_amount=snapshot.stars_min_amount,
        heartbeat_interval_seconds=snapshot.heartbeat_interval_seconds,
    )


class BotTermsStatusOut(BaseModel):
    user_exists: bool
    terms_accepted: bool
    language_code: str | None


@router.get("/terms/{telegram_id}", response_model=BotTermsStatusOut, dependencies=[InternalAuth])
async def get_internal_bot_terms_status(telegram_id: int, db: AsyncSession = DB) -> BotTermsStatusOut:
    user = await user_service.get_user_by_telegram_id(db, telegram_id)
    if user is None:
        return BotTermsStatusOut(user_exists=False, terms_accepted=False, language_code=None)
    return BotTermsStatusOut(
        user_exists=True,
        terms_accepted=user.terms_accepted_at is not None,
        language_code=user.language_code or None,
    )


class BotTermsAcceptRequest(BaseModel):
    telegram_id: int
    username: str | None = Field(default=None, max_length=64)
    first_name: str | None = Field(default=None, max_length=128)
    last_name: str | None = Field(default=None, max_length=128)
    language_code: str | None = Field(default=None, max_length=5)
    referral_code_used: str | None = Field(default=None, max_length=32)
    campaign_label: str | None = Field(default=None, max_length=62)


@router.post("/terms/accept", response_model=UserRead, dependencies=[InternalAuth])
async def accept_internal_bot_terms(
    body: BotTermsAcceptRequest, db: AsyncSession = DB
) -> UserRead:
    user, _ = await user_service.get_or_create_user(
        db,
        UserCreate(
            telegram_id=body.telegram_id,
            username=body.username,
            first_name=body.first_name,
            last_name=body.last_name,
            referral_code_used=body.referral_code_used,
            campaign_label=body.campaign_label,
        ),
        terms_accepted_at=datetime.now(timezone.utc),
        language_code=body.language_code,
    )
    return await bot_user_read(db, user)
