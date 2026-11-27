from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, CurrentUser
from app.models import ExternalLogin, User
from app.services import account_merge
from app.services.external_auth.providers import PROVIDER_NAMES

router = APIRouter(prefix="/me/integrations", tags=["me-integrations"])


class IntegrationStatus(BaseModel):
    provider: str
    connected: bool
    email: str | None = None
    display_name: str | None = None


@router.get("", response_model=list[IntegrationStatus])
async def list_integrations(current_user: User = CurrentUser, db: AsyncSession = DB) -> list[IntegrationStatus]:
    result = await db.execute(select(ExternalLogin).where(ExternalLogin.user_id == current_user.id))
    by_provider = {row.provider: row for row in result.scalars().all()}

    out: list[IntegrationStatus] = []
    for provider in PROVIDER_NAMES:
        if provider == "telegram":
            out.append(IntegrationStatus(provider="telegram", connected=current_user.telegram_id is not None))
            continue
        row = by_provider.get(provider)
        out.append(IntegrationStatus(
            provider=provider,
            connected=row is not None,
            email=row.email if row else None,
            display_name=row.display_name if row else None,
        ))
    return out


class MergeConfirmBody(BaseModel):
    challenge_token: str


class MergeConfirmResponse(BaseModel):
    result: str = "merged"
    canonical_user_id: int


@router.post("/merge/confirm", response_model=MergeConfirmResponse)
async def confirm_merge(
    body: MergeConfirmBody, current_user: User = CurrentUser, db: AsyncSession = DB
) -> MergeConfirmResponse:
    try:
        merge = await account_merge.execute_merge(db, body.challenge_token, current_user.id)
    except account_merge.MergeError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.code)
    return MergeConfirmResponse(canonical_user_id=merge.canonical_user_id)
