from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AdminAuth, DB
from app.models import Plan, TelegramCommunityDiscountSettings
from app.services import community_discount

router = APIRouter(prefix="/admin/promo-offers", tags=["admin-promo-offers"])


class CommunityFreeSubscription(BaseModel):
    plan_id: StrictInt = Field(gt=0)
    duration_days: StrictInt = Field(ge=1, le=365)


class TelegramCommunityBenefits(BaseModel):
    discount_enabled: bool
    free_subscription: CommunityFreeSubscription | None = None


class AdminTelegramCommunityOfferOut(BaseModel):
    enabled: bool
    chat_id: str | None
    community_name: str | None
    resolved_community_name: str | None
    display_community_name: str | None
    join_url: str | None
    resolved_join_url: str | None
    effective_join_url: str | None
    discount_percent: int
    plan_ids: list[int]
    benefits: TelegramCommunityBenefits
    bot_admin_verified_at: datetime | None
    ready: bool


class AdminTelegramCommunityOfferUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool | None = None
    chat_id: str | None = Field(default=None, max_length=64)
    community_name: str | None = Field(default=None, max_length=128)
    join_url: str | None = Field(default=None, max_length=512)
    discount_percent: int | None = Field(default=None, ge=1, le=100)
    plan_ids: list[int] | None = None
    benefits: TelegramCommunityBenefits | None = None


def _benefits_output(row: TelegramCommunityDiscountSettings | None) -> TelegramCommunityBenefits:
    return TelegramCommunityBenefits.model_validate(community_discount.benefits(row))


def _admin_output(row: TelegramCommunityDiscountSettings | None) -> AdminTelegramCommunityOfferOut:
    data = community_discount.admin_settings_from_row(row)
    return AdminTelegramCommunityOfferOut(
        enabled=data["enabled"],
        chat_id=data["chat_id"],
        community_name=data["chat_title_override"],
        resolved_community_name=data["resolved_chat_title"],
        display_community_name=data["community_name"],
        join_url=data["join_url_override"],
        resolved_join_url=data["resolved_join_url"],
        effective_join_url=data["join_url"],
        discount_percent=data["discount_percent"],
        plan_ids=data["plan_ids"],
        benefits=_benefits_output(row),
        bot_admin_verified_at=data["bot_admin_verified_at"],
        ready=community_discount.is_offer_enabled(row)
        and bool(data["community_name"] and data["join_url"]),
    )


@router.get(
    "/telegram-community",
    response_model=AdminTelegramCommunityOfferOut,
    dependencies=[AdminAuth],
)
async def get_telegram_community_offer(db: AsyncSession = DB):
    return _admin_output(await db.get(TelegramCommunityDiscountSettings, 1))


@router.patch(
    "/telegram-community",
    response_model=AdminTelegramCommunityOfferOut,
    dependencies=[AdminAuth],
)
async def update_telegram_community_offer(
    body: AdminTelegramCommunityOfferUpdate,
    db: AsyncSession = DB,
):
    current = await db.get(TelegramCommunityDiscountSettings, 1)
    current_chat_id = current.chat_id if current else None
    current_enabled = current.enabled if current else False
    current_name = current.chat_title_override if current else None
    current_resolved_name = current.resolved_chat_title if current else None
    current_join_url = current.join_url_override if current else None
    current_resolved_join_url = current.resolved_join_url if current else None
    current_discount_percent = current.discount_percent if current else 10
    current_plan_ids = list(current.plan_ids or []) if current else []
    current_benefits = community_discount.benefits(current)
    current_verified_at = current.bot_admin_verified_at if current else None

    updates = body.model_dump(exclude_unset=True)
    for required_field in ("enabled", "discount_percent", "plan_ids"):
        if required_field in updates and updates[required_field] is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{required_field}_cannot_be_null")
    enabled = updates.get("enabled", current_enabled)
    chat_id = updates.get("chat_id", current_chat_id)
    community_name = updates.get("community_name", current_name)
    manual_join_url = updates.get("join_url", current_join_url)
    discount_percent = updates.get("discount_percent", current_discount_percent)
    plan_ids = updates.get("plan_ids", current_plan_ids)
    if "benefits" in updates:
        if updates["benefits"] is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "benefits_cannot_be_null")
        selected_benefits = TelegramCommunityBenefits.model_validate(updates["benefits"]).model_dump(mode="json")
    else:
        selected_benefits = current_benefits

    if chat_id is not None:
        chat_id = chat_id.strip()
        if not chat_id:
            chat_id = None
    if community_name is not None:
        community_name = community_name.strip() or None
    try:
        manual_join_url = community_discount.validate_join_url(manual_join_url)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    if len(plan_ids) != len(set(plan_ids)):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "duplicate_plan_id")
    if plan_ids:
        existing = await db.execute(select(Plan.id).where(Plan.id.in_(plan_ids)))
        existing_ids = set(existing.scalars().all())
        missing = sorted(set(plan_ids) - existing_ids)
        if missing:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"plan_not_found:{missing[0]}")

    if selected_benefits["discount_enabled"] and not plan_ids:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "community_discount_plan_required")
    if selected_benefits["free_subscription"] is not None:
        free_plan = await db.scalar(
            select(Plan.id).where(
                Plan.id == selected_benefits["free_subscription"]["plan_id"],
                Plan.is_active.is_(True),
                Plan.is_archived.is_(False),
            )
        )
        if free_plan is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "community_free_plan_not_found_or_inactive")
    if enabled and not selected_benefits["discount_enabled"] and selected_benefits["free_subscription"] is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "community_benefit_required")

    chat_info = None
    if enabled:
        if not chat_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "community_chat_id_required")
        try:
            await db.rollback()
            chat_info = await community_discount.inspect_chat_as_admin(chat_id)
        except community_discount.TelegramCommunityError as exc:
            error_code = str(exc)
            if error_code in {
                "telegram_community_chat_not_found_or_bot_not_member",
                "telegram_chat_must_be_group_or_channel",
                "telegram_bot_must_be_community_admin",
            }:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, error_code) from exc
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                error_code,
                headers={"Retry-After": "30"} if error_code == "telegram_api_rate_limited" else None,
            ) from exc
        chat_id = chat_info.chat_id
        resolved_name = chat_info.title
        resolved_join_url = chat_info.join_url
        if not (community_name or resolved_name):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "community_name_required")
        if not (manual_join_url or resolved_join_url):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "community_join_url_required")
    else:
        changed_chat = chat_id != current_chat_id
        resolved_name = None if changed_chat else current_resolved_name
        resolved_join_url = None if changed_chat else current_resolved_join_url

    try:
        manual_join_url = community_discount.validate_join_url(manual_join_url)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    row = await db.get(TelegramCommunityDiscountSettings, 1)
    if row is None:
        row = TelegramCommunityDiscountSettings(id=1)
        db.add(row)
    row.enabled = bool(enabled)
    row.chat_id = chat_id
    row.chat_title_override = community_name
    row.resolved_chat_title = resolved_name
    row.join_url_override = manual_join_url
    row.resolved_join_url = resolved_join_url
    row.discount_percent = discount_percent
    row.plan_ids = plan_ids
    row.benefits = selected_benefits
    row.bot_admin_verified_at = datetime.now(timezone.utc) if enabled and chat_info else (
        current_verified_at if current and not (chat_id != current_chat_id) else None
    )
    await db.commit()
    await db.refresh(row)
    return _admin_output(row)
