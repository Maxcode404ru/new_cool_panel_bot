import asyncio

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, CurrentUser, reject_banned_user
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
    await reject_banned_user(db, current_user)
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
    await reject_banned_user(db, current_user)
    user_id = current_user.id
    for attempt in range(3):
        try:
            merge = await account_merge.execute_merge(db, body.challenge_token, user_id)
            return MergeConfirmResponse(canonical_user_id=merge.canonical_user_id)
        except account_merge.MergeError as exc:
            if exc.code == "user_banned":
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=exc.code) from exc
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.code) from exc
        except DBAPIError as exc:
            cause = exc.orig
            code = getattr(cause, "sqlstate", None) or getattr(getattr(cause, "__cause__", None), "sqlstate", None)
            if code != "40P01":
                raise
            await db.rollback()
            if attempt == 2:
                raise HTTPException(status_code=503, detail="account_merge_conflict") from exc
            await asyncio.sleep(0.05 * (attempt + 1))
