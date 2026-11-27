from datetime import datetime
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB
from app.config import settings
from app.models import Broadcast, Document, Faq, MediaAsset
from app.services.information_visibility import get_information_visibility

router = APIRouter(prefix="/information", tags=["information"])


class InformationVisibilityOut(BaseModel):
    news: bool
    faq: bool
    documents: bool


@router.get("/visibility", response_model=InformationVisibilityOut)
async def get_public_information_visibility(db: AsyncSession = DB) -> InformationVisibilityOut:
    visibility = await get_information_visibility(db)
    return InformationVisibilityOut(
        news=visibility.news,
        faq=visibility.faq,
        documents=visibility.documents,
    )


async def _require_section(db: AsyncSession, section: str) -> None:
    visibility = await get_information_visibility(db)
    if not getattr(visibility, section):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="information_section_disabled")


# ─── News ────────────────────────────────────────────────────────────────────

class NewsItem(BaseModel):
    id: int
    body_markdown: str
    media_asset_id: int | None
    sent_at: datetime
    edited_at: datetime | None


def _published_news():
    return (Broadcast.status == "sent", Broadcast.deleted_at.is_(None))


def _news_item(broadcast: Broadcast) -> NewsItem:
    return NewsItem(
        id=broadcast.id, body_markdown=broadcast.body_markdown, media_asset_id=broadcast.media_asset_id,
        sent_at=broadcast.sent_at, edited_at=broadcast.edited_at,
    )


@router.get("/news", response_model=list[NewsItem])
async def get_news(page: int = Query(default=1, ge=1), page_size: int = Query(default=20, ge=1, le=100), db: AsyncSession = DB):
    await _require_section(db, "news")
    result = await db.execute(
        select(Broadcast)
        .where(*_published_news())
        .order_by(Broadcast.sent_at.desc(), Broadcast.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return [_news_item(b) for b in result.scalars().all()]


@router.get("/news/{broadcast_id}", response_model=NewsItem)
async def get_news_item(broadcast_id: int, db: AsyncSession = DB):
    await _require_section(db, "news")
    result = await db.execute(select(Broadcast).where(Broadcast.id == broadcast_id, *_published_news()))
    broadcast = result.scalar_one_or_none()
    if broadcast is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="News item not found")
    return _news_item(broadcast)


@router.get("/media/{media_asset_id}")
async def get_information_media(media_asset_id: int, db: AsyncSession = DB):
    await _require_section(db, "news")
    asset = await db.scalar(
        select(MediaAsset).where(
            MediaAsset.id == media_asset_id,
            select(Broadcast.id)
            .where(Broadcast.media_asset_id == MediaAsset.id, *_published_news())
            .exists(),
        )
    )
    if asset is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media not found")
    return Response(content=asset.data, media_type=asset.content_type)


# ─── FAQ ─────────────────────────────────────────────────────────────────────

class FaqItem(BaseModel):
    id: int
    question: str
    answer: str


@router.get("/faq", response_model=list[FaqItem])
async def get_faq(lang: str = Query(default="ru"), db: AsyncSession = DB):
    await _require_section(db, "faq")
    result = await db.execute(select(Faq).where(Faq.is_active.is_(True)).order_by(Faq.sort_order, Faq.id))
    is_en = lang == "en"
    return [
        FaqItem(
            id=f.id,
            question=f.question_en if is_en else f.question_ru,
            answer=f.answer_en if is_en else f.answer_ru,
        )
        for f in result.scalars().all()
    ]


# ─── Documents ───────────────────────────────────────────────────────────────

class DocumentListItem(BaseModel):
    slug: str
    name: str
    url: str


class DocumentDetail(BaseModel):
    slug: str
    name: str
    body: str
    updated_at: datetime


@router.get("/documents", response_model=list[DocumentListItem])
async def list_documents(lang: str = Query(default="ru"), db: AsyncSession = DB):
    await _require_section(db, "documents")
    result = await db.execute(select(Document).order_by(Document.sort_order, Document.id))
    is_en = lang == "en"
    public_origin = settings.get_public_site_origin()
    return [
        DocumentListItem(
            slug=d.slug,
            name=d.name_en if is_en else d.name_ru,
            url=f"{public_origin}/information?{urlencode({'tab': 'documents', 'document': d.slug})}",
        )
        for d in result.scalars().all()
    ]


@router.get("/documents/{slug}", response_model=DocumentDetail)
async def get_document(slug: str, lang: str = Query(default="ru"), db: AsyncSession = DB):
    visibility = await get_information_visibility(db)
    if not visibility.documents and slug not in {"terms", "privacy"}:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="information_section_disabled")
    result = await db.execute(select(Document).where(Document.slug == slug))
    document = result.scalar_one_or_none()
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    is_en = lang == "en"
    return DocumentDetail(
        slug=document.slug,
        name=document.name_en if is_en else document.name_ru,
        body=document.body_en if is_en else document.body_ru,
        updated_at=document.updated_at,
    )
