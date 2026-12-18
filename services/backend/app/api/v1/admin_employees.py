from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AdminAuth, DB
from app.config import settings
from app.models import AdminEmployee, Campaign, User
from app.schemas.admin import AdminOkResponse
from app.services import admin_permissions, telegram_auth

router = APIRouter(prefix="/admin/employees", tags=["admin", "admin-employees"])

RoleKey = Literal["admin", "analyst", "developer", "support", "partner"]


class AdminEmployeeOut(BaseModel):
    user_id: int | None
    telegram_id: int | None
    username: str | None
    first_name: str | None
    last_name: str | None
    role: str
    permissions: list[str]
    campaign_ids: list[int] | None
    is_owner: bool
    created_at: datetime | None
    updated_at: datetime | None


class RolePresetOut(BaseModel):
    key: str
    permissions: list[str]
    campaign_scoped: bool


class EmployeeRolesOut(BaseModel):
    roles: list[RolePresetOut]
    permissions: list[str]


class AdminEmployeeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: int | None = Field(default=None, ge=1)
    telegram_id: int | None = None
    role: RoleKey
    permissions: list[str] | None = None
    campaign_ids: list[int] | None = None

    @model_validator(mode="after")
    def require_one_identity(self):
        if (self.user_id is None) == (self.telegram_id is None):
            raise ValueError("employee_identity_required")
        return self


class AdminEmployeeUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: RoleKey | None = None
    permissions: list[str] | None = None
    campaign_ids: list[int] | None = None


def _employee_out(employee: AdminEmployee, user: User) -> AdminEmployeeOut:
    campaign_ids = employee.campaign_ids if isinstance(employee.campaign_ids, list) else None
    return AdminEmployeeOut(
        user_id=employee.user_id,
        telegram_id=user.telegram_id,
        username=user.username,
        first_name=user.first_name,
        last_name=user.last_name,
        role=employee.role,
        permissions=admin_permissions.effective_permissions(employee),
        campaign_ids=list(campaign_ids) if campaign_ids is not None else None,
        is_owner=False,
        created_at=employee.created_at,
        updated_at=employee.updated_at,
    )


def _owner_out(user: User | None, owner_telegram_id: int | None) -> AdminEmployeeOut:
    return AdminEmployeeOut(
        user_id=user.id if user is not None else None,
        telegram_id=owner_telegram_id,
        username=user.username if user else None,
        first_name=user.first_name if user else None,
        last_name=user.last_name if user else None,
        role="owner",
        permissions=["*"],
        campaign_ids=None,
        is_owner=True,
        created_at=None,
        updated_at=None,
    )


def _validate_permissions(values: list[str] | None) -> list[str] | None:
    if values is None:
        return None
    try:
        return admin_permissions.validate_permissions(values)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc


async def _validate_campaign_scope(
    db: AsyncSession, role: str, campaign_ids: list[int] | None,
) -> list[int] | None:
    if campaign_ids is None:
        return None
    if role != "partner":
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail="campaign_scope_not_applicable",
        )
    if len(campaign_ids) != len(set(campaign_ids)) or any(campaign_id <= 0 for campaign_id in campaign_ids):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail="campaign_scope_invalid",
        )
    if campaign_ids:
        existing = set((await db.scalars(
            select(Campaign.id).where(Campaign.id.in_(campaign_ids))
        )).all())
        if existing != set(campaign_ids):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, detail="campaign_scope_invalid",
            )
    return list(campaign_ids)


async def _is_owner_user(user: User) -> bool:
    return user.telegram_id is not None and telegram_auth.is_admin_telegram_id(user.telegram_id)


@router.get("", response_model=list[AdminEmployeeOut], dependencies=[AdminAuth])
async def list_admin_employees(db: AsyncSession = DB):
    rows = (await db.execute(
        select(AdminEmployee, User)
        .join(User, User.id == AdminEmployee.user_id)
        .order_by(AdminEmployee.user_id)
    )).all()
    owner_telegram_id = telegram_auth.parse_owner_id(settings.owner_id)
    items: list[AdminEmployeeOut] = []
    if owner_telegram_id is not None:
        owner = await db.scalar(select(User).where(User.telegram_id == owner_telegram_id))
        items.append(_owner_out(owner, owner_telegram_id))
    items.extend(_employee_out(employee, user) for employee, user in rows)
    return items


@router.get("/roles", response_model=EmployeeRolesOut, dependencies=[AdminAuth])
async def get_admin_employee_roles():
    catalog = admin_permissions.roles_catalog()
    return EmployeeRolesOut(
        roles=[RolePresetOut(**role) for role in catalog["roles"]],
        permissions=catalog["permissions"],
    )


@router.post("", response_model=AdminEmployeeOut, status_code=status.HTTP_201_CREATED, dependencies=[AdminAuth])
async def create_admin_employee(body: AdminEmployeeCreate, db: AsyncSession = DB):
    if body.user_id is not None:
        target_user = await db.get(User, body.user_id)
    else:
        target_user = await db.scalar(select(User).where(User.telegram_id == body.telegram_id))
    if target_user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="employee_user_not_found")
    if await _is_owner_user(target_user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="owner_access_immutable")
    if await db.get(AdminEmployee, target_user.id) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="employee_already_exists")

    permissions = _validate_permissions(body.permissions)
    campaign_ids = await _validate_campaign_scope(db, body.role, body.campaign_ids)
    employee = AdminEmployee(
        user_id=target_user.id,
        role=body.role,
        permissions=permissions,
        campaign_ids=campaign_ids,
    )
    db.add(employee)
    await db.commit()
    await db.refresh(employee)
    return _employee_out(employee, target_user)


@router.patch("/{user_id}", response_model=AdminEmployeeOut, dependencies=[AdminAuth])
async def update_admin_employee(user_id: int, body: AdminEmployeeUpdate, db: AsyncSession = DB):
    target_user = await db.get(User, user_id)
    if target_user is not None and await _is_owner_user(target_user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="owner_access_immutable")
    employee = await db.scalar(
        select(AdminEmployee).where(AdminEmployee.user_id == user_id)
        .with_for_update().execution_options(populate_existing=True)
    )
    if employee is None or target_user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="employee_not_found")

    fields = body.model_fields_set
    if "role" in fields and body.role is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="invalid_admin_role")
    target_role = body.role if "role" in fields and body.role is not None else employee.role

    if "permissions" in fields:
        employee.permissions = _validate_permissions(body.permissions)
    elif "role" in fields:
        employee.permissions = None

    if "campaign_ids" in fields:
        employee.campaign_ids = await _validate_campaign_scope(db, target_role, body.campaign_ids)
    elif target_role != "partner":
        employee.campaign_ids = None

    employee.role = target_role
    await db.commit()
    await db.refresh(employee)
    return _employee_out(employee, target_user)


@router.delete("/{user_id}", response_model=AdminOkResponse, dependencies=[AdminAuth])
async def delete_admin_employee(user_id: int, db: AsyncSession = DB):
    target_user = await db.get(User, user_id)
    if target_user is not None and await _is_owner_user(target_user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="owner_access_immutable")
    employee = await db.get(AdminEmployee, user_id)
    if employee is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="employee_not_found")
    await db.delete(employee)
    await db.commit()
    return AdminOkResponse()
