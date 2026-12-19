from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text

from app.config import settings
from app.models import AdminBalanceAdjustment, Payment, Plan, ReferralEarning
from app.services import payment_invoice
from app.services.user import referrals


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    async def _quiet(*args, **kwargs):
        return False

    monkeypatch.setattr("app.middleware.maintenance.is_maintenance_active", _quiet)
    monkeypatch.setattr("app.services.notify._send", _quiet)


def _at(minutes: int) -> datetime:
    return datetime(2026, 10, 1, 12, 0, tzinfo=timezone.utc) + timedelta(minutes=minutes)


async def _payment(db, user, *, created_at, **overrides) -> Payment:
    values = dict(
        user_id=user.id, amount=Decimal("100.00"), currency="RUB", provider="platega",
        payment_type="balance", status="completed", payment_method="sbp",
        payment_url="https://pay.example.test/checkout", created_at=created_at,
    )
    values.update(overrides)
    payment = Payment(**values)
    db.add(payment)
    await db.commit()
    return payment


async def _adjustment(db, user, admin, *, mode, amount, before, after, created_at):
    row = AdminBalanceAdjustment(
        target_user_id=user.id, target_user_id_snapshot=user.id,
        actor_user_id=admin.id, actor_user_id_snapshot=admin.id,
        mode=mode, amount=Decimal(amount), balance_before=Decimal(before), balance_after=Decimal(after),
        comment="private admin note", created_at=created_at,
    )
    db.add(row)
    await db.commit()
    return row


async def test_history_merges_classified_credits_with_payments(db, client, make_user, cabinet_auth):
    user = await make_user(telegram_id=906001)
    invited = await make_user(telegram_id=906002)
    admin = await make_user(telegram_id=906003)
    plan = Plan(
        name="history-plan", price=Decimal("299.00"), duration_days=30, plan_type="periodic",
        name_ru="Тариф", name_en="Plan", device_limit_default=3, icon_revision=4,
    )
    db.add(plan)
    await db.commit()

    topup = await _payment(db, user, created_at=_at(0))
    wallet = await _payment(
        db, user, created_at=_at(1), provider="balance", payment_type="subscription",
        plan_id=plan.id, payment_method="balance", payment_url=None,
    )
    promo = await _payment(
        db, user, created_at=_at(2), provider="promo", payment_type="promo", payment_method="promo",
        promo_code="GIFT", promo_type="balance_topup", payment_url=None,
    )
    db.add_all([
        ReferralEarning(referrer_id=user.id, referred_id=invited.id, amount=Decimal("10.00"),
                        is_bonus=False, kind="cashback", created_at=_at(3)),
        ReferralEarning(referrer_id=user.id, referred_id=invited.id, amount=Decimal("50.00"),
                        is_bonus=True, kind="referrer_bonus", created_at=_at(3)),
        ReferralEarning(referrer_id=None, referred_id=user.id, amount=Decimal("25.00"),
                        is_bonus=True, kind="referred_bonus", created_at=_at(4)),
        ReferralEarning(referrer_id=user.id, referred_id=invited.id, amount=Decimal("7.00"),
                        is_bonus=False, kind=None, created_at=_at(5)),
        ReferralEarning(referrer_id=user.id, referred_id=invited.id, amount=Decimal("57.00"),
                        is_bonus=True, kind=None, created_at=_at(6)),
        ReferralEarning(referrer_id=invited.id, referred_id=user.id, amount=Decimal("99.00"),
                        is_bonus=True, kind="referrer_bonus", created_at=_at(7)),
    ])
    await db.commit()
    await _adjustment(db, user, admin, mode="add", amount="30.00", before="0", after="30", created_at=_at(8))
    await _adjustment(db, user, admin, mode="set", amount="80.00", before="30", after="80", created_at=_at(9))
    await _adjustment(db, user, admin, mode="deduct", amount="5.00", before="80", after="75", created_at=_at(10))
    await _adjustment(db, user, admin, mode="set", amount="10.00", before="75", after="10", created_at=_at(11))

    response = await client.get("/api/me/balance/history?page_size=50", headers=cabinet_auth(user))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 10
    rows = [(item["history_source"], item["amount"]) for item in body["items"]]
    assert rows == [
        ("support", "50.00"),
        ("support", "30.00"),
        ("referral_reward", "57.00"),
        ("cashback", "7.00"),
        ("bonus", "25.00"),
        ("bonus", "50.00"),
        ("cashback", "10.00"),
        ("promo", "100.00"),
        ("balance", "100.00"),
        (None, "100.00"),
    ]
    uuids = [UUID(item["uuid"]) for item in body["items"]]
    assert len(set(uuids)) == len(uuids)
    assert all("private admin note" not in str(item) for item in body["items"])

    by_uuid = {item["uuid"]: item for item in body["items"]}
    topup_item = by_uuid[str(topup.uuid)]
    assert topup_item["payment_id"] == topup.id
    assert topup_item["payment_method_display"] == "SBP"
    assert topup_item["payment_url"] == "https://pay.example.test/checkout"
    wallet_item = by_uuid[str(wallet.uuid)]
    assert wallet_item["payment_id"] is None and wallet_item["payment_url"] is None
    assert wallet_item["plan_id"] == plan.id and wallet_item["plan_icon_revision"] == 4
    assert by_uuid[str(promo.uuid)]["payment_id"] is None
    assert topup_item["plan_id"] is None and topup_item["plan_icon_revision"] is None
    support = body["items"][0]
    assert support["provider"] == "support" and support["status"] == "completed"
    assert support["payment_id"] is None and support["payment_url"] is None
    assert support["payment_method_display"] is None

    first_page = await client.get("/api/me/balance/history?page_size=5", headers=cabinet_auth(user))
    second_page = await client.get("/api/me/balance/history?page=2&page_size=5", headers=cabinet_auth(user))
    paged = first_page.json()["items"] + second_page.json()["items"]
    assert [item["uuid"] for item in paged] == [item["uuid"] for item in body["items"]]
    assert first_page.json()["total"] == 10

    repeat = await client.get("/api/me/balance/history?page_size=50", headers=cabinet_auth(user))
    assert [item["uuid"] for item in repeat.json()["items"]] == [item["uuid"] for item in body["items"]]


async def test_history_keeps_equal_time_order_deterministic(db, client, make_user, cabinet_auth):
    user = await make_user(telegram_id=906011)
    invited = await make_user(telegram_id=906012)
    first = await _payment(db, user, created_at=_at(0))
    second = await _payment(db, user, created_at=_at(0))
    db.add(ReferralEarning(referrer_id=user.id, referred_id=invited.id, amount=Decimal("1.00"),
                           is_bonus=False, kind="cashback", created_at=_at(0)))
    await db.commit()

    response = await client.get("/api/me/balance/history", headers=cabinet_auth(user))

    items = response.json()["items"]
    assert [item["uuid"] for item in items[:2]] == [str(second.uuid), str(first.uuid)]
    assert items[2]["history_source"] == "cashback"


async def test_history_requires_authentication(client):
    response = await client.get("/api/me/balance/history")
    assert response.status_code in (401, 403)


async def test_referral_reward_persists_separate_credits(db, make_user, monkeypatch):
    async def _quiet(*args, **kwargs):
        return None

    monkeypatch.setattr(referrals, "_notify_referral_reward", _quiet)
    referrer = await make_user(telegram_id=906021)
    invited = await make_user(telegram_id=906022, referred_by_id=referrer.id, was_referred=True)
    payment = await _payment(db, invited, created_at=_at(0), amount=Decimal("1000.00"))

    await referrals.process_referral_payment(db, payment)

    rows = (await db.execute(select(ReferralEarning).order_by(ReferralEarning.id))).scalars().all()
    kinds = {(row.kind, row.referrer_id, row.referred_id, row.is_bonus) for row in rows}
    assert ("cashback", referrer.id, invited.id, False) in kinds
    assert ("referrer_bonus", referrer.id, invited.id, True) in kinds
    assert ("referred_bonus", None, invited.id, True) in kinds
    assert all(row.payment_id == payment.id for row in rows)
    await db.refresh(referrer)
    await db.refresh(invited)
    earned = sum(row.amount for row in rows if row.referrer_id == referrer.id)
    assert referrer.balance == earned == referrer.referral_cashback_total
    assert invited.balance == next(row.amount for row in rows if row.kind == "referred_bonus")

    second = await _payment(db, invited, created_at=_at(1), amount=Decimal("1000.00"))
    await referrals.process_referral_payment(db, second)
    second_rows = (
        await db.execute(select(ReferralEarning).where(ReferralEarning.payment_id == second.id))
    ).scalars().all()
    assert [row.kind for row in second_rows] == ["cashback"]


async def test_uuid_backfill_server_default_is_unique(db, make_user):
    user = await make_user()
    await db.execute(text(
        "INSERT INTO payments (user_id, amount, currency, provider, status, payment_type, "
        "check_count, device_addon_quantity, pending_purchase_device_addon_quantity, settles_in_rub) "
        "VALUES (:uid, 1, 'RUB', 'platega', 'pending', 'balance', 0, 0, 0, true), "
        "(:uid, 2, 'RUB', 'platega', 'pending', 'balance', 0, 0, 0, true)"
    ), {"uid": user.id})
    await db.commit()

    values = (await db.execute(text("SELECT uuid FROM payments WHERE user_id = :uid"), {"uid": user.id})).scalars().all()
    assert len(values) == 2 and None not in values and len(set(values)) == 2


@pytest.mark.parametrize("provider,payment_type", [("balance", "subscription"), ("promo", "promo")])
async def test_status_pages_hide_internal_operations(
    db, client, make_user, cabinet_auth, monkeypatch, provider, payment_type
):
    user = await make_user(telegram_id=906031)
    admin = await make_user(telegram_id=906030)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    payment = await _payment(
        db, user, created_at=_at(0), provider=provider, payment_type=payment_type, payment_url=None,
    )
    checked = []

    async def _check(*args, **kwargs):
        checked.append(args)
        raise AssertionError("internal operation must not reach provider checks")

    monkeypatch.setattr(payment_invoice, "check_payment_status", _check)
    missing = await client.get(f"/api/me/payments/{uuid4()}", headers=cabinet_auth(user))

    for method, path, headers in (
        ("GET", f"/api/me/payments/{payment.uuid}", cabinet_auth(user)),
        ("POST", f"/api/me/payments/{payment.uuid}/check", cabinet_auth(user)),
        ("GET", f"/api/admin/payments/{payment.uuid}", cabinet_auth(admin)),
        ("POST", f"/api/admin/payments/{payment.uuid}/check", cabinet_auth(admin)),
    ):
        response = await client.request(method, path, headers=headers)
        assert response.status_code == 404, (path, response.text)
        assert response.json() == missing.json()
    assert checked == []

    admin_history = await client.get(f"/api/admin/users/{user.id}/balance", headers=cabinet_auth(admin))
    item = admin_history.json()["items"][0]
    assert item["payment_id"] is None and item["provider_payment_url"] is None
    assert item["payment_method_display"] is None
    assert UUID(item["uuid"]) == payment.uuid


async def test_status_pages_keep_external_payments(db, client, make_user, cabinet_auth, monkeypatch):
    user = await make_user(telegram_id=906041)
    admin = await make_user(telegram_id=906040)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    payment = await _payment(db, user, created_at=_at(0), status="pending")

    owner = await client.get(f"/api/me/payments/{payment.uuid}", headers=cabinet_auth(user))
    assert owner.status_code == 200 and owner.json()["id"] == payment.id
    assert owner.json()["payment_method_display"] == "SBP"
    assert owner.json()["payment_url"] == "https://pay.example.test/checkout"
    admin_detail = await client.get(f"/api/admin/payments/{payment.uuid}", headers=cabinet_auth(admin))
    assert admin_detail.status_code == 200
    assert admin_detail.json()["payment_url"] == "https://pay.example.test/checkout"

    admin_history = await client.get(f"/api/admin/users/{user.id}/balance", headers=cabinet_auth(admin))
    item = admin_history.json()["items"][0]
    assert item["payment_id"] == payment.id
    assert item["provider_payment_url"] == "https://pay.example.test/checkout"


@pytest.mark.parametrize("payment_status", ["creating", "stars_reserved", "stars_approved", "provisioning"])
async def test_admin_processing_history_includes_internal_pending_statuses(
    db, client, make_user, cabinet_auth, monkeypatch, payment_status,
):
    user = await make_user(telegram_id=906141)
    admin = await make_user(telegram_id=906140)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    payment = await _payment(db, user, created_at=_at(0), status=payment_status)
    response = await client.get(
        f"/api/admin/users/{user.id}/balance?status=processing", headers=cabinet_auth(admin),
    )
    assert response.status_code == 200
    assert [(item["id"], item["status"]) for item in response.json()["items"]] == [(payment.id, "processing")]


@pytest.mark.parametrize("provider", ["heleket", "platega", "moxin"])
async def test_owner_detail_returns_checkout_url_only_while_pending(
    db, client, make_user, cabinet_auth, provider
):
    user = await make_user(telegram_id=906051)
    stranger = await make_user(telegram_id=906052)
    pending = await _payment(db, user, created_at=_at(0), provider=provider, status="pending")
    processing = await _payment(
        db, user, created_at=_at(1), provider=provider, status="pending", provider_confirmed_status="paid",
    )
    no_url = await _payment(db, user, created_at=_at(2), provider=provider, status="pending", payment_url=None)
    terminal = [
        await _payment(db, user, created_at=_at(3 + index), provider=provider, status=status)
        for index, status in enumerate(("completed", "failed", "cancelled", "wrong_amount"))
    ]

    response = await client.get(f"/api/me/payments/{pending.uuid}", headers=cabinet_auth(user))
    assert response.status_code == 200
    assert response.json()["status"] == "pending"
    assert response.json()["payment_url"] == "https://pay.example.test/checkout"

    for payment, expected_status in (
        (processing, "processing"), (no_url, "pending"),
        *((payment, payment.status) for payment in terminal),
    ):
        response = await client.get(f"/api/me/payments/{payment.uuid}", headers=cabinet_auth(user))
        assert response.status_code == 200, response.text
        assert response.json()["status"] == expected_status
        assert response.json()["payment_url"] is None

    foreign = await client.get(f"/api/me/payments/{pending.uuid}", headers=cabinet_auth(stranger))
    assert foreign.status_code == 404
    missing = await client.get(f"/api/me/payments/{uuid4()}", headers=cabinet_auth(stranger))
    assert foreign.json() == missing.json()


async def test_status_pages_are_addressed_only_by_canonical_uuid(
    db, client, make_user, cabinet_auth, monkeypatch
):
    user = await make_user(telegram_id=906061)
    admin = await make_user(telegram_id=906060)
    stranger = await make_user(telegram_id=906062)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    payment = await _payment(db, user, created_at=_at(0), status="completed")
    checked = []

    async def _check(db, checked_payment):
        checked.append(checked_payment.id)
        return payment_invoice.PaymentCheckStatus(status="completed", payment_type="balance")

    monkeypatch.setattr(payment_invoice, "check_payment_status", _check)

    for prefix, headers in (("/api/me/payments", cabinet_auth(user)), ("/api/admin/payments", cabinet_auth(admin))):
        detail = await client.get(f"{prefix}/{str(payment.uuid).upper()}", headers=headers)
        assert detail.status_code == 200, (prefix, detail.text)
        assert detail.json()["id"] == payment.id
        check = await client.post(f"{prefix}/{payment.uuid}/check", headers=headers)
        assert check.status_code == 200 and check.json()["status"] == "completed"

        missing = await client.get(f"{prefix}/{uuid4()}", headers=headers)
        assert missing.status_code == 404
        for value in (str(payment.id), "0", "-1", "not-a-uuid", payment.uuid.hex, f"{{{payment.uuid}}}", f"{payment.uuid}%0A"):
            for method, path in (("GET", f"{prefix}/{value}"), ("POST", f"{prefix}/{value}/check")):
                response = await client.request(method, path, headers=headers)
                assert response.status_code == 404, (path, response.text)
                assert response.json() == missing.json()
    assert checked == [payment.id, payment.id]

    foreign = await client.get(f"/api/me/payments/{payment.uuid}", headers=cabinet_auth(stranger))
    assert foreign.status_code == 404
    denied = await client.get(f"/api/admin/payments/{payment.uuid}", headers=cabinet_auth(stranger))
    assert denied.status_code == 403


@pytest.mark.parametrize("reservation_status", ["stars_reserved", "stars_approved", "provisioning"])
async def test_stars_reservation_status_is_compatible_with_history(db, client, make_user, cabinet_auth, reservation_status):
    user = await make_user(telegram_id=902299)
    payment = await _payment(db, user, created_at=_at(1), provider="telegram_stars",
                             currency="XTR", status=reservation_status, payment_method="stars")
    response = await client.get("/api/me/balance/history", headers=cabinet_auth(user))
    assert response.status_code == 200
    entry = next(item for item in response.json()["items"] if item["id"] == payment.id)
    assert entry["status"] == "processing"
    from app.api.v1.admin_payments import _payment_status
    from app.api.v1.me_payment_details import _payment_status as cabinet_payment_status
    assert _payment_status(payment) == "processing"
    assert cabinet_payment_status(payment) == "processing"
