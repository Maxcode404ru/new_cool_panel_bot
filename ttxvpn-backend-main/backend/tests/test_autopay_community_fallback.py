from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select

from app.models import (
    AutopayAttempt,
    Plan,
    PlanPeriod,
    TelegramCommunityDiscountSettings,
    TelegramCommunityMembership,
)
from app.services import autopay, community_discount

CHAT_ID = "-100555000111"


# ─── Fixtures ───────────────────────────────────────────────────────────────


async def _plan_with_offer(db) -> tuple[Plan, PlanPeriod]:
    plan = Plan(name="pro", short_name="pro", price=Decimal("300.00"), duration_days=30, plan_type="periodic",
                name_ru="Pro", name_en="Pro", device_limit_default=3)
    db.add(plan)
    await db.commit()
    period = PlanPeriod(plan_id=plan.id, duration_days=30, price=Decimal("300.00"))
    db.add(period)
    db.add(TelegramCommunityDiscountSettings(
        id=1, enabled=True, chat_id=CHAT_ID, discount_percent=10, plan_ids=[plan.id],
        benefits={"discount_enabled": True, "free_subscription": None},
    ))
    await db.commit()
    return plan, period


async def _user_with_attempts(db, make_user, plan, period, *, expires_in_hours: int, attempt_nos=(3,), **overrides):
    expires_at = datetime.now(timezone.utc) + timedelta(hours=expires_in_hours)
    values = dict(
        telegram_id=900800001, subscription_status="active", subscription_expires_at=expires_at,
        current_plan_name=plan.name, current_plan_period_id=period.id, autopay_enabled=True,
        balance=Decimal("1000.00"),
    )
    values.update(overrides)
    user = await make_user(**values)
    offsets = {1: 72, 2: 48, 3: 24}
    attempts = []
    for attempt_no in (1, 2, 3):
        scheduled = expires_at - timedelta(hours=offsets[attempt_no])
        status = "pending" if attempt_no in attempt_nos else "cancelled"
        attempt = AutopayAttempt(
            user_id=user.id, cycle_expires_at=expires_at, attempt_no=attempt_no,
            scheduled_for=min(scheduled, datetime.now(timezone.utc)), status=status,
        )
        db.add(attempt)
        attempts.append(attempt)
    await db.commit()
    return user, attempts


def _patch_tick(monkeypatch, check: community_discount.MembershipCheck) -> dict:
    calls = {"refresh": 0, "charged": []}

    async def fake_refresh(telegram_id):
        calls["refresh"] += 1
        return check

    async def fake_charge(db_, attempt, membership_override=None):
        calls["charged"].append((attempt.id, membership_override))

    monkeypatch.setattr(community_discount, "refresh_membership", fake_refresh)
    monkeypatch.setattr(autopay, "charge_attempt", fake_charge)
    return calls


_UNVERIFIED = community_discount.MembershipCheck(configured=True, verified=False, is_member=None)


# ─── Deferral deadline ──────────────────────────────────────────────────────


async def test_unverified_membership_defers_before_the_final_attempt(db, make_user, monkeypatch, caplog):
    plan, period = await _plan_with_offer(db)
    _, attempts = await _user_with_attempts(db, make_user, plan, period, expires_in_hours=60, attempt_nos=(1,))
    calls = _patch_tick(monkeypatch, _UNVERIFIED)

    with caplog.at_level("INFO", logger="app.services.autopay"):
        await autopay.run_tick(db)

    assert calls["charged"] == []
    await db.refresh(attempts[0])
    assert attempts[0].status == "pending"
    assert f"Autopay attempt {attempts[0].id} deferred" in caplog.text


@pytest.mark.parametrize("stored_member, expected", [(True, True), (False, False), (None, False)])
async def test_unverified_membership_past_deadline_uses_stored_state(
    db, make_user, monkeypatch, caplog, stored_member, expected
):
    plan, period = await _plan_with_offer(db)
    user, attempts = await _user_with_attempts(db, make_user, plan, period, expires_in_hours=10)
    if stored_member is not None:
        db.add(TelegramCommunityMembership(
            user_id=user.id, chat_id=CHAT_ID, is_member=stored_member, verified_at=datetime.now(timezone.utc),
        ))
        await db.commit()
    calls = _patch_tick(monkeypatch, _UNVERIFIED)

    with caplog.at_level("INFO", logger="app.services.autopay"):
        await autopay.run_tick(db)

    assert calls["charged"] == [(attempts[2].id, expected)]
    assert f"member={expected}" in caplog.text


async def test_stored_membership_ignores_rows_of_another_chat(db, make_user):
    plan, _ = await _plan_with_offer(db)
    user = await make_user(telegram_id=900800002)
    db.add(TelegramCommunityMembership(
        user_id=user.id, chat_id="-100999", is_member=True, verified_at=datetime.now(timezone.utc),
    ))
    await db.commit()

    assert await community_discount.stored_membership(user.id) is False


# ─── One check per user per tick ────────────────────────────────────────────


async def test_overdue_siblings_collapse_to_the_latest_attempt(db, make_user, monkeypatch):
    plan, period = await _plan_with_offer(db)
    _, attempts = await _user_with_attempts(
        db, make_user, plan, period, expires_in_hours=10, attempt_nos=(1, 2, 3),
    )
    calls = _patch_tick(monkeypatch, community_discount.MembershipCheck(
        configured=True, verified=True, is_member=True,
    ))

    await autopay.run_tick(db)

    assert calls["refresh"] == 1
    assert calls["charged"] == [(attempts[2].id, True)]
    statuses = (await db.execute(
        select(AutopayAttempt.attempt_no, AutopayAttempt.status).order_by(AutopayAttempt.attempt_no)
    )).all()
    assert [tuple(row) for row in statuses] == [(1, "cancelled"), (2, "cancelled"), (3, "charging")]


async def test_inactive_user_is_cancelled_without_a_telegram_check(db, make_user, monkeypatch):
    plan, period = await _plan_with_offer(db)
    _, attempts = await _user_with_attempts(
        db, make_user, plan, period, expires_in_hours=10, subscription_status="expired",
    )
    calls = _patch_tick(monkeypatch, _UNVERIFIED)

    await autopay.run_tick(db)

    assert calls == {"refresh": 0, "charged": []}
    await db.refresh(attempts[2])
    assert attempts[2].status == "cancelled"


# ─── Telegram error classification ──────────────────────────────────────────


class _FakeClient:
    def __init__(self, status_code: int, body: dict):
        self._response = httpx.Response(status_code, json=body)

    async def post(self, url, json=None):
        return self._response


@pytest.mark.parametrize("status_code, body, expected", [
    (400, {"ok": False, "error_code": 400, "description": "Bad Request: user not found"},
     "telegram_member_not_found"),
    (400, {"ok": False, "error_code": 400, "description": "Bad Request: PARTICIPANT_ID_INVALID"},
     "telegram_member_not_found"),
    (400, {"ok": False, "error_code": 400, "description": "Bad Request: chat not found"},
     "telegram_community_chat_not_found_or_bot_not_member"),
    (400, {"ok": False, "error_code": 400, "description": "Bad Request: member list is inaccessible"},
     "telegram_bot_must_be_community_admin"),
    (429, {"ok": False, "error_code": 429, "description": "Too Many Requests: retry after 5"},
     "telegram_api_rate_limited"),
    (400, {"ok": False, "error_code": 400, "description": "Bad Request: something else"},
     "telegram_api_rejected_request"),
])
async def test_get_chat_member_errors_are_classified(monkeypatch, status_code, body, expected):
    class _Bot:
        def method_url(self, method):
            return f"https://example.invalid/{method}"

    monkeypatch.setattr(community_discount, "user_bot", lambda: _Bot())

    with pytest.raises(community_discount.TelegramCommunityError) as exc_info:
        await community_discount._telegram_result(
            _FakeClient(status_code, body), "getChatMember", {"chat_id": CHAT_ID, "user_id": 7114},
        )

    assert exc_info.value.code == expected
    assert str(exc_info.value) == expected
    assert exc_info.value.description == body["description"]


async def test_unknown_member_is_stored_as_not_a_member(db, make_user, monkeypatch, caplog):
    await _plan_with_offer(db)
    user = await make_user(telegram_id=7114)

    async def not_found(chat_id, telegram_id):
        raise community_discount.TelegramCommunityError("telegram_member_not_found", "Bad Request: user not found")

    monkeypatch.setattr(community_discount, "_get_member_status", not_found)

    with caplog.at_level("INFO", logger="app.services.community_discount"):
        check = await community_discount.refresh_membership(7114)

    assert (check.verified, check.is_member) == (True, False)
    membership = await db.get(TelegramCommunityMembership, {"user_id": user.id, "chat_id": CHAT_ID})
    await db.refresh(membership)
    assert membership.is_member is False
    assert "Bad Request: user not found" in caplog.text


async def test_community_configuration_error_is_logged_as_error(db, make_user, monkeypatch, caplog):
    await _plan_with_offer(db)
    await make_user(telegram_id=900800003)

    async def broken_chat(chat_id, telegram_id):
        raise community_discount.TelegramCommunityError(
            "telegram_community_chat_not_found_or_bot_not_member", "Bad Request: chat not found",
        )

    monkeypatch.setattr(community_discount, "_get_member_status", broken_chat)

    with caplog.at_level("WARNING", logger="app.services.community_discount"):
        check = await community_discount.refresh_membership(900800003)

    assert (check.configured, check.verified) == (True, False)
    errors = [record for record in caplog.records if record.levelname == "ERROR"]
    assert len(errors) == 1
    assert "code=telegram_community_chat_not_found_or_bot_not_member" in errors[0].getMessage()
    assert "description=Bad Request: chat not found" in errors[0].getMessage()
