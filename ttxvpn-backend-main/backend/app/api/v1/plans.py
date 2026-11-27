from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, Response, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload, undefer

from app.api.deps import DB, CabinetAuth, InternalOrCabinetSession, resolve_session_user
from app.models import Plan, PlanLocation, PlanLocationCategory
from app.schemas.plan import PlanRead
from app.services import user_service
from app.services.plan_labels import localized_plan_description, localized_plan_name, resolve_language

router = APIRouter(prefix="/plans", tags=["plans"])


@router.get("/{plan_id}/locations/{location_id}/icon", dependencies=[CabinetAuth])
async def get_plan_location_icon(
    plan_id: int = Path(ge=1, le=2_147_483_647),
    location_id: int = Path(ge=1, le=2_147_483_647),
    db: AsyncSession = DB,
):
    location = (
        await db.execute(select(PlanLocation).options(undefer(PlanLocation.icon_data)).where(
            PlanLocation.id == location_id, PlanLocation.plan_id == plan_id,
        ))
    ).scalar_one_or_none()
    if location is None or location.icon_data is None or location.icon_content_type != "image/png":
        raise HTTPException(status_code=404, detail="plan_location_icon_not_found")
    return Response(
        content=location.icon_data, media_type="image/png",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/{plan_id}/icon", dependencies=[CabinetAuth])
async def get_plan_icon(plan_id: int, db: AsyncSession = DB):
    plan = (
        await db.execute(select(Plan).options(undefer(Plan.icon_data)).where(Plan.id == plan_id))
    ).scalar_one_or_none()
    if plan is None or plan.icon_data is None:
        raise HTTPException(status_code=404, detail="Plan icon not found")
    return Response(
        content=plan.icon_data,
        media_type=plan.icon_content_type or "image/png",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.get("", response_model=list[PlanRead])
async def get_plans(
    lang: str | None = Query(default=None, pattern="^(ru|en)$"),
    telegram_id: Annotated[int | None, Query(ge=1)] = None,
    session: dict | None = InternalOrCabinetSession,
    db: AsyncSession = DB,
):
    if telegram_id is not None and session is not None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")

    if telegram_id is not None:
        user = await resolve_session_user(db, {"telegram_id": telegram_id})
        if user is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    else:
        user = await resolve_session_user(db, session) if session is not None else None
    selected_lang = resolve_language(lang, user)

    visibility = Plan.privilege_ids == []
    if user is not None:
        visibility = or_(visibility, Plan.privilege_ids.contains([user.privilege_id]))

    result = await db.execute(
        select(Plan)
        .options(
            selectinload(Plan.periods),
            selectinload(Plan.location_categories).selectinload(PlanLocationCategory.locations),
        )
        .where(Plan.is_active.is_(True), Plan.is_archived.is_(False), visibility)
        .order_by(Plan.sort_order, Plan.price)
    )
    plans = result.scalars().unique().all()
    plans_read = [PlanRead.model_validate(p) for p in plans]
    for plan_read, plan in zip(plans_read, plans):
        plan_read.display_name = localized_plan_name(plan, selected_lang)
        plan_read.description = localized_plan_description(plan, selected_lang)

    if user is not None:
        for plan_read, plan in zip(plans_read, plans):
            discounted = await user_service.resolve_discounted_price(db, user, plan.id, plan_read.price)
            plan_read.price, plan_read.discount_percent = discounted.price, discounted.discount_percent
            for period_read in plan_read.periods:
                discounted = await user_service.resolve_discounted_price(
                    db, user, plan.id, period_read.price, period_read.id
                )
                period_read.price, period_read.discount_percent = discounted.price, discounted.discount_percent

    return plans_read
