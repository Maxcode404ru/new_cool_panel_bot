from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CabinetAuth, DB, InternalAuth
from app.api.v1.me_common import _get_session_user
from app.services import community_discount

router = APIRouter(tags=["promo-offers"])


class CommunityOfferStatus(BaseModel):
    enabled: bool
    community_name: str | None
    join_url: str | None
    discount_percent: int | None
    plan_ids: list[int]
    is_member: bool | None
    verified_at: datetime | None
    benefits: dict
    free_subscription_claim_status: Literal["available", "claimed", "not_eligible"] | None
    check_available: bool | None = None


class BotCommunityOfferStatus(CommunityOfferStatus):
    chat_id: str | None = None


class CommunityMembershipCheckRequest(BaseModel):
    telegram_id: int = Field(gt=0)


class CommunityMembershipUpdateRequest(BaseModel):
    telegram_id: int = Field(gt=0)
    chat_id: str = Field(min_length=1, max_length=64)
    is_member: bool
    update_id: int = Field(ge=0)


@router.get("/me/promo/telegram-community", response_model=CommunityOfferStatus)
async def get_community_offer_status(session: dict = CabinetAuth, db: AsyncSession = DB):
    user = await _get_session_user(db, session)
    return CommunityOfferStatus(**await community_discount.current_status(db, user))


@router.get("/internal/promo/telegram-community", response_model=BotCommunityOfferStatus)
async def get_bot_community_offer_status(
    telegram_id: int = Query(gt=0),
    db: AsyncSession = DB,
    _internal: None = InternalAuth,
):
    return BotCommunityOfferStatus(**await community_discount.bot_start_context(db, telegram_id))


@router.post("/internal/promo/telegram-community/check", response_model=BotCommunityOfferStatus)
async def check_bot_community_offer_membership(
    body: CommunityMembershipCheckRequest,
    db: AsyncSession = DB,
    _internal: None = InternalAuth,
):
    check = await community_discount.refresh_membership(body.telegram_id)
    status_data = await community_discount.bot_start_context(db, body.telegram_id)
    if not check.verified:
        status_data["is_member"] = None
    return BotCommunityOfferStatus(**status_data, check_available=check.verified)


@router.post("/internal/promo/telegram-community/member-update", response_model=BotCommunityOfferStatus)
async def receive_bot_community_member_update(
    body: CommunityMembershipUpdateRequest,
    db: AsyncSession = DB,
    _internal: None = InternalAuth,
):
    check = await community_discount.apply_membership_update(
        body.telegram_id, body.chat_id, body.is_member, body.update_id
    )
    status_data = await community_discount.bot_start_context(db, body.telegram_id)
    return BotCommunityOfferStatus(**status_data, check_available=check.verified)
