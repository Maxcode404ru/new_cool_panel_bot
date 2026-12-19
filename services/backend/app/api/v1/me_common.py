from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import resolve_session_user
from app.models import User
from app.services import user_service

_PAGE_SIZES = (10, 20, 50)


async def _get_session_user(db: AsyncSession, session: dict) -> User:
    user = await resolve_session_user(db, session)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if await user_service.refresh_ban_state(db, user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=user_service.ban_detail(user))
    user.last_activity_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(user)
    return user


async def _get_and_lock_session_user(db: AsyncSession, session: dict) -> User:
    unlocked = await resolve_session_user(db, session)
    if not unlocked:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    # Unbanning can commit, so do it before acquiring the financial lock.
    if await user_service.refresh_ban_state(db, unlocked):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=user_service.ban_detail(unlocked))
    from app.services.subscription_segments import lock_accounting
    await lock_accounting(db)
    result = await db.execute(
        select(User).where(User.id == unlocked.id).with_for_update().execution_options(populate_existing=True)
    )
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if user.merged_into_user_id is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="account_changed_retry")
    from app.services.user.moderation import is_ban_active
    if is_ban_active(user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=user_service.ban_detail(user))
    user.last_activity_at = datetime.now(timezone.utc)
    return user
