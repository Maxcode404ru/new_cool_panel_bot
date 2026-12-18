from fastapi import APIRouter, HTTPException, Response, status

from app.schemas.plan_location import FlagRead
from app.services.flags import (
    flag_catalog,
    flag_svg,
    is_valid_flag_code,
    normalize_flag_code,
)

router = APIRouter(prefix="/flags", tags=["flags"])

_FLAG_HEADERS = {
    "Cache-Control": "public, max-age=31536000, immutable",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
}


@router.get("", response_model=list[FlagRead])
async def list_flags():
    return [FlagRead(code=flag.code, name=flag.name) for flag in flag_catalog()]


@router.get("/{code}.svg")
async def get_flag_svg(code: str):
    code = normalize_flag_code(code)
    if not is_valid_flag_code(code):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="flag_not_found")
    content = flag_svg(code)
    if content is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="flag_not_found")
    return Response(content=content, media_type="image/svg+xml", headers=_FLAG_HEADERS)
