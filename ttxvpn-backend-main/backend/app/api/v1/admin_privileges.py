from decimal import Decimal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import DB, AdminAuth
from app.models import Plan, Privilege, PrivilegePlanDiscount, User

router = APIRouter(prefix="/admin/privileges", tags=["admin-privileges"])


class AdminPrivilegePlanDiscount(BaseModel):
    plan_id: int
    discount_percent: int
    period_ids: list[int] = []


class AdminPrivilegeBase(BaseModel):
    name: str
    auto_assign_min_topup: Decimal | None = None
    sort_order: int = 0
    plan_discounts: list[AdminPrivilegePlanDiscount] = []


class AdminPrivilegeCreate(AdminPrivilegeBase):
    pass


class AdminPrivilegeUpdate(BaseModel):
    name: str | None = None
    auto_assign_min_topup: Decimal | None = None
    sort_order: int | None = None
    plan_discounts: list[AdminPrivilegePlanDiscount] | None = None


class AdminPrivilege(AdminPrivilegeBase):
    id: int
    is_default: bool
    user_count: int


def _validate_plan_discounts(discounts: list[AdminPrivilegePlanDiscount]) -> None:
    for d in discounts:
        if not (1 <= d.discount_percent <= 100):
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, f"discount_percent must be 1-100 (plan {d.plan_id})"
            )
    plan_ids = [d.plan_id for d in discounts]
    if len(plan_ids) != len(set(plan_ids)):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "duplicate plan_id in plan_discounts")


async def _validate_plan_refs(db: AsyncSession, discounts: list[AdminPrivilegePlanDiscount]) -> None:
    for d in discounts:
        if await db.get(Plan, d.plan_id) is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Plan {d.plan_id} not found")


async def _load_privilege(db: AsyncSession, privilege_id: int) -> Privilege:
    result = await db.execute(
        select(Privilege).options(selectinload(Privilege.plan_discounts)).where(Privilege.id == privilege_id)
    )
    privilege = result.scalar_one_or_none()
    if not privilege:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Privilege not found")
    return privilege


async def _user_counts(db: AsyncSession) -> dict[int, int]:
    result = await db.execute(select(User.privilege_id, func.count()).group_by(User.privilege_id))
    return dict(result.all())


def _to_admin_privilege(p: Privilege, user_count: int) -> AdminPrivilege:
    return AdminPrivilege(
        id=p.id, name=p.name, is_default=p.is_default,
        auto_assign_min_topup=p.auto_assign_min_topup, sort_order=p.sort_order,
        user_count=user_count,
        plan_discounts=[
            AdminPrivilegePlanDiscount(
                plan_id=d.plan_id, discount_percent=d.discount_percent, period_ids=list(d.period_ids or []),
            )
            for d in p.plan_discounts
        ],
    )


@router.get("", response_model=list[AdminPrivilege], dependencies=[AdminAuth])
async def list_admin_privileges(db: AsyncSession = DB):
    result = await db.execute(
        select(Privilege).options(selectinload(Privilege.plan_discounts)).order_by(Privilege.sort_order, Privilege.id)
    )
    privileges = result.scalars().unique().all()
    counts = await _user_counts(db)
    return [_to_admin_privilege(p, counts.get(p.id, 0)) for p in privileges]


@router.get("/{privilege_id}", response_model=AdminPrivilege, dependencies=[AdminAuth])
async def get_admin_privilege(privilege_id: int, db: AsyncSession = DB):
    privilege = await _load_privilege(db, privilege_id)
    counts = await _user_counts(db)
    return _to_admin_privilege(privilege, counts.get(privilege.id, 0))


@router.post("", response_model=AdminPrivilege, status_code=status.HTTP_201_CREATED, dependencies=[AdminAuth])
async def create_admin_privilege(body: AdminPrivilegeCreate, db: AsyncSession = DB):
    _validate_plan_discounts(body.plan_discounts)
    await _validate_plan_refs(db, body.plan_discounts)

    privilege = Privilege(
        name=body.name, is_default=False,
        auto_assign_min_topup=body.auto_assign_min_topup, sort_order=body.sort_order,
    )
    privilege.plan_discounts = [
        PrivilegePlanDiscount(plan_id=d.plan_id, discount_percent=d.discount_percent, period_ids=d.period_ids)
        for d in body.plan_discounts
    ]
    db.add(privilege)
    await db.commit()
    await db.refresh(privilege, attribute_names=["plan_discounts"])
    return _to_admin_privilege(privilege, 0)


@router.patch("/{privilege_id}", response_model=AdminPrivilege, dependencies=[AdminAuth])
async def update_admin_privilege(privilege_id: int, body: AdminPrivilegeUpdate, db: AsyncSession = DB):
    privilege = await _load_privilege(db, privilege_id)

    if body.plan_discounts is not None:
        _validate_plan_discounts(body.plan_discounts)
        await _validate_plan_refs(db, body.plan_discounts)

    data = body.model_dump(exclude_unset=True, exclude={"plan_discounts"})
    for field, value in data.items():
        setattr(privilege, field, value)

    if body.plan_discounts is not None:
        privilege.plan_discounts = [
            PrivilegePlanDiscount(plan_id=d.plan_id, discount_percent=d.discount_percent, period_ids=d.period_ids)
            for d in body.plan_discounts
        ]

    await db.commit()
    await db.refresh(privilege, attribute_names=["plan_discounts"])
    counts = await _user_counts(db)
    return _to_admin_privilege(privilege, counts.get(privilege.id, 0))


@router.delete("/{privilege_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[AdminAuth])
async def delete_admin_privilege(privilege_id: int, db: AsyncSession = DB):
    privilege = await _load_privilege(db, privilege_id)
    if privilege.is_default:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cannot delete the default privilege")

    in_use = (await db.execute(select(User.id).where(User.privilege_id == privilege_id).limit(1))).first()
    if in_use:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Privilege has users assigned — reassign them first",
        )

    await db.delete(privilege)
    await db.commit()
