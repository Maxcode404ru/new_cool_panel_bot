from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Privilege, PrivilegePlanDiscount, User
from app.services import user_notify


async def resolve_privilege_discount_percent(
    db: AsyncSession, user: User, plan_id: int, period_id: int | None
) -> int:
    result = await db.execute(
        select(PrivilegePlanDiscount).where(
            PrivilegePlanDiscount.privilege_id == user.privilege_id,
            PrivilegePlanDiscount.plan_id == plan_id,
        )
    )
    row = result.scalar_one_or_none()
    if row is None:
        return 0
    if row.period_ids and period_id is not None and period_id not in row.period_ids:
        return 0
    return row.discount_percent


async def resolve_and_apply_privilege_auto_assign(db: AsyncSession, user: User, topup_amount: Decimal) -> None:
    candidates_result = await db.execute(
        select(Privilege)
        .where(Privilege.auto_assign_min_topup.isnot(None), Privilege.auto_assign_min_topup <= topup_amount)
        .order_by(Privilege.auto_assign_min_topup.desc())
        .limit(1)
    )
    best_candidate = candidates_result.scalar_one_or_none()
    if best_candidate is None:
        return

    current_result = await db.execute(select(Privilege).where(Privilege.id == user.privilege_id))
    current = current_result.scalar_one_or_none()
    if current is None:
        return

    if current.is_default:
        current_rank = Decimal("-1")
    elif current.auto_assign_min_topup is None:
        return
    else:
        current_rank = current.auto_assign_min_topup

    if best_candidate.auto_assign_min_topup <= current_rank:
        return

    old_privilege = current
    user.privilege_id = best_candidate.id
    await db.commit()
    await user_notify.notify_privilege_changed(db, user, old_privilege, best_candidate)


def grant_personal_discount(
    user: User, percent: int, plan_id: int | None, expires_at: datetime | None,
) -> None:
    user.active_discount_percent = percent
    user.active_discount_plan_id = plan_id
    user.active_discount_expires_at = expires_at
    user.active_discount_promo_code = None


async def set_user_privilege(db: AsyncSession, user: User, privilege: Privilege) -> None:
    if user.privilege_id == privilege.id:
        return
    old_result = await db.execute(select(Privilege).where(Privilege.id == user.privilege_id))
    old_privilege = old_result.scalar_one_or_none()
    user.privilege_id = privilege.id
    await db.commit()
    await db.refresh(user)
    if old_privilege is not None:
        await user_notify.notify_privilege_changed(db, user, old_privilege, privilege)
