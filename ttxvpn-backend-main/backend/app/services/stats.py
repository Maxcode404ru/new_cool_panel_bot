from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User


async def get_user_stats(db: AsyncSession) -> dict:
    result = await db.execute(
        select(
            func.count(User.id).label("total"),
            func.count(User.id).filter(User.trial_used.is_(True)).label("trial"),
            func.count(User.id).filter(User.subscription_status == "active").label("active"),
            func.count(User.id).filter(User.is_banned.is_(True)).label("banned"),
            func.coalesce(func.sum(User.balance), Decimal("0.00")).label("total_balance"),
        )
    )
    stats = result.one()

    return {
        "total": stats.total,
        "trial": stats.trial,
        "active": stats.active,
        "banned": stats.banned,
        "total_balance": Decimal(stats.total_balance),
    }
