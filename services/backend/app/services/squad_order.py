from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import SquadDisplayOrder, SquadLocation

_MAX_SORT_ORDER = 2_147_483_647
_SQUAD_ORDER_LOCK_KEY = int.from_bytes(b"TTXSQDOR", byteorder="big", signed=True)


class InvalidSquadOrder(ValueError):
    pass


class StaleSquadOrder(ValueError):
    pass


class InvalidLocationOrder(ValueError):
    pass


class StaleLocationOrder(ValueError):
    pass


async def lock_squad_order(db: AsyncSession) -> None:
    await db.execute(select(func.pg_advisory_xact_lock(_SQUAD_ORDER_LOCK_KEY)))


def _live_squads_by_id(live_squads: list[dict]) -> dict[str, str]:
    result: dict[str, str] = {}
    for item in live_squads:
        squad_id = str(item.get("uuid") or "").strip()
        if not squad_id:
            continue
        name = str(item.get("name") or "").strip()[:128] or squad_id
        result[squad_id] = name
    return result


def _ordered_live_entries(
    rows: list[SquadDisplayOrder], live_squads: dict[str, str]
) -> list[SquadDisplayOrder]:
    rows_by_id = {row.squad_id: row for row in rows}
    ordered = sorted(
        (rows_by_id[squad_id] for squad_id in live_squads if squad_id in rows_by_id),
        key=lambda row: (row.sort_order, row.squad_id),
    )
    next_order = max((row.sort_order for row in rows), default=-1) + 1
    missing = [
        (squad_id, name)
        for squad_id, name in live_squads.items()
        if squad_id not in rows_by_id
    ]
    missing.sort(key=lambda item: (item[1].casefold(), item[0]))
    for squad_id, name in missing:
        ordered.append(
            SquadDisplayOrder(squad_id=squad_id, name=name, sort_order=next_order)
        )
        next_order += 1
    return ordered


async def sync_live_squads(
    db: AsyncSession, live_squads: list[dict]
) -> list[SquadDisplayOrder]:
    """Persist names and append newly discovered squads in deterministic order."""
    await lock_squad_order(db)
    rows = list(
        (
            await db.execute(
                select(SquadDisplayOrder)
                .order_by(SquadDisplayOrder.sort_order, SquadDisplayOrder.squad_id)
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )
    live = _live_squads_by_id(live_squads)
    rows_by_id = {row.squad_id: row for row in rows}
    ordered = _ordered_live_entries(rows, live)
    for entry in ordered:
        existing = rows_by_id.get(entry.squad_id)
        if existing is not None:
            existing.name = live[entry.squad_id]
        else:
            db.add(entry)
    await db.commit()
    return ordered


async def reorder_live_squads(
    db: AsyncSession,
    live_squads: list[dict],
    expected_squad_ids: list[str],
    squad_ids: list[str],
) -> list[SquadDisplayOrder]:
    await lock_squad_order(db)
    rows = list(
        (
            await db.execute(
                select(SquadDisplayOrder)
                .order_by(SquadDisplayOrder.sort_order, SquadDisplayOrder.squad_id)
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )
    live = _live_squads_by_id(live_squads)
    current = _ordered_live_entries(rows, live)
    current_ids = [entry.squad_id for entry in current]

    if len(set(squad_ids)) != len(squad_ids) or len(set(expected_squad_ids)) != len(
        expected_squad_ids
    ):
        raise InvalidSquadOrder("Squad order contains duplicate ids")
    if set(squad_ids) != set(live) or set(expected_squad_ids) != set(live):
        raise StaleSquadOrder("Squad order is stale or incomplete")
    if expected_squad_ids != current_ids:
        raise StaleSquadOrder("Squad order changed concurrently")

    rows_by_id = {row.squad_id: row for row in rows}
    result: list[SquadDisplayOrder] = []
    for position, squad_id in enumerate(squad_ids):
        row = rows_by_id.get(squad_id)
        if row is None:
            row = SquadDisplayOrder(
                squad_id=squad_id, name=live[squad_id], sort_order=position
            )
            db.add(row)
            rows_by_id[squad_id] = row
        else:
            row.name = live[squad_id]
            row.sort_order = position
        result.append(row)
    await db.commit()
    return result


async def ensure_squad_display(
    db: AsyncSession, squad_id: str, name: str | None = None
) -> SquadDisplayOrder:
    await lock_squad_order(db)
    row = await db.get(SquadDisplayOrder, squad_id)
    if row is not None:
        if name and row.name != name:
            row.name = name
        return row
    max_order = await db.scalar(select(func.max(SquadDisplayOrder.sort_order)))
    next_order = (max_order if max_order is not None else -1) + 1
    if next_order > _MAX_SORT_ORDER:
        raise InvalidSquadOrder("Squad order is full")
    row = SquadDisplayOrder(
        squad_id=squad_id,
        name=(name or squad_id)[:128],
        sort_order=next_order,
    )
    db.add(row)
    await db.flush()
    return row


async def next_location_sort_order(db: AsyncSession, squad_id: str) -> int:
    max_order = await db.scalar(
        select(func.coalesce(func.max(SquadLocation.sort_order), -1)).where(
            SquadLocation.squad_id == squad_id
        )
    )
    next_order = max_order + 1
    if next_order > _MAX_SORT_ORDER:
        raise InvalidLocationOrder("Location order is full")
    return next_order


async def reorder_squad_locations(
    db: AsyncSession,
    squad_id: str,
    expected_location_ids: list[int],
    location_ids: list[int],
) -> list[SquadLocation]:
    await lock_squad_order(db)
    rows = list(
        (
            await db.execute(
                select(SquadLocation)
                .where(SquadLocation.squad_id == squad_id)
                .order_by(SquadLocation.sort_order, SquadLocation.id)
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )
    current_ids = [row.id for row in rows]
    if not rows:
        squad_exists = await db.scalar(
            select(SquadDisplayOrder.squad_id).where(
                SquadDisplayOrder.squad_id == squad_id
            )
        )
        if squad_exists is None:
            raise StaleLocationOrder("Unknown or stale squad")
    if len(set(location_ids)) != len(location_ids) or len(set(expected_location_ids)) != len(
        expected_location_ids
    ):
        raise InvalidLocationOrder("Location order contains duplicate ids")
    if set(location_ids) != set(current_ids):
        raise StaleLocationOrder("Location order is stale or incomplete")
    if expected_location_ids != current_ids:
        raise StaleLocationOrder("Location order changed concurrently")

    rows_by_id = {row.id: row for row in rows}
    for position, location_id in enumerate(location_ids):
        rows_by_id[location_id].sort_order = position
    await db.commit()
    return list(
        (
            await db.execute(
                select(SquadLocation)
                .where(SquadLocation.id.in_(location_ids))
                .order_by(SquadLocation.sort_order, SquadLocation.id)
            )
        )
        .scalars()
        .all()
    )
