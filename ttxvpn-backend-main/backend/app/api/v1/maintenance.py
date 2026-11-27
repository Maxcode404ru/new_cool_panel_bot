from datetime import datetime

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB
from app.services.maintenance import get_public_maintenance_status

router = APIRouter(prefix="/maintenance", tags=["maintenance"])


class PublicMaintenanceStatus(BaseModel):
    active: bool
    mode: str
    message: str | None
    ends_at: datetime | None
    updated_at: datetime | None


@router.get("", response_model=PublicMaintenanceStatus)
async def get_maintenance_status(
    lang: str = Query(default="ru", pattern="^(ru|en)$"),
    db: AsyncSession = DB,
) -> PublicMaintenanceStatus:
    status = await get_public_maintenance_status(db, lang)
    return PublicMaintenanceStatus(
        active=status.active,
        mode=status.mode,
        message=status.message,
        ends_at=status.ends_at,
        updated_at=status.updated_at,
    )
