from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal, Union

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, AdminAuth
from app.models import Campaign, Plan, PlanPeriod, Privilege, ReferralCode, User
from app.services import admin_permissions
from app.services.campaigns import acquire_campaign_link_lock, normalized_label
from app.services.campaign_statistics import campaign_statistics, campaign_users

router = APIRouter(prefix="/admin/campaigns", tags=["admin-campaigns"])


def _decimal_string(value: str, error_code: str, *, positive: bool, allow_zero: bool = False) -> str:
    try:
        amount = Decimal(value)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(error_code) from exc
    if (
        not amount.is_finite()
        or amount < 0
        or amount > Decimal("9999999999.99")
        or (positive and amount == 0 and not allow_zero)
    ):
        raise ValueError(error_code)
    if amount != amount.quantize(Decimal("0.01")):
        raise ValueError(error_code)
    return f"{amount:.2f}"


class CampaignBonusNone(BaseModel):
    type: Literal["none"]


class CampaignBonusBalance(BaseModel):
    type: Literal["balance"]
    amount_rub: str

    @field_validator("amount_rub")
    @classmethod
    def validate_amount(cls, value: str) -> str:
        return _decimal_string(value, "invalid_campaign_bonus_amount", positive=True)


class CampaignPlanDurationDays(BaseModel):
    mode: Literal["days"]
    days: StrictInt = Field(ge=1, le=3650)


class CampaignPlanDurationPeriod(BaseModel):
    mode: Literal["period"]
    period_id: StrictInt = Field(gt=0)


CampaignPlanDuration = Annotated[
    Union[CampaignPlanDurationDays, CampaignPlanDurationPeriod],
    Field(discriminator="mode"),
]


class CampaignBonusPlan(BaseModel):
    type: Literal["plan"]
    plan_id: StrictInt = Field(gt=0)
    duration: CampaignPlanDuration


class CampaignBonusPrivilege(BaseModel):
    type: Literal["privilege"]
    privilege_id: StrictInt = Field(gt=0)


class CampaignBonusDiscount(BaseModel):
    type: Literal["discount"]
    percent: StrictInt = Field(ge=1, le=100)


class CampaignBonusCashback(BaseModel):
    type: Literal["cashback"]
    mode: Literal["percent", "fixed"]
    value: str
    min_topup_rub: str

    @field_validator("value")
    @classmethod
    def validate_value(cls, value: str, info) -> str:
        return _decimal_string(value, "invalid_campaign_cashback_value", positive=True)

    @field_validator("min_topup_rub")
    @classmethod
    def validate_minimum(cls, value: str) -> str:
        return _decimal_string(value, "invalid_campaign_cashback_minimum", positive=False, allow_zero=True)

    @model_validator(mode="after")
    def validate_percent(self):
        if self.mode == "percent" and not Decimal("1") <= Decimal(self.value) <= Decimal("100"):
            raise ValueError("invalid_campaign_cashback_value")
        return self


CampaignBonus = Annotated[
    Union[
        CampaignBonusNone,
        CampaignBonusBalance,
        CampaignBonusPlan,
        CampaignBonusPrivilege,
        CampaignBonusDiscount,
        CampaignBonusCashback,
    ],
    Field(discriminator="type"),
]


class AdminCampaignCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    label: str = Field(min_length=1, max_length=62)
    bonuses: list[CampaignBonus] = Field(min_length=1)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("invalid_campaign_name")
        return normalized

    @field_validator("label")
    @classmethod
    def normalize_campaign_label(cls, value: str) -> str:
        normalized = normalized_label(value)
        if normalized is None:
            raise ValueError("invalid_campaign_label")
        return normalized


class AdminCampaignUpdate(BaseModel):
    model_config = ConfigDict(extra="allow")

    name: str | None = Field(default=None, min_length=1, max_length=100)
    bonuses: list[CampaignBonus] | None = Field(default=None, min_length=1)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str | None) -> str | None:
        if value is None:
            raise ValueError("invalid_campaign_name")
        normalized = value.strip()
        if not normalized:
            raise ValueError("invalid_campaign_name")
        return normalized

    @field_validator("bonuses")
    @classmethod
    def reject_null_bonuses(cls, value: list[CampaignBonus] | None) -> list[CampaignBonus] | None:
        if value is None:
            raise ValueError("invalid_campaign_bonuses")
        return value


class AdminCampaign(BaseModel):
    id: int
    name: str
    label: str
    bonuses: list[CampaignBonus]
    created_at: datetime
    user_count: int


class CampaignStatisticsIdentity(BaseModel):
    id: int
    name: str
    label: str
    bonus_types: list[str]


class CampaignRegistrationMethodCount(BaseModel):
    registration_method: str | None
    registration_count: int


class CampaignPaymentMethodStats(BaseModel):
    payment_provider: str
    payment_method: str | None
    payment_method_display: str | None
    payment_count: int
    revenue_rub: str


class CampaignChartPoint(BaseModel):
    bucket_start_at: datetime
    registration_count: int
    balance_topups_rub: str


class CampaignChart(BaseModel):
    range: Literal["today", "week", "month", "all", "custom"]
    time_zone: str
    from_at: datetime
    to_at: datetime
    resolution: str
    points: list[CampaignChartPoint]


class CampaignStatisticsResponse(BaseModel):
    campaign: CampaignStatisticsIdentity
    registration_count: int
    revenue_rub: str
    plan_payers_count: int
    conversion_percent: str
    average_check_rub: str
    external_payment_count: int
    registration_methods: list[CampaignRegistrationMethodCount]
    top_payment_methods: list[CampaignPaymentMethodStats]
    chart: CampaignChart


class CampaignUserItem(BaseModel):
    user_id: int
    display_name: str
    registration_method: str | None
    registered_at: datetime
    total_topups_rub: str
    status: Literal["registered", "balance_topped_up"]


class CampaignUsersResponse(BaseModel):
    items: list[CampaignUserItem]
    page: int
    page_size: int
    total: int
    total_pages: int


async def _validate_bonuses(db: AsyncSession, bonuses: list[CampaignBonus]) -> list[dict]:
    bonus_data = [bonus.model_dump(mode="json") for bonus in bonuses]
    types = [bonus["type"] for bonus in bonus_data]
    if "none" in types and len(types) != 1:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "campaign_none_bonus_must_be_exclusive")
    if len(types) != len(set(types)):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "duplicate_campaign_bonus_type")

    for bonus in bonus_data:
        if bonus["type"] == "plan":
            plan = await db.scalar(
                select(Plan).where(
                    Plan.id == bonus["plan_id"],
                    Plan.is_active.is_(True),
                    Plan.is_archived.is_(False),
                )
            )
            if plan is None:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "campaign_plan_not_found_or_inactive")
            duration = bonus["duration"]
            if duration["mode"] == "period":
                period = await db.scalar(
                    select(PlanPeriod.id).where(
                        PlanPeriod.id == duration["period_id"],
                        PlanPeriod.plan_id == plan.id,
                    )
                )
                if period is None:
                    raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "campaign_period_not_found")
        elif bonus["type"] == "privilege":
            if await db.get(Privilege, bonus["privilege_id"]) is None:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "campaign_privilege_not_found")
    return bonus_data


def _campaign_card(campaign: Campaign, user_count: int) -> AdminCampaign:
    return AdminCampaign(
        id=campaign.id,
        name=campaign.name,
        label=campaign.label,
        bonuses=campaign.bonuses or [{"type": "none"}],
        created_at=campaign.created_at,
        user_count=user_count,
    )


async def _campaign_output(db: AsyncSession, campaign: Campaign) -> AdminCampaign:
    count = await db.scalar(select(func.count()).select_from(User).where(User.campaign_id == campaign.id))
    return _campaign_card(campaign, int(count or 0))


@router.get("/capabilities", dependencies=[AdminAuth])
async def get_campaign_capabilities() -> dict:
    return {"feature_version": 1}


@router.get("", response_model=list[AdminCampaign], dependencies=[AdminAuth])
async def list_admin_campaigns(db: AsyncSession = DB, session: dict = AdminAuth):
    scope = admin_permissions.campaign_scope(session)
    if scope is not None and not scope:
        return []
    user_counts = (
        select(User.campaign_id, func.count().label("user_count"))
        .where(User.campaign_id.is_not(None))
        .group_by(User.campaign_id)
        .subquery()
    )
    statement = (
        select(Campaign, func.coalesce(user_counts.c.user_count, 0))
        .outerjoin(user_counts, user_counts.c.campaign_id == Campaign.id)
        .order_by(Campaign.created_at.desc(), Campaign.id.desc())
    )
    if scope is not None:
        statement = statement.where(Campaign.id.in_(scope))
    rows = await db.execute(statement)
    return [_campaign_card(campaign, int(user_count)) for campaign, user_count in rows.all()]


@router.post("", response_model=AdminCampaign, status_code=status.HTTP_201_CREATED, dependencies=[AdminAuth])
async def create_admin_campaign(body: AdminCampaignCreate, db: AsyncSession = DB):
    bonuses = await _validate_bonuses(db, body.bonuses)
    await acquire_campaign_link_lock(db)
    duplicate = await db.scalar(select(Campaign.id).where(func.lower(Campaign.label) == body.label))
    if duplicate is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "campaign_label_conflict")
    referral_conflict = await db.scalar(
        select(ReferralCode.id).where(func.lower(ReferralCode.code) == body.label).limit(1)
    )
    if referral_conflict is None:
        referral_conflict = await db.scalar(
            select(User.id).where(func.lower(User.referral_code) == body.label).limit(1)
        )
    if referral_conflict is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "campaign_label_conflict")
    campaign = Campaign(name=body.name, label=body.label, bonuses=bonuses)
    db.add(campaign)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        if "uq_campaigns_label_lower" in str(exc).lower():
            raise HTTPException(status.HTTP_409_CONFLICT, "campaign_label_conflict") from exc
        raise
    await db.refresh(campaign)
    return await _campaign_output(db, campaign)


@router.get(
    "/{campaign_id}/statistics",
    response_model=CampaignStatisticsResponse,
    dependencies=[AdminAuth],
)
async def get_admin_campaign_statistics(
    campaign_id: int,
    range: Literal["today", "week", "month", "all", "custom"] = "all",
    start_date: str | None = None,
    end_date: str | None = None,
    time_zone: str = "UTC",
    db: AsyncSession = DB,
    session: dict = AdminAuth,
):
    admin_permissions.ensure_campaign_access(session, campaign_id)
    try:
        return await campaign_statistics(
            db,
            campaign_id,
            range_name=range,
            start_date_text=start_date,
            end_date_text=end_date,
            time_zone_name=time_zone,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "campaign_not_found") from exc


@router.get(
    "/{campaign_id}/users",
    response_model=CampaignUsersResponse,
    dependencies=[AdminAuth],
)
async def get_admin_campaign_users(
    campaign_id: int,
    page: int = 1,
    page_size: int = 10,
    db: AsyncSession = DB,
    session: dict = AdminAuth,
):
    admin_permissions.ensure_campaign_access(session, campaign_id)
    try:
        return await campaign_users(db, campaign_id, page=page, page_size=page_size)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "campaign_not_found") from exc


@router.get("/{campaign_id}", response_model=AdminCampaign, dependencies=[AdminAuth])
async def get_admin_campaign(campaign_id: int, db: AsyncSession = DB, session: dict = AdminAuth):
    admin_permissions.ensure_campaign_access(session, campaign_id)
    campaign = await db.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "campaign_not_found")
    return await _campaign_output(db, campaign)


@router.patch("/{campaign_id}", response_model=AdminCampaign, dependencies=[AdminAuth])
async def update_admin_campaign(
    campaign_id: int, body: AdminCampaignUpdate, db: AsyncSession = DB, session: dict = AdminAuth,
):
    admin_permissions.ensure_campaign_access(session, campaign_id)
    campaign = await db.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "campaign_not_found")
    if body.model_extra and "label" in body.model_extra:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "campaign_label_immutable")
    if body.model_extra:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_campaign_field")
    updates = body.model_dump(exclude_unset=True)
    if "name" in updates:
        campaign.name = updates["name"]
    if "bonuses" in updates:
        campaign.bonuses = await _validate_bonuses(db, body.bonuses or [])
    await db.commit()
    await db.refresh(campaign)
    return await _campaign_output(db, campaign)


@router.delete("/{campaign_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[AdminAuth])
async def delete_admin_campaign(campaign_id: int, db: AsyncSession = DB, session: dict = AdminAuth):
    admin_permissions.ensure_campaign_access(session, campaign_id)
    campaign = await db.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "campaign_not_found")
    await db.delete(campaign)
    await db.commit()
