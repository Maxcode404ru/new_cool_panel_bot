from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.api.v1.admin_campaigns import (
    AdminCampaignCreate,
    AdminCampaignUpdate,
    create_admin_campaign,
    delete_admin_campaign,
    get_admin_campaign_statistics,
    get_admin_campaign_users,
    get_campaign_capabilities,
    list_admin_campaigns,
    update_admin_campaign,
)
from app.api.v1.external_auth import _handle_login
from app.models import (
    Campaign,
    CampaignAttribution,
    CampaignReward,
    Payment,
    Plan,
    PlanPeriod,
    Privilege,
    User,
)
from app.schemas.user import UserCreate
from app.services import telegram_login_code
from app.services.user.accounts import get_or_create_user
from app.services.user.payments import complete_balance_payment
from app.services.external_auth.providers import NormalizedIdentity
from app.services import account_merge


async def _plan(db, name: str = "campaign-plan") -> Plan:
    plan = Plan(
        name=name,
        name_ru=name,
        name_en=name,
        price=Decimal("100.00"),
        duration_days=30,
        plan_type="periodic",
        traffic_limit_bytes=50_000,
        device_limit_default=3,
        squad_ids=[],
        is_active=True,
        is_archived=False,
    )
    db.add(plan)
    await db.flush()
    return plan


async def _create_campaign(db, *, name="Spring", label="spring", bonuses=None):
    return await create_admin_campaign(
        AdminCampaignCreate(
            name=name,
            label=label,
            bonuses=bonuses or [{"type": "none"}],
        ),
        db=db,
    )


async def test_campaign_crud_normalizes_immutable_labels_and_reports_capability(db):
    campaign = await _create_campaign(
        db,
        name="  Spring launch  ",
        label="SPRING_2026",
        bonuses=[{"type": "balance", "amount_rub": "12.50"}, {"type": "discount", "percent": 3}],
    )

    assert campaign.name == "Spring launch"
    assert campaign.label == "spring_2026"
    assert campaign.bonuses[0].amount_rub == "12.50"
    assert campaign.bonuses[1].percent == 3
    assert await get_campaign_capabilities() == {"feature_version": 1}
    assert len(await list_admin_campaigns(db=db)) == 1

    with pytest.raises(HTTPException) as duplicate:
        await _create_campaign(db, label="Spring_2026")
    assert duplicate.value.status_code == 409
    assert duplicate.value.detail == "campaign_label_conflict"

    with pytest.raises(HTTPException) as immutable:
        await update_admin_campaign(
            campaign.id,
            AdminCampaignUpdate.model_validate({"label": "changed"}),
            db=db,
        )
    assert immutable.value.status_code == 422
    assert immutable.value.detail == "campaign_label_immutable"


async def test_campaign_bonus_validation_checks_active_plan_period_and_privilege(db):
    plan = await _plan(db)
    period = PlanPeriod(plan_id=plan.id, duration_days=60, price=Decimal("180.00"))
    privilege = Privilege(name="GOLD", is_default=False, sort_order=1)
    db.add_all([period, privilege])
    await db.commit()

    campaign = await _create_campaign(
        db,
        label="typed",
        bonuses=[
            {"type": "plan", "plan_id": plan.id, "duration": {"mode": "period", "period_id": period.id}},
            {"type": "privilege", "privilege_id": privilege.id},
            {"type": "cashback", "mode": "percent", "value": "10.50", "min_topup_rub": "0.00"},
        ],
    )
    assert [bonus.type for bonus in campaign.bonuses] == ["plan", "privilege", "cashback"]

    with pytest.raises(HTTPException) as exclusive_none:
        await _create_campaign(
            db,
            label="invalid-none",
            bonuses=[{"type": "none"}, {"type": "discount", "percent": 10}],
        )
    assert exclusive_none.value.status_code == 422
    assert exclusive_none.value.detail == "campaign_none_bonus_must_be_exclusive"


async def test_new_registration_snapshots_bonuses_and_repeat_start_never_rebinds(db):
    first = await _create_campaign(
        db,
        label="first",
        bonuses=[
            {"type": "balance", "amount_rub": "25.00"},
            {"type": "discount", "percent": 12},
            {"type": "cashback", "mode": "fixed", "value": "5.00", "min_topup_rub": "30.00"},
        ],
    )
    await _create_campaign(db, label="second", bonuses=[{"type": "balance", "amount_rub": "100.00"}])

    user, created = await get_or_create_user(
        db,
        UserCreate(telegram_id=997101, campaign_label="FIRST"),
    )
    assert created is True
    assert user.campaign_id == first.id
    assert user.registration_method == "telegram"
    assert user.balance == Decimal("25.00")
    attribution = await db.get(CampaignAttribution, user.id)
    assert attribution.bonus_snapshot == [
        {"type": "balance", "amount_rub": "25.00"},
        {"type": "discount", "percent": 12},
        {"type": "cashback", "mode": "fixed", "value": "5.00", "min_topup_rub": "30.00"},
    ]

    repeated, created = await get_or_create_user(
        db,
        UserCreate(telegram_id=997101, campaign_label="second"),
    )
    assert created is False
    assert repeated.campaign_id == first.id
    assert repeated.balance == Decimal("25.00")
    rewards = (await db.execute(select(CampaignReward).where(CampaignReward.user_id == user.id))).scalars().all()
    assert {reward.kind for reward in rewards} == {"balance", "discount", "cashback"}


async def test_plan_privilege_bonuses_are_granted_and_survive_campaign_deletion(
    db, monkeypatch
):
    plan = await _plan(db, "bonus-plan")
    privilege = Privilege(name="CAMPAIGN_GOLD", is_default=False, sort_order=1)
    db.add(privilege)
    await db.flush()
    campaign = await _create_campaign(
        db,
        label="plan-reward",
        bonuses=[
            {"type": "plan", "plan_id": plan.id, "duration": {"mode": "days", "days": 10}},
            {"type": "privilege", "privilege_id": privilege.id},
            {"type": "balance", "amount_rub": "3.00"},
            {"type": "cashback", "mode": "fixed", "value": "5.00", "min_topup_rub": "20.00"},
        ],
    )
    provisioned = []

    async def fake_provision(db, user, **kwargs):
        provisioned.append((user.id, kwargs["plan"].id, kwargs["expire_at"]))
        await db.commit()
        return user

    monkeypatch.setattr("app.services.user.provisioning.provision_remnawave", fake_provision)
    user, created = await get_or_create_user(
        db,
        UserCreate(telegram_id=997102, campaign_label="plan-reward"),
    )
    assert created is True
    assert user.current_plan_name == plan.name
    assert user.subscription_status == "active"
    assert user.subscription_expires_at is not None
    assert user.privilege_id == privilege.id
    assert user.balance == Decimal("3.00")
    assert provisioned and provisioned[0][1] == plan.id

    await delete_admin_campaign(campaign.id, db=db)
    await db.refresh(user)
    assert user.campaign_id is None
    assert user.current_plan_name == plan.name
    assert user.privilege_id == privilege.id
    assert await db.get(CampaignAttribution, user.id) is None
    rewards = (await db.execute(select(CampaignReward).where(CampaignReward.user_id == user.id))).scalars().all()
    assert {reward.kind for reward in rewards} == {"plan", "privilege", "balance", "cashback"}
    assert all(reward.campaign_id is None for reward in rewards)
    balance_reward = next(reward for reward in rewards if reward.kind == "balance")
    assert await db.get(Payment, balance_reward.payment_id) is not None
    cashback = next(reward for reward in rewards if reward.kind == "cashback")
    assert cashback.status == "pending"
    assert cashback.snapshot == {
        "type": "cashback",
        "mode": "fixed",
        "value": "5.00",
        "min_topup_rub": "20.00",
    }


async def test_cashback_uses_only_the_first_external_balance_topup(db):
    campaign = await _create_campaign(
        db,
        label="cashback",
        bonuses=[{"type": "cashback", "mode": "percent", "value": "10.00", "min_topup_rub": "50.00"}],
    )
    first_user, _ = await get_or_create_user(
        db,
        UserCreate(telegram_id=997103, campaign_label=campaign.label),
    )
    below = Payment(
        user_id=first_user.id,
        amount=Decimal("40.00"),
        currency="RUB",
        provider="platega",
        status="pending",
        payment_type="balance",
        payment_method="sbp",
    )
    db.add(below)
    await db.commit()
    await complete_balance_payment(db, below, "test")
    reward = await db.scalar(
        select(CampaignReward).where(CampaignReward.user_id == first_user.id, CampaignReward.kind == "cashback")
    )
    assert reward.status == "skipped"
    assert first_user.balance == Decimal("40.00")

    later = Payment(
        user_id=first_user.id,
        amount=Decimal("100.00"),
        currency="RUB",
        provider="heleket",
        status="pending",
        payment_type="balance",
        payment_method="crypto",
    )
    db.add(later)
    await db.commit()
    await complete_balance_payment(db, later, "test")
    assert first_user.balance == Decimal("140.00")

    second_user, _ = await get_or_create_user(
        db,
        UserCreate(telegram_id=997104, campaign_label=campaign.label),
    )
    exact = Payment(
        user_id=second_user.id,
        amount=Decimal("50.00"),
        currency="RUB",
        provider="moxin",
        status="pending",
        payment_type="balance",
        payment_method="sbp",
    )
    db.add(exact)
    await db.commit()
    await complete_balance_payment(db, exact, "test")
    assert second_user.balance == Decimal("55.00")
    second_reward = await db.scalar(
        select(CampaignReward).where(CampaignReward.user_id == second_user.id, CampaignReward.kind == "cashback")
    )
    assert second_reward.status == "granted"
    assert second_reward.payment_id is not None
    credit = await db.get(Payment, second_reward.payment_id)
    assert credit.provider == "campaign"
    assert credit.amount == Decimal("5.00")


async def test_login_code_can_create_first_user_with_campaign_attribution(db):
    campaign = await _create_campaign(
        db,
        label="code-login",
        bonuses=[{"type": "balance", "amount_rub": "7.00"}],
    )
    code, poll_token, _ = await telegram_login_code.create_login_code(
        db, campaign_id=campaign.id, terms_accepted=True
    )

    status, user = await telegram_login_code.confirm_login_code(db, code, 997105)
    assert status == "confirmed"
    assert user is None

    poll_status, user_id = await telegram_login_code.poll_login_code(db, poll_token)
    registered = await db.get(User, user_id)
    assert poll_status == "confirmed"
    assert registered.campaign_id == campaign.id
    assert registered.registration_method == "telegram"
    assert registered.balance == Decimal("7.00")


async def test_bot_registration_accepts_campaign_label_only_for_new_accounts(
    db, client, internal_auth
):
    campaign = await _create_campaign(db, label="bot-start", bonuses=[{"type": "none"}])
    payload = {
        "telegram_id": 997106,
        "username": "campaign_bot_user",
        "first_name": "Bot",
        "campaign_label": "BOT-START",
    }
    first = await client.post("/api/users", json=payload, headers=internal_auth)
    retry = await client.post("/api/users", json=payload | {"campaign_label": "unknown"}, headers=internal_auth)

    user = await db.scalar(select(User).where(User.telegram_id == payload["telegram_id"]))
    assert first.status_code == 200
    assert retry.status_code == 200
    assert user.campaign_id == campaign.id
    assert user.registration_method == "telegram"


async def test_mini_app_first_auth_records_campaign_label(db, client, monkeypatch):
    campaign = await _create_campaign(db, label="mini-app", bonuses=[{"type": "none"}])
    monkeypatch.setattr(
        "app.services.telegram_webapp.validate_init_data",
        lambda value: {"id": 997107, "username": "mini_user", "first_name": "Mini"},
    )

    response = await client.post(
        "/api/auth/telegram/webapp",
        json={"init_data": "signed-init-data", "campaign_label": "Mini-App", "terms_accepted": True},
    )
    user = await db.scalar(select(User).where(User.telegram_id == 997107))

    assert response.status_code == 200
    assert user.campaign_id == campaign.id
    assert user.registration_method == "telegram"


@pytest.mark.parametrize("provider", ["google", "yandex", "discord", "github"])
async def test_external_provider_first_login_records_source_and_campaign(db, provider):
    campaign = await _create_campaign(
        db,
        label=f"{provider}-first-login",
        bonuses=[{"type": "none"}],
    )
    identity = NormalizedIdentity(
        provider=provider,
        provider_subject=f"subject-{provider}",
        email=f"{provider}@example.test",
        email_verified=True,
        display_name=f"{provider} user",
        avatar_url=None,
    )

    await _handle_login(db, provider, identity, campaign_id=campaign.id, terms_accepted=True)
    user = await db.scalar(select(User).where(User.registration_method == provider))

    assert user is not None
    assert user.campaign_id == campaign.id
    attribution = await db.get(CampaignAttribution, user.id)
    assert attribution.registration_method == provider


async def test_existing_external_account_does_not_rebind_campaign_or_source(db):
    first = await _create_campaign(db, label="existing-first", bonuses=[{"type": "none"}])
    second = await _create_campaign(db, label="existing-second", bonuses=[{"type": "balance", "amount_rub": "50.00"}])
    identity = NormalizedIdentity(
        provider="google",
        provider_subject="stable-google-subject",
        email="stable@example.test",
        email_verified=True,
        display_name="Stable User",
        avatar_url=None,
    )
    await _handle_login(db, "google", identity, campaign_id=first.id, terms_accepted=True)
    await _handle_login(db, "google", identity, campaign_id=second.id, terms_accepted=True)

    user = await db.scalar(select(User).where(User.registration_method == "google"))
    assert user.campaign_id == first.id
    assert user.balance == Decimal("0.00")
    assert await db.scalar(select(CampaignAttribution.campaign_id).where(CampaignAttribution.user_id == user.id)) == first.id


async def test_account_merge_keeps_surviving_campaign_attribution_and_source(db, make_user):
    canonical_campaign = await _create_campaign(db, label="canonical-attribution", bonuses=[{"type": "none"}])
    secondary_campaign = await _create_campaign(db, label="secondary-attribution", bonuses=[{"type": "none"}])
    canonical = await make_user(
        telegram_id=997108,
        registration_method="telegram",
        campaign_id=canonical_campaign.id,
    )
    secondary = await make_user(
        registration_method="google",
        campaign_id=secondary_campaign.id,
    )
    db.add_all([
        CampaignAttribution(
            user_id=canonical.id,
            campaign_id=canonical_campaign.id,
            registration_method="telegram",
            bonus_snapshot=[{"type": "none"}],
        ),
        CampaignAttribution(
            user_id=secondary.id,
            campaign_id=secondary_campaign.id,
            registration_method="google",
            bonus_snapshot=[{"type": "none"}],
        ),
    ])
    await db.commit()
    challenge = await account_merge.create_merge_challenge(db, canonical, secondary, "discord")
    await account_merge.execute_merge(db, challenge, caller_user_id=canonical.id)
    await db.refresh(canonical)
    await db.refresh(secondary)

    assert canonical.campaign_id == canonical_campaign.id
    assert canonical.registration_method == "telegram"
    assert secondary.merged_into_user_id == canonical.id
    assert await db.scalar(
        select(CampaignAttribution.campaign_id).where(CampaignAttribution.user_id == canonical.id)
    ) == canonical_campaign.id


async def test_campaign_statistics_reconcile_external_revenue_and_user_pages(db, make_user):
    campaign_row = Campaign(
        name="Stats",
        label="stats",
        bonuses=[{"type": "none"}],
    )
    db.add(campaign_row)
    await db.flush()
    paid = await make_user(telegram_id=997201, first_name="Paid", campaign_id=campaign_row.id)
    topup = await make_user(telegram_id=997202, first_name="Topup", campaign_id=campaign_row.id)
    for user in (paid, topup):
        db.add(CampaignAttribution(
            user_id=user.id,
            campaign_id=campaign_row.id,
            registration_method="telegram",
            bonus_snapshot=[{"type": "none"}],
        ))
    now = datetime.now(timezone.utc)
    db.add_all([
        Payment(
            user_id=paid.id,
            plan_id=None,
            amount=Decimal("100.00"),
            currency="RUB",
            provider="platega",
            status="completed",
            payment_type="subscription",
            payment_method="sbp",
            completed_at=now,
        ),
        Payment(
            user_id=topup.id,
            amount=Decimal("200.00"),
            currency="RUB",
            provider="heleket",
            status="completed",
            payment_type="balance",
            payment_method="crypto",
            completed_at=now,
        ),
        Payment(
            user_id=paid.id,
            amount=Decimal("25.00"),
            currency="RUB",
            provider="campaign",
            status="completed",
            payment_type="promo",
            payment_method="campaign",
            promo_type="balance_topup",
            completed_at=now,
        ),
    ])
    await db.commit()

    stats = await get_admin_campaign_statistics(campaign_row.id, range="week", db=db)
    users = await get_admin_campaign_users(campaign_row.id, page=1, page_size=1, db=db)

    assert stats["registration_count"] == 2
    assert stats["revenue_rub"] == "300.00"
    assert stats["external_payment_count"] == 2
    assert stats["plan_payers_count"] == 1
    assert stats["average_check_rub"] == "150.00"
    assert stats["campaign"]["label"] == "stats"
    method_labels = {
        (item["payment_provider"], item["payment_method"]): item["payment_method_display"]
        for item in stats["top_payment_methods"]
    }
    assert method_labels[("platega", "sbp")] == "SBP"
    assert method_labels[("heleket", "crypto")] == "CRYPTO"
    assert len(stats["chart"]["points"]) == 7
    assert users["total"] == 2
    assert users["page_size"] == 1
    assert users["items"][0]["user_id"] == topup.id
    assert users["items"][0]["total_topups_rub"] == "200.00"


async def test_manual_campaign_membership_is_retroactive_and_preserves_original(db, make_user):
    first = Campaign(name="Original", label="original")
    second = Campaign(name="Manual", label="manual")
    db.add_all([first, second])
    await db.flush()
    now = datetime.now(timezone.utc)
    user = await make_user(telegram_id=997231, first_name="Manual", registration_method="telegram",
                           created_at=now - timedelta(days=2))
    db.add_all([
        Payment(user_id=user.id, amount=Decimal("359"), currency="RUB", provider=provider,
                status="completed", payment_type=kind, payment_method=method,
                completed_at=now - timedelta(days=1))
        for provider, kind, method in [("rollypay", "balance", "sbp"), ("balance", "subscription", "balance")]
    ])
    await db.commit()

    async def verify(campaign, count):
        stats = await get_admin_campaign_statistics(campaign.id, range="all", db=db)
        page = await get_admin_campaign_users(campaign.id, page=1, page_size=10, db=db)
        assert page["total"] == stats["registration_count"] == stats["plan_payers_count"] == count
        assert stats["external_payment_count"] == count
        assert stats["revenue_rub"] == ("359.00" if count else "0.00")
        assert sum(p["registration_count"] for p in stats["chart"]["points"]) == count
        assert sum(Decimal(p["balance_topups_rub"]) for p in stats["chart"]["points"]) == 359 * count
        if count:
            assert page["items"][0]["user_id"] == user.id
            assert stats["registration_methods"] == [{"registration_method": "telegram", "registration_count": 1}]

    user.campaign_id = second.id
    await db.commit()
    await verify(second, 1)
    assert await db.get(CampaignAttribution, user.id) is None
    db.add(CampaignAttribution(user_id=user.id, campaign_id=first.id, registration_method="telegram",
                               bonus_snapshot=[{"type": "none"}]))
    await db.commit()
    await verify(first, 0)
    await verify(second, 1)
    user.campaign_id = None
    await db.commit()
    await verify(first, 0)
    await verify(second, 0)
    assert (await db.get(CampaignAttribution, user.id)).campaign_id == first.id
    assert await db.scalar(select(CampaignReward.id).where(CampaignReward.user_id == user.id)) is None
