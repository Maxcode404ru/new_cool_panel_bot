from fastapi import APIRouter
from pydantic import BaseModel

from app.config import settings

router = APIRouter(prefix="/version", tags=["system"])


BOT_RUNTIME_CONTRACT = "bot-runtime-v1"
SERVICE_CONTRACTS = (BOT_RUNTIME_CONTRACT,)


class PublicVersionOut(BaseModel):
    backend: str
    contracts: list[str]


@router.get("", response_model=PublicVersionOut)
async def get_public_version() -> PublicVersionOut:
    return PublicVersionOut(backend=settings.app_version, contracts=list(SERVICE_CONTRACTS))
