import hmac
from typing import Literal

from fastapi import APIRouter, Header, HTTPException, Query, Response, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB
from app.config import settings
from app.services import branding
from app.services.qr import generate_qr_png

router = APIRouter(tags=["branding"])


def _is_internal_request(value: str | None) -> bool:
    if not value or not value.isascii():
        return False
    return hmac.compare_digest(value, settings.internal_api_key)


class PublicBrandingResponse(BaseModel):
    name: str
    logo_url: str | None
    logo_revision: int | None
    public_origin: str | None
    theme: Literal["auto", "light", "dark"]
    background: Literal["off", "starfield", "constellation"]
    accent_color: str
    accent_mid_color: str
    accent_bright_color: str
    font: Literal["geist-sans", "geist-mono", "geist-serif", "geist-pixel", "custom"]
    custom_font_url: str | None
    custom_font_revision: int | None
    support_url: str | None
    news_channel_url: str | None


@router.get("/branding", response_model=PublicBrandingResponse)
async def get_public_branding(db: AsyncSession = DB) -> PublicBrandingResponse:
    return PublicBrandingResponse(**await branding.get_public_branding(db))


@router.get("/branding/logo")
async def get_public_brand_logo(
    revision: int = Query(..., ge=1), db: AsyncSession = DB
) -> Response:
    image = await branding.get_brand_logo(db, revision)
    if image is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="brand_logo_not_found")
    return Response(
        content=image,
        media_type="image/png",
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/branding/font")
async def get_public_brand_font(
    revision: int = Query(..., ge=1), db: AsyncSession = DB
) -> Response:
    font = await branding.get_brand_font(db, revision)
    if font is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="brand_font_not_found")
    return Response(
        content=font,
        media_type="font/woff2",
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/branding/qr")
async def get_branded_qr(
    data: str = Query(..., min_length=1, max_length=2048),
    theme: Literal["light", "dark", "auto"] | None = Query(None),
    x_internal_key: str | None = Header(None, alias="X-Internal-Key"),
) -> Response:
    if theme in (None, "auto"):
        theme = "light" if _is_internal_request(x_internal_key) else branding.get_qr_theme()
        if theme not in ("light", "dark"):
            theme = "light"
    try:
        image = generate_qr_png(data, theme=theme)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="qr_data_required") from exc
    return Response(
        content=image,
        media_type="image/png",
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
