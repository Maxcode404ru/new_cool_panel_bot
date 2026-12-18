from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import SquadDisplayOrder, SquadLocation
from app.schemas.plan_location import (
    LegacyPlanLocationRead,
    PlanLocationCategoryRead,
    PlanLocationGroupRead,
    PlanLocationRead,
    SquadLocationRead,
)
from app.services.flags import flag_emoji, flag_url

LEGACY_CATEGORY_NAME = "Локации"


@dataclass(frozen=True)
class SquadLocationCatalog:
    by_squad: dict[str, list[SquadLocation]]
    names: dict[str, str]
    order: list[str]


def empty_squad_catalog() -> SquadLocationCatalog:
    return SquadLocationCatalog(by_squad={}, names={}, order=[])


async def load_squad_locations(db: AsyncSession) -> SquadLocationCatalog:
    location_rows = list(
        (
            await db.execute(
                select(SquadLocation).order_by(
                    SquadLocation.sort_order, SquadLocation.id
                )
            )
        )
        .scalars()
        .all()
    )
    display_rows = list(
        (
            await db.execute(
                select(SquadDisplayOrder).order_by(
                    SquadDisplayOrder.sort_order, SquadDisplayOrder.squad_id
                )
            )
        )
        .scalars()
        .all()
    )

    grouped: dict[str, list[SquadLocation]] = defaultdict(list)
    for row in location_rows:
        grouped[row.squad_id].append(row)

    names = {row.squad_id: row.name for row in display_rows}
    order = [row.squad_id for row in display_rows]
    seen = set(order)
    for squad_id in sorted(grouped):
        if squad_id in seen:
            continue
        seen.add(squad_id)
        order.append(squad_id)
        names.setdefault(squad_id, squad_id)

    by_squad = {
        squad_id: grouped[squad_id] for squad_id in order if squad_id in grouped
    }
    return SquadLocationCatalog(by_squad=by_squad, names=names, order=order)


def _plan_location_read(location: SquadLocation) -> PlanLocationRead:
    return PlanLocationRead(
        id=location.id,
        name=location.name,
        country_code=location.country_code,
        flag_url=flag_url(location.country_code),
        flag_emoji=flag_emoji(location.country_code),
    )


def _legacy_location_read(location: SquadLocation) -> LegacyPlanLocationRead:
    return LegacyPlanLocationRead(
        id=location.id,
        name=location.name,
        icon_revision=(
            int(location.updated_at.timestamp() * 1000)
            if location.updated_at is not None
            else location.id
        ),
    )


def build_plan_locations(
    squad_ids: list[str] | None,
    catalog: SquadLocationCatalog | None,
) -> tuple[
    list[PlanLocationRead],
    list[PlanLocationCategoryRead],
    list[PlanLocationGroupRead],
]:
    catalog = catalog or empty_squad_catalog()
    requested = list(dict.fromkeys(squad_ids or []))
    requested_set = set(requested)
    ordered_squad_ids = [
        squad_id for squad_id in catalog.order if squad_id in requested_set
    ]
    seen_squads = set(ordered_squad_ids)
    ordered_squad_ids.extend(
        squad_id
        for squad_id in requested
        if squad_id not in seen_squads and catalog.by_squad.get(squad_id)
    )

    groups: list[PlanLocationGroupRead] = []
    flat: list[SquadLocation] = []
    seen_locations: set[int] = set()
    for squad_id in ordered_squad_ids:
        group_locations: list[PlanLocationRead] = []
        for location in catalog.by_squad.get(squad_id, []):
            if location.id in seen_locations:
                continue
            seen_locations.add(location.id)
            flat.append(location)
            group_locations.append(_plan_location_read(location))
        if group_locations:
            groups.append(
                PlanLocationGroupRead(
                    squad_id=squad_id,
                    name=catalog.names.get(squad_id, squad_id),
                    locations=group_locations,
                )
            )

    public = [_plan_location_read(location) for location in flat]
    legacy = [_legacy_location_read(location) for location in flat]
    categories = (
        [PlanLocationCategoryRead(name=LEGACY_CATEGORY_NAME, locations=legacy)]
        if legacy
        else []
    )
    return public, categories, groups


def squad_location_read(location: SquadLocation) -> SquadLocationRead:
    return SquadLocationRead(
        id=location.id,
        squad_id=location.squad_id,
        name=location.name,
        country_code=location.country_code,
        flag_url=flag_url(location.country_code),
        flag_emoji=flag_emoji(location.country_code),
        sort_order=location.sort_order,
        created_at=location.created_at,
        updated_at=location.updated_at,
    )
