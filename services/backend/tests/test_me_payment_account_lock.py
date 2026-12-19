import pytest
from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.exc import DBAPIError

from app.api.v1 import me_common
from app.models import User


async def test_checkout_rejects_account_merged_before_financial_lock(db, make_user, monkeypatch):
    secondary = await make_user()
    canonical = await make_user()
    factory = async_sessionmaker(db.bind, expire_on_commit=False)

    async def resolve_then_merge(session, session_data):
        user = await session.get(User, secondary.id)
        async with factory() as concurrent:
            await concurrent.execute(update(User).where(User.id == secondary.id).values(merged_into_user_id=canonical.id))
            await concurrent.commit()
        return user

    monkeypatch.setattr(me_common, "resolve_session_user", resolve_then_merge)
    with pytest.raises(HTTPException) as exc:
        await me_common._get_and_lock_session_user(db, {})
    assert exc.value.status_code == 409 and exc.value.detail == "account_changed_retry"


async def test_checkout_retains_account_row_lock_after_ban_refresh(db, make_user, monkeypatch):
    user = await make_user()
    factory = async_sessionmaker(db.bind, expire_on_commit=False)

    async def resolve(session, session_data):
        return await session.get(User, user.id)

    async def refresh_that_commits(session, resolved):
        await session.commit()
        return False

    monkeypatch.setattr(me_common, "resolve_session_user", resolve)
    monkeypatch.setattr(me_common.user_service, "refresh_ban_state", refresh_that_commits)
    await me_common._get_and_lock_session_user(db, {})
    async with factory() as concurrent:
        with pytest.raises(DBAPIError):
            await concurrent.execute(select(User).where(User.id == user.id).with_for_update(nowait=True))
        await concurrent.rollback()
    await db.rollback()
