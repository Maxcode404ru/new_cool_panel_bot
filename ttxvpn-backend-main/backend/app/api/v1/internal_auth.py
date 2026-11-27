from fastapi import APIRouter
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, InternalAuth
from app.schemas.auth import TelegramLoginCodeConfirmRequest, TelegramLoginCodeConfirmResponse
from app.services import telegram_login_code

router = APIRouter(prefix="/internal/auth", tags=["internal-auth"])


@router.post(
    "/telegram/login-code/confirm",
    response_model=TelegramLoginCodeConfirmResponse,
    dependencies=[InternalAuth],
)
async def confirm_telegram_login_code(
    body: TelegramLoginCodeConfirmRequest, db: AsyncSession = DB
) -> TelegramLoginCodeConfirmResponse:
    reason, user = await telegram_login_code.confirm_login_code(db, body.code, body.telegram_id)
    if reason == "confirmed":
        return TelegramLoginCodeConfirmResponse(status="confirmed")
    return TelegramLoginCodeConfirmResponse(
        status="error",
        reason=reason,
        ban_reason=user.ban_reason if user else None,
        ban_until=user.ban_until if user else None,
    )
