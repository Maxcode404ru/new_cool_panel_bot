from decimal import Decimal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload, undefer

from app.api.deps import DB, AdminAuth
from app.models import Plan, PlanPeriod, PlanLocationCategory, User
from app.schemas.plan_location import AdminPlanLocationCategoryRead, PlanLocationsInput
from app.services.plan_labels import plan_key_from_names
from app.services.plan_locations import prepare_location_icons, replace_plan_locations
from app.services.plan_sync import enqueue_plan_sync, plan_config_changed, remnawave_plan_config_signature
from app.services.plan_icons import InvalidPlanIcon, download_plan_icon, store_plan_icon

router = APIRouter(prefix="/admin/plans", tags=["admin-plans"])

_PLAN_TYPES = ("trial", "periodic", "daily")
_TRAFFIC_RESET_MODES = ("global_monthly", "billing_cycle_monthly")


class AdminPlanPeriodIn(BaseModel):
    duration_days: int
    price: Decimal


class AdminPlanPeriodOut(AdminPlanPeriodIn):
    id: int


class AdminPlanBase(PlanLocationsInput):
    model_config = ConfigDict(extra="ignore")

    plan_type: str
    name_ru: str
    name_en: str
    description_ru: str | None = None
    description_en: str | None = None
    is_active: bool = True
    is_archived: bool = False
    privilege_ids: list[int] = []
    sort_order: int = 0
    traffic_limit_bytes: int | None = None
    device_limit_default: int = 3
    device_limit_max: int | None = None
    device_addon_price_per_30_days: Decimal | None = None
    traffic_addon_enabled: bool = False
    traffic_addon_price_per_gb: Decimal | None = None
    traffic_reset_mode: str | None = None
    daily_price: Decimal | None = None
    trial_days: int | None = None
    trial_carry_over_enabled: bool | None = None
    squad_ids: list[str] = []
    periods: list[AdminPlanPeriodIn] = []
    icon_source_url: str | None = Field(default=None, max_length=2048)


class AdminPlanCreate(AdminPlanBase):
    name_ru: str = Field(min_length=1, max_length=128)
    name_en: str = Field(max_length=128)


class AdminPlanUpdate(PlanLocationsInput):
    model_config = ConfigDict(extra="ignore")

    plan_type: str | None = None
    name_ru: str | None = Field(default=None, max_length=128)
    name_en: str | None = Field(default=None, max_length=128)
    description_ru: str | None = None
    description_en: str | None = None
    is_active: bool | None = None
    is_archived: bool | None = None
    privilege_ids: list[int] | None = None
    sort_order: int | None = None
    traffic_limit_bytes: int | None = None
    device_limit_default: int | None = None
    device_limit_max: int | None = None
    device_addon_price_per_30_days: Decimal | None = None
    traffic_addon_enabled: bool | None = None
    traffic_addon_price_per_gb: Decimal | None = None
    traffic_reset_mode: str | None = None
    daily_price: Decimal | None = None
    trial_days: int | None = None
    trial_carry_over_enabled: bool | None = None
    squad_ids: list[str] | None = None
    periods: list[AdminPlanPeriodIn] | None = None
    icon_source_url: str | None = Field(default=None, max_length=2048)


class AdminPlan(AdminPlanBase):
    id: int
    periods: list[AdminPlanPeriodOut] = []
    icon_revision: int | None = None
    location_categories: list[AdminPlanLocationCategoryRead] = Field(default_factory=list)


async def _prepare_icon(url: str | None):
    if url is None:
        return None
    try:
        return await download_plan_icon(url)
    except InvalidPlanIcon as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc


def _validate_plan_type(plan_type: str) -> None:
    if plan_type not in _PLAN_TYPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"plan_type must be one of {_PLAN_TYPES}",
        )


def _validate_traffic_reset_mode(mode: str | None) -> None:
    if mode is not None and mode not in _TRAFFIC_RESET_MODES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"traffic_reset_mode must be one of {_TRAFFIC_RESET_MODES}",
        )


def _sync_legacy_fields(plan: Plan, periods: list[AdminPlanPeriodIn] | None) -> None:
    if plan.plan_type == "periodic":
        if periods:
            plan.duration_days = periods[0].duration_days
            plan.price = periods[0].price
        elif plan.duration_days is None or plan.price is None:
            plan.duration_days = 1
            plan.price = Decimal("0")
    elif plan.plan_type == "daily":
        plan.duration_days = 1
        plan.price = plan.daily_price or Decimal("0")
    elif plan.plan_type == "trial":
        plan.duration_days = plan.trial_days or 0
        plan.price = Decimal("0")


async def _load_plan(db: AsyncSession, plan_id: int, *, for_update: bool = False) -> Plan:
    query = select(Plan).options(
        selectinload(Plan.periods),
        selectinload(Plan.location_categories).selectinload(PlanLocationCategory.locations),
    ).where(Plan.id == plan_id).execution_options(populate_existing=True)
    if for_update:
        query = query.options(
            undefer(Plan.icon_data), selectinload(Plan.locations),
        ).with_for_update()
    result = await db.execute(query)
    plan = result.scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan not found")
    return plan


def _to_admin_plan(plan: Plan) -> AdminPlan:
    return AdminPlan(
        id=plan.id, plan_type=plan.plan_type, name_ru=plan.name_ru, name_en=plan.name_en,
        description_ru=plan.description_ru, description_en=plan.description_en,
        is_active=plan.is_active, is_archived=plan.is_archived,
        privilege_ids=list(plan.privilege_ids or []), sort_order=plan.sort_order,
        traffic_limit_bytes=plan.traffic_limit_bytes,
        device_limit_default=plan.device_limit_default, device_limit_max=plan.device_limit_max,
        device_addon_price_per_30_days=plan.device_addon_price_per_30_days,
        traffic_addon_enabled=plan.traffic_addon_enabled,
        traffic_addon_price_per_gb=plan.traffic_addon_price_per_gb,
        traffic_reset_mode=plan.traffic_reset_mode,
        daily_price=plan.daily_price, trial_days=plan.trial_days,
        trial_carry_over_enabled=plan.trial_carry_over_enabled,
        squad_ids=list(plan.squad_ids or []),
        icon_source_url=plan.icon_source_url, icon_revision=plan.icon_revision,
        location_categories=[AdminPlanLocationCategoryRead.model_validate(c) for c in plan.location_categories],
        periods=[
            AdminPlanPeriodOut(id=p.id, duration_days=p.duration_days, price=p.price)
            for p in sorted(plan.periods, key=lambda p: p.duration_days)
        ],
    )


@router.get("", response_model=list[AdminPlan], dependencies=[AdminAuth])
async def list_admin_plans(db: AsyncSession = DB):
    result = await db.execute(
        select(Plan).options(
            selectinload(Plan.periods),
            selectinload(Plan.location_categories).selectinload(PlanLocationCategory.locations),
        ).order_by(Plan.sort_order, Plan.id)
    )
    return [_to_admin_plan(p) for p in result.scalars().unique().all()]


@router.get("/{plan_id}", response_model=AdminPlan, dependencies=[AdminAuth])
async def get_admin_plan(plan_id: int, db: AsyncSession = DB):
    plan = await _load_plan(db, plan_id)
    return _to_admin_plan(plan)


@router.post("", response_model=AdminPlan, status_code=status.HTTP_201_CREATED, dependencies=[AdminAuth])
async def create_admin_plan(body: AdminPlanCreate, db: AsyncSession = DB):
    _validate_plan_type(body.plan_type)
    _validate_traffic_reset_mode(body.traffic_reset_mode)
    key = plan_key_from_names(body.name_en, body.name_ru)
    if not key:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="invalid_plan_name",
        )
    existing = await db.scalar(select(Plan.id).where(Plan.name == key))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="duplicate_plan_name",
        )
    icon = await _prepare_icon(body.icon_source_url)
    location_icons = await prepare_location_icons(body.location_categories)

    plan = Plan(
        name=key,
        name_ru=body.name_ru, name_en=body.name_en,
        description_ru=body.description_ru, description_en=body.description_en,
        plan_type=body.plan_type, is_active=body.is_active, is_archived=body.is_archived,
        privilege_ids=body.privilege_ids, sort_order=body.sort_order,
        traffic_limit_bytes=body.traffic_limit_bytes,
        device_limit_default=body.device_limit_default, device_limit_max=body.device_limit_max,
        device_addon_price_per_30_days=body.device_addon_price_per_30_days,
        traffic_addon_enabled=body.traffic_addon_enabled,
        traffic_addon_price_per_gb=body.traffic_addon_price_per_gb,
        traffic_reset_mode=body.traffic_reset_mode,
        daily_price=body.daily_price, trial_days=body.trial_days,
        trial_carry_over_enabled=body.trial_carry_over_enabled,
        squad_ids=body.squad_ids,
        location_categories=[], locations=[],
    )
    _sync_legacy_fields(plan, body.periods)
    store_plan_icon(plan, body.icon_source_url, icon)
    plan.periods = [PlanPeriod(duration_days=p.duration_days, price=p.price) for p in body.periods]

    db.add(plan)
    await db.flush()
    await replace_plan_locations(db, plan, body.location_categories, location_icons)
    await db.commit()
    plan = await _load_plan(db, plan.id)
    return _to_admin_plan(plan)


@router.patch("/{plan_id}", response_model=AdminPlan, dependencies=[AdminAuth])
async def update_admin_plan(plan_id: int, body: AdminPlanUpdate, db: AsyncSession = DB):
    icon_supplied = "icon_source_url" in body.model_fields_set
    icon = await _prepare_icon(body.icon_source_url) if icon_supplied else None
    locations_supplied = "location_categories" in body.model_fields_set
    location_icons = await prepare_location_icons(body.location_categories) if locations_supplied else {}
    plan = await _load_plan(db, plan_id, for_update=True)
    before_signature = remnawave_plan_config_signature(plan)

    if body.plan_type is not None:
        _validate_plan_type(body.plan_type)
    _validate_traffic_reset_mode(
        body.traffic_reset_mode if body.traffic_reset_mode is not None else plan.traffic_reset_mode
    )
    for name_field in ("name_ru", "name_en"):
        if name_field in body.model_fields_set and getattr(body, name_field) is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="invalid_plan_name",
            )

    data = body.model_dump(exclude_unset=True, exclude={"periods", "icon_source_url", "location_categories"})
    for field, value in data.items():
        setattr(plan, field, value)

    new_key = plan_key_from_names(plan.name_en, plan.name_ru)
    if not new_key:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="invalid_plan_name",
        )
    if new_key != plan.name:
        collision = await db.scalar(
            select(Plan.id).where(Plan.name == new_key, Plan.id != plan.id)
        )
        if collision is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="duplicate_plan_name",
            )
        old_key = plan.name
        plan.name = new_key
        await db.execute(
            update(User).where(User.current_plan_name == old_key).values(
                current_plan_name=new_key
            )
        )
    if icon_supplied:
        store_plan_icon(plan, body.icon_source_url, icon)
    if locations_supplied:
        await replace_plan_locations(db, plan, body.location_categories, location_icons)

    if body.periods is not None:
        plan.periods = [PlanPeriod(duration_days=p.duration_days, price=p.price) for p in body.periods]

    _sync_legacy_fields(plan, body.periods if body.periods is not None else plan.periods)

    if plan_config_changed(plan, before_signature):
        plan.config_revision += 1
        await enqueue_plan_sync(db, plan)

    await db.commit()
    plan = await _load_plan(db, plan.id)
    return _to_admin_plan(plan)


@router.delete("/{plan_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[AdminAuth])
async def delete_admin_plan(plan_id: int, db: AsyncSession = DB):
    plan = await _load_plan(db, plan_id)

    subscriber_count = (
        await db.execute(select(User.id).where(User.current_plan_name == plan.name).limit(1))
    ).first()
    if subscriber_count:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Plan has existing subscribers — disable it instead of deleting",
        )

    await db.delete(plan)
    await db.commit()
