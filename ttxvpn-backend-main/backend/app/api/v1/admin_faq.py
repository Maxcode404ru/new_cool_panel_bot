from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, AdminAuth
from app.models import Faq

router = APIRouter(prefix="/admin/faq", tags=["admin-faq"])


class AdminFaqBase(BaseModel):
    question_ru: str
    question_en: str
    answer_ru: str
    answer_en: str
    sort_order: int = 0
    is_active: bool = True


class AdminFaqCreate(AdminFaqBase):
    pass


class AdminFaqUpdate(BaseModel):
    question_ru: str | None = None
    question_en: str | None = None
    answer_ru: str | None = None
    answer_en: str | None = None
    sort_order: int | None = None
    is_active: bool | None = None


class AdminFaq(AdminFaqBase):
    id: int


def _to_admin_faq(f: Faq) -> AdminFaq:
    return AdminFaq(
        id=f.id, question_ru=f.question_ru, question_en=f.question_en,
        answer_ru=f.answer_ru, answer_en=f.answer_en, sort_order=f.sort_order, is_active=f.is_active,
    )


async def _load_faq(db: AsyncSession, faq_id: int) -> Faq:
    faq = await db.get(Faq, faq_id)
    if not faq:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="FAQ item not found")
    return faq


@router.get("", response_model=list[AdminFaq], dependencies=[AdminAuth])
async def list_admin_faq(db: AsyncSession = DB):
    result = await db.execute(select(Faq).order_by(Faq.sort_order, Faq.id))
    return [_to_admin_faq(f) for f in result.scalars().all()]


@router.post("", response_model=AdminFaq, status_code=status.HTTP_201_CREATED, dependencies=[AdminAuth])
async def create_admin_faq(body: AdminFaqCreate, db: AsyncSession = DB):
    faq = Faq(**body.model_dump())
    db.add(faq)
    await db.commit()
    await db.refresh(faq)
    return _to_admin_faq(faq)


@router.patch("/{faq_id}", response_model=AdminFaq, dependencies=[AdminAuth])
async def update_admin_faq(faq_id: int, body: AdminFaqUpdate, db: AsyncSession = DB):
    faq = await _load_faq(db, faq_id)
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(faq, field, value)
    await db.commit()
    await db.refresh(faq)
    return _to_admin_faq(faq)


@router.delete("/{faq_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[AdminAuth])
async def delete_admin_faq(faq_id: int, db: AsyncSession = DB):
    faq = await _load_faq(db, faq_id)
    await db.delete(faq)
    await db.commit()
