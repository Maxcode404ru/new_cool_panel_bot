from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AdminAuth, DB
from app.models import SquadLocation
from app.schemas.plan_location import (
    SquadLocationCreate,
    SquadLocationOrderUpdate,
    SquadLocationRead,
    SquadLocationUpdate,
)
from app.services.flags import get_flag, normalize_flag_code
from app.services.plan_locations import load_squad_locations, squad_location_read
from app.services.squad_order import (
    InvalidLocationOrder,
    InvalidSquadOrder,
    StaleLocationOrder,
    ensure_squad_display,
    lock_squad_order,
    next_location_sort_order,
    reorder_squad_locations,
)

router = APIRouter(prefix="/admin/locations", tags=["admin-locations"])


async def _duplicate_exists(
    db: AsyncSession,
    squad_id: str,
    name: str,
    exclude_id: int | None = None,
) -> bool:
    query = select(SquadLocation.id).where(
        SquadLocation.squad_id == squad_id,
        SquadLocation.name == name,
    )
    if exclude_id is not None:
        query = query.where(SquadLocation.id != exclude_id)
    return await db.scalar(query) is not None


def _require_known_flag(code: str) -> None:
    if get_flag(code) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="unknown_flag_code",
        )


@router.get("", response_model=list[SquadLocationRead], dependencies=[AdminAuth])
async def list_admin_locations(db: AsyncSession = DB):
    catalog = await load_squad_locations(db)
    return [
        squad_location_read(row)
        for rows in catalog.by_squad.values()
        for row in rows
    ]


@router.post(
    "",
    response_model=SquadLocationRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[AdminAuth],
)
async def create_admin_location(body: SquadLocationCreate, db: AsyncSession = DB):
    await lock_squad_order(db)
    country_code = normalize_flag_code(body.country_code)
    _require_known_flag(country_code)
    if await _duplicate_exists(db, body.squad_id, body.name):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="duplicate_location",
        )
    try:
        await ensure_squad_display(db, body.squad_id)
        sort_order = body.sort_order
        if sort_order is None:
            sort_order = await next_location_sort_order(db, body.squad_id)
    except (InvalidLocationOrder, InvalidSquadOrder):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="invalid_location_sort_order",
        )
    location = SquadLocation(
        squad_id=body.squad_id,
        name=body.name,
        country_code=country_code,
        sort_order=sort_order,
    )
    db.add(location)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="duplicate_location",
        ) from exc
    await db.refresh(location)
    return squad_location_read(location)


@router.put("/order", response_model=list[SquadLocationRead], dependencies=[AdminAuth])
async def reorder_admin_locations(body: SquadLocationOrderUpdate, db: AsyncSession = DB):
    try:
        rows = await reorder_squad_locations(
            db, body.squad_id, body.expected_location_ids, body.location_ids
        )
    except InvalidLocationOrder as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="invalid_location_order",
        ) from exc
    except StaleLocationOrder as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="stale_location_order",
        ) from exc
    return [squad_location_read(row) for row in rows]


@router.patch("/{location_id}", response_model=SquadLocationRead, dependencies=[AdminAuth])
async def update_admin_location(
    location_id: int, body: SquadLocationUpdate, db: AsyncSession = DB
):
    await lock_squad_order(db)
    location = (
        await db.execute(
            select(SquadLocation)
            .where(SquadLocation.id == location_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if location is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="location_not_found")

    fields = body.model_fields_set
    if "squad_id" in fields and body.squad_id is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="invalid_squad_id",
        )
    if "name" in fields and body.name is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="invalid_location_name",
        )
    if "country_code" in fields and body.country_code is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="unknown_flag_code",
        )
    if "sort_order" in fields and body.sort_order is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="invalid_location_sort_order",
        )

    squad_id = body.squad_id if "squad_id" in fields else location.squad_id
    name = body.name if "name" in fields else location.name
    country_code = (
        normalize_flag_code(body.country_code)
        if body.country_code is not None
        else location.country_code
    )
    if "country_code" in fields:
        _require_known_flag(country_code)
    if await _duplicate_exists(db, squad_id, name, exclude_id=location.id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="duplicate_location",
        )

    squad_changed = "squad_id" in fields and squad_id != location.squad_id
    append_sort_order = None
    if "squad_id" in fields:
        try:
            await ensure_squad_display(db, squad_id)
            if squad_changed and "sort_order" not in fields:
                append_sort_order = await next_location_sort_order(db, squad_id)
        except (InvalidLocationOrder, InvalidSquadOrder):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="invalid_location_sort_order",
            )

    if "squad_id" in fields:
        location.squad_id = squad_id
    if "name" in fields:
        location.name = name
    if "country_code" in fields:
        location.country_code = country_code
    if "sort_order" in fields and body.sort_order is not None:
        location.sort_order = body.sort_order
    elif append_sort_order is not None:
        location.sort_order = append_sort_order

    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="duplicate_location",
        ) from exc
    await db.refresh(location)
    return squad_location_read(location)


@router.delete("/{location_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[AdminAuth])
async def delete_admin_location(location_id: int, db: AsyncSession = DB):
    await lock_squad_order(db)
    location = await db.get(SquadLocation, location_id)
    if location is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="location_not_found")
    await db.delete(location)
    await db.commit()
