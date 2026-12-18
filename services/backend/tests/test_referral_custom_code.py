import pytest
from sqlalchemy import select

from app.models import ReferralCode
from app.services.user.referrals import set_custom_referral_code


@pytest.mark.parametrize(
    "reserved",
    (
        "LOGINAB12CD34",
        "loginab12cd34",
        "LoginAb12Cd34",
        "LOGINABC",
        "login",
    ),
)
async def test_custom_referral_code_rejects_reserved_login_prefix(db, make_user, reserved):
    user = await make_user()
    original = user.referral_code

    assert await set_custom_referral_code(db, user, reserved) == (False, "invalid_format")

    await db.refresh(user)
    assert user.referral_code == original
    custom = await db.scalar(
        select(ReferralCode).where(
            ReferralCode.user_id == user.id,
            ReferralCode.kind == "custom",
        )
    )
    assert custom is None


@pytest.mark.parametrize("accepted", ("ABC", "TEST2345", "ABCLOGIN", "A" * 20))
async def test_custom_referral_code_keeps_accepting_valid_codes(db, make_user, accepted):
    user = await make_user()

    assert await set_custom_referral_code(db, user, accepted.lower()) == (True, "ok")

    await db.refresh(user)
    assert user.referral_code == accepted
    custom = await db.scalar(
        select(ReferralCode).where(
            ReferralCode.user_id == user.id,
            ReferralCode.kind == "custom",
        )
    )
    assert custom is not None
    assert custom.code == accepted


async def test_custom_referral_code_allows_legacy_same_code_patch(db, make_user):
    user = await make_user(referral_code="LOGINABC")

    assert await set_custom_referral_code(db, user, "LOGINABC") == (True, "ok")

    await db.refresh(user)
    assert user.referral_code == "LOGINABC"


async def test_custom_referral_code_allows_restoring_legacy_auto_code(db, make_user):
    user = await make_user(referral_code="LOGINXYZ")
    auto = await db.scalar(
        select(ReferralCode).where(
            ReferralCode.user_id == user.id,
            ReferralCode.kind == "auto",
        )
    )
    auto.code = "LOGINXYZ"
    await db.commit()
    await db.refresh(user)

    assert await set_custom_referral_code(db, user, "TEST2345") == (True, "ok")
    assert await set_custom_referral_code(db, user, "LOGINXYZ") == (True, "ok")

    await db.refresh(user)
    assert user.referral_code == "LOGINXYZ"
    custom = await db.scalar(
        select(ReferralCode).where(
            ReferralCode.user_id == user.id,
            ReferralCode.kind == "custom",
        )
    )
    assert custom is None


async def test_patch_referral_code_rejects_login_prefix_with_existing_contract(
    client, db, make_user, cabinet_auth
):
    user = await make_user()
    original = user.referral_code

    response = await client.patch(
        "/api/me/referral/code",
        headers=cabinet_auth(user),
        json={"code": "loginAB12CD34"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "success": False,
        "reason": "invalid_format",
        "referral_code": original,
    }
    await db.refresh(user)
    assert user.referral_code == original


async def test_patch_referral_code_accepts_bot_referral_code(
    client, db, make_user, cabinet_auth
):
    user = await make_user()

    response = await client.patch(
        "/api/me/referral/code",
        headers=cabinet_auth(user),
        json={"code": "TEST2345"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "success": True,
        "reason": "ok",
        "referral_code": "TEST2345",
    }
    await db.refresh(user)
    assert user.referral_code == "TEST2345"
