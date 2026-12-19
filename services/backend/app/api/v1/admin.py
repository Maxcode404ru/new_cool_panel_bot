from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, AdminAuth
from app.services import remnawave
from app.services.health import health

router = APIRouter(prefix="/admin", tags=["admin"])


class AdminHealth(BaseModel):
    backend: bool
    bot: bool
    database: bool
    remnawave: bool


@router.get("/health", response_model=AdminHealth, dependencies=[AdminAuth])
async def get_admin_health(db: AsyncSession = DB):
    try:
        await db.execute(text("SELECT 1"))
        database_ok = True
    except Exception:
        database_ok = False

    try:
        bot_alive = await health.bot_alive_from_db(db) if database_ok else False
    except Exception:
        bot_alive = False

    return AdminHealth(
        backend=True,
        bot=bot_alive,
        database=database_ok,
        remnawave=health.remnawave_online,
    )
