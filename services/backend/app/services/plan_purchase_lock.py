"""Avoid waiting on an edited plan while a purchase holds a user lock."""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Plan, PlanPeriod


async def lock_purchase_terms(db: AsyncSession, plan: Plan, period: PlanPeriod | None) -> None:
    expected_plan = (plan.name, plan.name_en, plan.name_ru, plan.config_revision, plan.plan_type, plan.price, plan.duration_days, plan.is_active,
                     plan.is_archived, tuple(plan.privilege_ids or []),
                     plan.device_addon_price_per_30_days)
    expected_period = (period.plan_id, period.duration_days, period.price) if period is not None else None
    try:
        row = (await db.execute(select(
            Plan.name, Plan.name_en, Plan.name_ru, Plan.config_revision, Plan.plan_type, Plan.price, Plan.duration_days, Plan.is_active,
            Plan.is_archived, Plan.privilege_ids, Plan.device_addon_price_per_30_days,
        ).where(Plan.id == plan.id).with_for_update(nowait=True))).one_or_none()
    except DBAPIError as exc:
        cause = exc.orig
        code = getattr(cause, "sqlstate", None) or getattr(getattr(cause, "__cause__", None), "sqlstate", None)
        if code != "55P03":
            raise
        await db.rollback()
        raise HTTPException(status_code=409, detail="account_changed_retry") from exc
    if row is None or (*row[:9], tuple(row[9] or []), row[10]) != expected_plan:
        raise HTTPException(status_code=409, detail="plan_terms_changed")
    if period is not None:
        row_period = (await db.execute(select(PlanPeriod.plan_id, PlanPeriod.duration_days, PlanPeriod.price)
                                       .where(PlanPeriod.id == period.id))).one_or_none()
        if row_period is None or tuple(row_period) != expected_period:
            raise HTTPException(status_code=409, detail="plan_terms_changed")
