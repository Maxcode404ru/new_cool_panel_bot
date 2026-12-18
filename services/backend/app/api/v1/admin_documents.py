from datetime import datetime

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, AdminAuth
from app.models import Document

router = APIRouter(prefix="/admin/documents", tags=["admin-documents"])

_SLUG_RE_MSG = "slug must be lowercase letters, digits and hyphens only"


class AdminDocumentBase(BaseModel):
    name_ru: str
    name_en: str
    body_ru: str = ""
    body_en: str = ""
    sort_order: int = 0


class AdminDocumentCreate(AdminDocumentBase):
    slug: str


class AdminDocumentUpdate(BaseModel):
    name_ru: str | None = None
    name_en: str | None = None
    body_ru: str | None = None
    body_en: str | None = None
    sort_order: int | None = None


class AdminDocument(AdminDocumentBase):
    id: int
    slug: str
    is_default: bool
    updated_at: datetime


def _validate_slug(slug: str) -> None:
    import re

    if not re.match(r"^[a-z0-9-]{1,64}$", slug):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, _SLUG_RE_MSG)


def _to_admin_document(d: Document) -> AdminDocument:
    return AdminDocument(
        id=d.id, slug=d.slug, name_ru=d.name_ru, name_en=d.name_en,
        body_ru=d.body_ru, body_en=d.body_en, is_default=d.is_default,
        sort_order=d.sort_order, updated_at=d.updated_at,
    )


async def _load_document(db: AsyncSession, document_id: int) -> Document:
    document = await db.get(Document, document_id)
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return document


@router.get("", response_model=list[AdminDocument], dependencies=[AdminAuth])
async def list_admin_documents(db: AsyncSession = DB):
    result = await db.execute(select(Document).order_by(Document.sort_order, Document.id))
    return [_to_admin_document(d) for d in result.scalars().all()]


@router.post("", response_model=AdminDocument, status_code=status.HTTP_201_CREATED, dependencies=[AdminAuth])
async def create_admin_document(body: AdminDocumentCreate, db: AsyncSession = DB):
    _validate_slug(body.slug)
    existing = (await db.execute(select(Document).where(Document.slug == body.slug))).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Document slug already exists")

    document = Document(
        slug=body.slug, name_ru=body.name_ru, name_en=body.name_en,
        body_ru=body.body_ru, body_en=body.body_en, is_default=False, sort_order=body.sort_order,
    )
    db.add(document)
    await db.commit()
    await db.refresh(document)
    return _to_admin_document(document)


@router.patch("/{document_id}", response_model=AdminDocument, dependencies=[AdminAuth])
async def update_admin_document(document_id: int, body: AdminDocumentUpdate, db: AsyncSession = DB):
    document = await _load_document(db, document_id)
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(document, field, value)
    await db.commit()
    await db.refresh(document)
    return _to_admin_document(document)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[AdminAuth])
async def delete_admin_document(document_id: int, db: AsyncSession = DB):
    document = await _load_document(db, document_id)
    if document.is_default:
        raise HTTPException(status.HTTP_409_CONFLICT, "Cannot delete a default document")
    await db.delete(document)
    await db.commit()
