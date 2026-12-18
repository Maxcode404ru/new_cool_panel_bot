import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO

import pytest
from PIL import Image
from sqlalchemy import select, update

from app.api.v1.payments import _get_user_locked
from app.config import settings
from app.models import (
    AutopayAttempt,
    BannedTelegramId,
    Broadcast,
    CampaignAttribution,
    MediaAsset,
    Payment,
    Plan,
    PlanPeriod,
    User,
)
from app.schemas.user import UserCreate
from app.services import autopay, remnawave, ticket_image
from app.services.user import subscriptions
from app.services.user.accounts import get_or_create_user
from tests.test_campaign_contract import _create_campaign

PITR_KEY = "p" * 40


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    async def _quiet(*args, **kwargs):
        return False

    async def _provision(db, user, expire_at, traffic_limit_bytes=None, plan=None, **kwargs):
        user.subscription_status = "active"
        user.subscription_expires_at = expire_at
        if plan is not None:
            user.current_plan_name = plan.name
        await db.commit()
        return user

    monkeypatch.setattr("app.middleware.maintenance.is_maintenance_active", _quiet)
    monkeypatch.setattr("app.services.notify._send", _quiet)
    monkeypatch.setattr(subscriptions, "provision_remnawave", _provision)


async def _plan(db) -> tuple[Plan, PlanPeriod]:
    plan = Plan(
        name="audit-plan", price=Decimal("1000.00"), duration_days=30, plan_type="periodic",
        name_ru="Тариф", name_en="Plan", device_limit_default=3,
        device_addon_price_per_30_days=Decimal("100.00"),
    )
    db.add(plan)
    await db.commit()
    period = PlanPeriod(plan_id=plan.id, duration_days=30, price=Decimal("1000.00"))
    db.add(period)
    await db.commit()
    return plan, period


def _invoice(user, plan, period, **overrides) -> Payment:
    values = dict(
        user_id=user.id, plan_id=plan.id, plan_period_id=period.id, amount=Decimal("500.00"),
        currency="RUB", provider="platega", status="pending", payment_type="subscription",
        payment_method="sbp",
    )
    values.update(overrides)
    return Payment(**values)


async def test_user_lock_reloads_rows_already_in_the_session(db, make_user):
    user = await make_user(telegram_id=907001, balance=Decimal("200.00"))
    await db.execute(
        update(User).where(User.id == user.id).values(balance=Decimal("170.00"))
        .execution_options(synchronize_session=False)
    )

    locked = await _get_user_locked(db, user.telegram_id)

    assert locked.balance == Decimal("170.00")


async def test_single_use_discount_pays_for_one_invoice_only(db, make_user):
    plan, period = await _plan(db)
    user = await make_user(
        telegram_id=907011, active_discount_percent=50, active_discount_promo_code="HALF",
    )
    first = _invoice(user, plan, period, promo_code="HALF")
    second = _invoice(user, plan, period, promo_code="HALF")
    db.add_all([first, second])
    await db.commit()

    assert await subscriptions.complete_subscription_payment(db, first, "webhook") is not None
    expires_after_first = (await db.get(User, user.id)).subscription_expires_at
    assert await subscriptions.complete_subscription_payment(db, second, "webhook") is None

    await db.refresh(second)
    refreshed = await db.get(User, user.id)
    assert first.status == "completed"
    assert second.status == "reconciliation"
    assert refreshed.subscription_expires_at == expires_after_first
    assert refreshed.active_discount_promo_code is None


async def test_unused_replaced_discount_still_completes(db, make_user):
    plan, period = await _plan(db)
    user = await make_user(telegram_id=907012, active_discount_percent=50, active_discount_promo_code="NEW")
    payment = _invoice(user, plan, period, promo_code="OLD")
    db.add(payment)
    await db.commit()

    assert await subscriptions.complete_subscription_payment(db, payment, "webhook") is not None
    assert payment.status == "completed"


async def test_balance_invoice_with_used_discount_is_refunded(db, make_user):
    plan, period = await _plan(db)
    user = await make_user(telegram_id=907013, balance=Decimal("0.00"))
    db.add(_invoice(user, plan, period, promo_code="HALF", status="completed"))
    payment = _invoice(user, plan, period, promo_code="HALF", provider="balance", payment_method="balance")
    db.add(payment)
    await db.commit()

    assert await subscriptions.complete_subscription_payment(db, payment, "balance") is None

    assert payment.status == "failed"
    assert (await db.get(User, user.id)).balance == Decimal("500.00")


@pytest.mark.parametrize("quoted,expected", [(0, 0), (None, 3)])
async def test_renewal_grants_no_more_add_ons_than_quoted(db, make_user, quoted, expected):
    plan, period = await _plan(db)
    expires_at = datetime.now(timezone.utc) + timedelta(days=5)
    user = await make_user(
        telegram_id=907021 if quoted is None else 907022, subscription_status="active",
        subscription_expires_at=expires_at, current_plan_name=plan.name,
        device_addon_count=3, device_addon_expires_at=expires_at,
    )
    payment = _invoice(user, plan, period, device_addon_target=quoted)
    db.add(payment)
    await db.commit()

    await subscriptions.complete_subscription_payment(db, payment, "webhook")

    assert (await db.get(User, user.id)).device_addon_count == expected


async def _autopay_user(db, make_user, telegram_id, **overrides):
    plan, period = await _plan(db)
    values = dict(
        telegram_id=telegram_id, subscription_status="active",
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(hours=10),
        current_plan_name=plan.name, current_plan_period_id=period.id, autopay_enabled=True,
        balance=Decimal("5000.00"),
    )
    values.update(overrides)
    user = await make_user(**values)
    attempt = AutopayAttempt(
        user_id=user.id, cycle_expires_at=user.subscription_expires_at, attempt_no=3,
        scheduled_for=datetime.now(timezone.utc), status="pending",
    )
    db.add(attempt)
    await db.commit()
    return user, attempt


async def test_autopay_charge_rechecks_opt_out(db, make_user):
    user, attempt = await _autopay_user(db, make_user, 907031)
    await db.execute(
        update(User).where(User.id == user.id).values(autopay_enabled=False)
        .execution_options(synchronize_session=False)
    )
    await db.commit()

    assert await autopay._claim_attempt(db, attempt.id)
    await db.refresh(attempt)
    await autopay.charge_attempt(db, attempt)

    await db.refresh(attempt)
    assert attempt.status == "cancelled"
    assert (await db.get(User, user.id)).balance == Decimal("5000.00")
    assert (await db.execute(select(Payment).where(Payment.user_id == user.id))).first() is None


async def test_disabling_autopay_cancels_pending_attempts(db, client, make_user, cabinet_auth):
    user, attempt = await _autopay_user(db, make_user, 907032)

    response = await client.patch("/api/me/settings", json={"autopay_enabled": False}, headers=cabinet_auth(user))

    assert response.status_code == 200, response.text
    await db.refresh(attempt)
    assert attempt.status == "cancelled"


async def test_pitr_config_rejects_shared_internal_key(client, internal_auth, monkeypatch):
    monkeypatch.setattr(settings, "pitr_config_api_key", PITR_KEY)

    shared = await client.get("/api/system/pitr-config", headers=internal_auth)
    dedicated = await client.get("/api/system/pitr-config", headers={"X-PITR-Config-Key": PITR_KEY})

    assert shared.status_code == 403
    assert dedicated.status_code == 200
    assert dedicated.json()["configured"] is False


@pytest.mark.parametrize("configured", ["", "change_me_pitr_config_key_min_32_chars", "short"])
async def test_pitr_config_is_disabled_without_a_valid_key(client, monkeypatch, configured):
    monkeypatch.setattr(settings, "pitr_config_api_key", configured)

    response = await client.get("/api/system/pitr-config", headers={"X-PITR-Config-Key": configured})

    assert response.status_code == 403


def _bilevel_noise_png(side: int) -> bytes:
    image = Image.frombytes("1", (side, side), os.urandom(side * side // 8))
    out = BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


def test_ticket_image_is_downscaled(monkeypatch):
    raw = BytesIO()
    Image.new("RGB", (6000, 1000), "white").save(raw, format="PNG")

    sanitized = ticket_image.sanitize_ticket_image(raw.getvalue())

    assert Image.open(BytesIO(sanitized.data)).size == (4096, 683)


def test_ticket_image_output_is_capped(monkeypatch):
    monkeypatch.setattr(settings, "ticket_image_max_mb", 1)
    monkeypatch.setattr(ticket_image, "_MAX_SIDE", 10_000)
    raw = _bilevel_noise_png(2000)
    assert len(raw) <= 1024 * 1024

    with pytest.raises(ticket_image.InvalidTicketImage, match="after re-encoding"):
        ticket_image.sanitize_ticket_image(raw)


async def test_remnawave_url_change_requires_key(db, client, make_user, cabinet_auth, monkeypatch):
    admin = await make_user(telegram_id=907041)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    monkeypatch.setattr(settings, "remnawave_url", "https://panel.example.test")
    monkeypatch.setattr(settings, "remnawave_api_key", "stored-key")

    async def _no_outbound(*args, **kwargs):
        raise AssertionError("must not contact the new host")

    monkeypatch.setattr(remnawave, "get_subscription_page_config", _no_outbound)

    response = await client.patch(
        "/api/admin/remnawave/settings",
        json={"remnawave_url": "https://attacker.example.test"},
        headers=cabinet_auth(admin),
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "remnawave_api_key_required"
    assert settings.remnawave_url == "https://panel.example.test"
    assert settings.remnawave_api_key == "stored-key"


async def test_public_media_requires_a_sent_broadcast(db, client):
    assets = [
        MediaAsset(kind="image", data=b"img", content_type="image/png", size_bytes=3) for _ in range(3)
    ]
    db.add_all(assets)
    await db.commit()
    orphan, draft_media, sent_media = assets
    db.add_all([
        Broadcast(body_markdown="draft", target_category="all", status="draft", media_asset_id=draft_media.id),
        Broadcast(
            body_markdown="sent", target_category="all", status="sent", media_asset_id=sent_media.id,
            sent_at=datetime.now(timezone.utc),
        ),
    ])
    await db.commit()

    for asset in (orphan, draft_media):
        assert (await client.get(f"/api/information/media/{asset.id}")).status_code == 404
    sent = await client.get(f"/api/information/media/{sent_media.id}")
    assert sent.status_code == 200 and sent.content == b"img"


async def test_banned_telegram_id_gets_no_registration_campaign(db):
    await _create_campaign(db, label="audit", bonuses=[{"type": "balance", "amount_rub": "25.00"}])
    db.add(BannedTelegramId(telegram_id=907051, reason="abuse"))
    await db.commit()

    user, created = await get_or_create_user(db, UserCreate(telegram_id=907051, campaign_label="audit"))

    assert created is True and user.is_banned is True
    assert user.campaign_id is None and user.balance == Decimal("0")
    assert await db.get(CampaignAttribution, user.id) is None


async def test_stars_invoice_with_used_discount_returns_purchase_amount_once(db, make_user):
    plan, period = await _plan(db)
    user = await make_user(telegram_id=907091, balance=Decimal("0.00"))
    db.add(_invoice(user, plan, period, promo_code="HALF", status="completed"))
    payment = _invoice(user, plan, period, promo_code="HALF", provider="telegram_stars", payment_method="stars",
                       provider_rub_amount=Decimal("550.00"))
    db.add(payment)
    await db.commit()
    assert await subscriptions.complete_subscription_payment(db, payment, "stars") is None
    await db.refresh(user)
    assert payment.status == "refunded" and user.balance == Decimal("550.00")
    assert await subscriptions.complete_subscription_payment(db, payment, "stars") is None
    await db.refresh(user)
    assert user.balance == Decimal("550.00")
