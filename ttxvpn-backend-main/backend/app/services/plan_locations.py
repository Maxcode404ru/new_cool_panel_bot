import asyncio

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from app.models import Plan, PlanLocation, PlanLocationCategory
from app.schemas.plan_location import PlanLocationCategoryIn
from app.services.plan_icons import InvalidPlanIcon, PlanIcon
from app.services.plan_location_icons import fetch_plan_location_icon, save_plan_location_icon


async def prepare_location_icons(categories: list[PlanLocationCategoryIn]) -> dict[str, PlanIcon]:
    urls = dict.fromkeys(
        location.icon_source_url
        for category in categories for location in category.locations
        if location.icon_source_url is not None
    )
    semaphore = asyncio.Semaphore(4)

    async def fetch(url: str):
        async with semaphore:
            return url, await fetch_plan_location_icon(url)

    results = await asyncio.gather(*(fetch(url) for url in urls), return_exceptions=True)
    icons = {}
    for result in results:
        if isinstance(result, InvalidPlanIcon):
            raise HTTPException(status_code=422, detail="invalid_plan_location_icon") from result
        if isinstance(result, BaseException):
            raise result
        url, icon = result
        icons[url] = icon
    return icons


async def replace_plan_locations(
    db: AsyncSession, plan: Plan, categories: list[PlanLocationCategoryIn], icons: dict[str, PlanIcon],
) -> None:
    existing = {location.id: location for location in plan.locations}
    supplied_ids = [
        location.id for category in categories for location in category.locations if location.id is not None
    ]
    if len(set(supplied_ids)) != len(supplied_ids) or any(location_id not in existing for location_id in supplied_ids):
        raise HTTPException(status_code=422, detail="invalid_plan_location_id")

    icon_ids = [
        location.id for category in categories for location in category.locations
        if location.id is not None and "icon_source_url" in location.model_fields_set
    ]
    if icon_ids:
        result = await db.execute(
            select(PlanLocation).options(undefer(PlanLocation.icon_data))
            .where(PlanLocation.plan_id == plan.id, PlanLocation.id.in_(icon_ids))
            .order_by(PlanLocation.id).with_for_update()
            .execution_options(populate_existing=True)
        )
        result.scalars().all()

    previous_categories = list(plan.location_categories)
    updated_categories = []
    updated_locations = []
    for position, category_in in enumerate(categories):
        category = previous_categories[position] if position < len(previous_categories) else PlanLocationCategory(plan_id=plan.id)
        category.name = category_in.name
        category.position = position
        db.add(category)
        updated_categories.append(category)
    await db.flush()

    for category, category_in in zip(updated_categories, categories):
        for position, location_in in enumerate(category_in.locations):
            location = existing[location_in.id] if location_in.id is not None else PlanLocation(plan_id=plan.id)
            location.category_id = category.id
            location.name = location_in.name
            location.position = position
            if "icon_source_url" in location_in.model_fields_set:
                url = location_in.icon_source_url
                save_plan_location_icon(location, url, icons.get(url))
            updated_locations.append(location)

    plan.locations = updated_locations
    await db.flush()
    plan.location_categories = updated_categories
    await db.flush()
