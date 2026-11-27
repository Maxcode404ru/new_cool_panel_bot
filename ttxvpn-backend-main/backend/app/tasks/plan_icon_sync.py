import logging

from sqlalchemy import select
from sqlalchemy.orm import undefer

from app.database import AsyncSessionFactory
from app.models import Plan
from app.models.plan_location import PlanLocation
from app.services.plan_icons import InvalidPlanIcon, download_plan_icon, store_plan_icon
from app.services.plan_location_icons import (
    fetch_plan_location_icon,
    is_plan_location_icon_current,
    save_plan_location_icon,
)


logger = logging.getLogger(__name__)


async def run_plan_icon_sync() -> None:
    cursor = 0
    while True:
        async with AsyncSessionFactory() as db:
            rows = (
                await db.execute(
                    select(Plan.id, Plan.icon_source_url, Plan.icon_revision)
                    .where(Plan.id > cursor, Plan.icon_source_url.is_not(None))
                    .order_by(Plan.id)
                    .limit(50)
                )
            ).all()
        if not rows:
            break
        for plan_id, source_url, revision in rows:
            cursor = plan_id
            try:
                icon = await download_plan_icon(source_url)
            except InvalidPlanIcon as exc:
                logger.warning("Plan icon refresh failed for plan %d: %s", plan_id, exc)
                continue
            async with AsyncSessionFactory() as db:
                plan = (
                    await db.execute(
                        select(Plan).options(undefer(Plan.icon_data))
                        .where(Plan.id == plan_id).with_for_update()
                    )
                ).scalar_one_or_none()
                if plan is None or plan.icon_source_url != source_url or plan.icon_revision != revision:
                    continue
                if plan.icon_data != icon.data:
                    store_plan_icon(plan, source_url, icon)
                    await db.commit()

    await _sync_plan_location_icons()


async def _sync_plan_location_icons() -> None:
    cursor = 0
    while True:
        async with AsyncSessionFactory() as db:
            rows = (
                await db.execute(
                    select(
                        PlanLocation.id,
                        PlanLocation.icon_source_url,
                        PlanLocation.icon_revision,
                    )
                    .where(
                        PlanLocation.id > cursor,
                        PlanLocation.icon_source_url.is_not(None),
                    )
                    .order_by(PlanLocation.id)
                    .limit(50)
                )
            ).all()
        if not rows:
            return
        for location_id, source_url, revision in rows:
            cursor = location_id
            try:
                icon = await fetch_plan_location_icon(source_url)
            except InvalidPlanIcon as exc:
                logger.warning("Plan location icon refresh failed for location %d: %s", location_id, exc)
                continue
            async with AsyncSessionFactory() as db:
                location = (
                    await db.execute(
                        select(PlanLocation)
                        .options(undefer(PlanLocation.icon_data))
                        .where(PlanLocation.id == location_id)
                        .with_for_update()
                    )
                ).scalar_one_or_none()
                if not is_plan_location_icon_current(location, source_url, revision):
                    continue
                if save_plan_location_icon(location, source_url, icon):
                    await db.commit()
