from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, InternalAuth, reject_banned_user
from app.services import gifts, user_service

router = APIRouter(prefix="/promo", tags=["promo"])


class PromoApplyRequest(BaseModel):
    telegram_id: int
    code: str = Field(..., min_length=1, max_length=64)
    confirm: bool = False


def _gift_result_error(result: dict) -> None:
    if result.get("status") != "error":
        return
    reason = result.get("reason")
    if reason in ("plan_unavailable", "gift_review_required"):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=reason
        )
    if reason in ("gift_plan_missing", "gift_activation_failed"):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=reason)
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=reason)


@router.post("/apply", dependencies=[InternalAuth])
async def apply_promo(body: PromoApplyRequest, db: AsyncSession = DB) -> dict:
    user = await user_service.get_user_by_telegram_id(db, body.telegram_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    await reject_banned_user(db, user)

    code = body.code.strip()

    result = await user_service.apply_promo_code(db, user, code)

    if result["status"] == "invalid" and result["reason"] == "not_found":
        # The unsuccessful promo lookup locked the recipient. Start the gift
        # path with no account locks, then re-check the bot user's ban state.
        await db.commit()
        user = await user_service.get_user_by_telegram_id(db, body.telegram_id)
        if not user:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
        await reject_banned_user(db, user)
        gift_result = await gifts.apply_gift_code(
            db, user, code, confirm=body.confirm
        )
        if gift_result is not None:
            _gift_result_error(gift_result)
            return gift_result

        success, reason = await user_service.try_bind_referral(db, user, code)
        if success:
            return {"status": "success", "is_referral": True}
        if reason in ("empty", "topup_locked"):
            reason = "not_found"
        status_for_reason = "invalid" if reason in ("not_found",) else "ineligible"
        return {"status": status_for_reason, "is_referral": True, "reason": reason}

    if result["status"] == "error":
        if result["reason"] == "plan_unavailable":
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="plan_unavailable")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=result["reason"])

    return result
