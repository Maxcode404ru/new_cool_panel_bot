import time

from app.models.plan_location import PlanLocation
from app.services.plan_icons import PlanIcon, download_plan_icon


async def fetch_plan_location_icon(source_url: str) -> PlanIcon:
    return await download_plan_icon(source_url)


def is_plan_location_icon_current(
    location: PlanLocation | None,
    source_url: str,
    revision: int | None,
) -> bool:
    return bool(
        location is not None
        and location.icon_source_url == source_url
        and location.icon_revision == revision
    )


def save_plan_location_icon(
    location: PlanLocation,
    source_url: str | None,
    icon: PlanIcon | None,
) -> bool:
    previous = (
        location.icon_source_url,
        location.icon_data,
        location.icon_content_type,
        location.icon_revision,
    )
    location.icon_source_url = source_url
    location.icon_data = icon.data if icon else None
    location.icon_content_type = icon.content_type if icon else None
    if icon is None:
        location.icon_revision = None
    elif previous[1] != icon.data:
        location.icon_revision = max(
            (location.icon_revision or 0) + 1,
            int(time.time() * 1000),
        )
    return previous != (
        location.icon_source_url,
        location.icon_data,
        location.icon_content_type,
        location.icon_revision,
    )
