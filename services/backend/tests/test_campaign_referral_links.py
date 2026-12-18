import asyncio
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.pool import NullPool
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.v1.admin_campaigns import AdminCampaignCreate, create_admin_campaign
from app.config import settings
from app.models import Campaign, ReferralCode, User
from app.services import campaigns
from app.services.user import referrals
from app.services.user.referrals import generate_unique_referral_code, set_custom_referral_code, try_bind_referral

_TEST_DB_URL = settings.database_url.rsplit("/", 1)[0] + "/ttxvpn_test"


async def _campaign(db, label: str):
    return await create_admin_campaign(
        AdminCampaignCreate(name="Campaign", label=label, bonuses=[{"type": "none"}]),
        db=db,
    )


async def test_campaign_label_cannot_conflict_with_existing_referral_code(db, make_user):
    await make_user(telegram_id=992001, referral_code="ABC23456")

    with pytest.raises(HTTPException) as conflict:
        await _campaign(db, "abc23456")
    assert conflict.value.status_code == 409
    assert conflict.value.detail == "campaign_label_conflict"


async def test_custom_referral_code_cannot_conflict_with_campaign_label(db, make_user):
    campaign = await _campaign(db, "ABCD2345")
    user = await make_user(telegram_id=992002)

    assert await set_custom_referral_code(db, user, "ABCD2345") == (False, "taken")
    await db.refresh(user)
    assert user.referral_code != "ABCD2345"
    assert campaign.label == "abcd2345"


async def test_custom_referral_code_api_reports_taken_for_campaign_link(db, client, make_user, cabinet_auth):
    await _campaign(db, "XYZ23456")
    user = await make_user(telegram_id=992003)
    response = await client.patch(
        "/api/me/referral/code", headers=cabinet_auth(user), json={"code": "XYZ23456"},
    )
    assert response.status_code == 200
    assert response.json()["success"] is False
    assert response.json()["reason"] == "taken"


async def test_auto_referral_code_generation_skips_campaign_labels(db, monkeypatch):
    await _campaign(db, "AUTO2345")
    candidates = iter(["AUTO2345", "FREE2345"])
    monkeypatch.setattr(referrals, "_generate_referral_code_candidate", lambda: next(candidates))

    assert await generate_unique_referral_code(db) == "FREE2345"


async def test_referral_binding_gives_campaign_priority_for_legacy_duplicate(db, make_user):
    await _campaign(db, "DUP23456")
    await make_user(telegram_id=992004, referral_code="DUP23456")
    referred = await make_user(telegram_id=992005)

    assert await try_bind_referral(db, referred, "DUP23456") == (False, "not_found")
    await db.refresh(referred)
    assert referred.referred_by_id is None


@pytest.mark.parametrize("label", [
    "login", "login123", "login-code", "topup_250", "pay_3_4", "c_old_label",
])
async def test_reserved_bot_payload_forms_cannot_be_campaign_labels(label):
    with pytest.raises(ValidationError):
        AdminCampaignCreate(name="Reserved", label=label, bonuses=[{"type": "none"}])


async def test_campaign_and_referral_writes_serialize_through_shared_lock(db, make_user, monkeypatch):
    user = await make_user(telegram_id=992100)
    other = await make_user(telegram_id=992101)
    engine_a = create_async_engine(_TEST_DB_URL, poolclass=NullPool)
    engine_b = create_async_engine(_TEST_DB_URL, poolclass=NullPool)
    SessionA = async_sessionmaker(engine_a, expire_on_commit=False, class_=AsyncSession)
    SessionB = async_sessionmaker(engine_b, expire_on_commit=False, class_=AsyncSession)
    try:
        # A referral code written under the shared lock blocks a conflicting campaign.
        async with SessionA() as a, SessionB() as b:
            await campaigns.acquire_campaign_link_lock(a)
            row = await a.get(User, user.id)
            row.referral_code = "RACE2345"
            a.add(ReferralCode(user_id=user.id, code="RACE2345", kind="custom"))
            await a.flush()

            async def create_campaign():
                try:
                    return await create_admin_campaign(
                        AdminCampaignCreate(
                            name="Race", label="race2345", bonuses=[{"type": "none"}],
                        ),
                        db=b,
                    )
                except HTTPException as exc:
                    return exc

            task = asyncio.create_task(create_campaign())
            await asyncio.sleep(0.2)
            assert not task.done()
            await a.commit()
            result = await task
            assert isinstance(result, HTTPException)
            assert result.status_code == 409
            assert result.detail == "campaign_label_conflict"

        # A campaign label written under the shared lock blocks a conflicting custom code.
        async with SessionA() as a, SessionB() as b:
            await campaigns.acquire_campaign_link_lock(a)
            a.add(Campaign(name="Race custom", label="racecode", bonuses=[{"type": "none"}]))
            await a.flush()

            async def update_code():
                target = await b.get(User, other.id)
                return await set_custom_referral_code(b, target, "RACECODE")

            task = asyncio.create_task(update_code())
            await asyncio.sleep(0.2)
            assert not task.done()
            await a.commit()
            result = await task
            assert result == (False, "taken")
    finally:
        await engine_a.dispose()
        await engine_b.dispose()
