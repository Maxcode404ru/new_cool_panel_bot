from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, AdminAuth, resolve_session_user
from app.models import AdminInformationVisibility
from app.services.information_visibility import get_information_visibility

router = APIRouter(prefix="/admin/information", tags=["admin-information"])


class AdminInformationVisibilityOut(BaseModel):
    news: bool
    faq: bool
    documents: bool
    updated_at: datetime | None


class AdminInformationVisibilityUpdate(BaseModel):
    news: bool | None = None
    faq: bool | None = None
    documents: bool | None = None


@router.get("/visibility", response_model=AdminInformationVisibilityOut, dependencies=[AdminAuth])
async def get_admin_information_visibility(db: AsyncSession = DB) -> AdminInformationVisibilityOut:
    row = await db.get(AdminInformationVisibility, 1)
    snapshot = await get_information_visibility(db)
    return AdminInformationVisibilityOut(
        news=snapshot.news,
        faq=snapshot.faq,
        documents=snapshot.documents,
        updated_at=row.updated_at if row is not None else None,
    )


@router.patch("/visibility", response_model=AdminInformationVisibilityOut)
async def update_admin_information_visibility(
    body: AdminInformationVisibilityUpdate,
    db: AsyncSession = DB,
    session: dict = AdminAuth,
) -> AdminInformationVisibilityOut:
    row = await db.get(AdminInformationVisibility, 1)
    if row is None:
        current = await get_information_visibility(db)
        row = AdminInformationVisibility(
            id=1,
            news=current.news,
            faq=current.faq,
            documents=current.documents,
        )
        db.add(row)

    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(row, field, value)
    actor = await resolve_session_user(db, session)
    row.updated_by_user_id = actor.id if actor else None
    await db.commit()
    await db.refresh(row)
    return AdminInformationVisibilityOut(
        news=row.news,
        faq=row.faq,
        documents=row.documents,
        updated_at=row.updated_at,
    )
