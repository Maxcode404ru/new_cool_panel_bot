from fastapi import APIRouter
from pydantic import BaseModel

from app.config import settings

router = APIRouter(prefix="/version", tags=["system"])


class PublicVersionOut(BaseModel):
    backend: str


@router.get("", response_model=PublicVersionOut)
async def get_public_version() -> PublicVersionOut:
    return PublicVersionOut(backend=settings.app_version)
