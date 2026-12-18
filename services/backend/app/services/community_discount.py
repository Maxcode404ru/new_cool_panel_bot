import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionFactory
from app.models import (
    Plan,
    TelegramCommunityFreeSubscriptionClaim,
    TelegramCommunityDiscountSettings,
    TelegramCommunityMembership,
    User,
)
from app.services.http_clients import telegram_client
from app.services.telegram_bots import user_bot

logger = logging.getLogger(__name__)

COMMUNITY_DISCOUNT_PAYMENT_CODE = "TELEGRAM_COMMUNITY"


@dataclass(frozen=True)
class MembershipCheck:
    configured: bool
    verified: bool
    is_member: bool | None
    verified_at: datetime | None = None


@dataclass(frozen=True)
class TelegramChatInfo:
    chat_id: str
    title: str | None
    join_url: str | None


class TelegramCommunityError(Exception):
    def __init__(self, code: str, description: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.description = description


_MEMBER_NOT_FOUND_MARKERS = ("user not found", "participant_id_invalid", "user_id_invalid", "member not found")
_COMMUNITY_UNREACHABLE_MARKERS = ("chat not found", "bot was kicked", "bot is not a member")
_COMMUNITY_RIGHTS_MARKERS = ("not enough rights", "member list is inaccessible")
COMMUNITY_CONFIGURATION_ERRORS = frozenset({
    "telegram_bot_not_configured",
    "telegram_bot_token_invalid",
    "telegram_community_chat_not_found_or_bot_not_member",
    "telegram_bot_must_be_community_admin",
})


class CommunityMembershipUnavailable(Exception):
    pass


def is_offer_enabled(row: TelegramCommunityDiscountSettings | None) -> bool:
    if not row or not row.enabled or not row.chat_id:
        return False
    benefits = row.benefits or {"discount_enabled": True, "free_subscription": None}
    discount_ready = bool(
        benefits.get("discount_enabled")
        and row.plan_ids
        and 1 <= row.discount_percent <= 100
    )
    free = benefits.get("free_subscription")
    free_ready = bool(
        isinstance(free, dict)
        and isinstance(free.get("plan_id"), int)
        and isinstance(free.get("duration_days"), int)
        and 1 <= free["duration_days"] <= 365
    )
    return discount_ready or free_ready


def benefits(row: TelegramCommunityDiscountSettings | None) -> dict:
    value = row.benefits if row and row.benefits else None
    if not isinstance(value, dict):
        return {"discount_enabled": True, "free_subscription": None}
    free = value.get("free_subscription")
    return {
        "discount_enabled": bool(value.get("discount_enabled", True)),
        "free_subscription": free if isinstance(free, dict) else None,
    }


def display_name(row: TelegramCommunityDiscountSettings | None) -> str | None:
    if row is None:
        return None
    return row.chat_title_override or row.resolved_chat_title or row.chat_id


def join_url(row: TelegramCommunityDiscountSettings | None) -> str | None:
    if row is None:
        return None
    return row.join_url_override or row.resolved_join_url


def validate_join_url(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip()
    parsed = urlparse(normalized)
    if (
        parsed.scheme != "https"
        or parsed.hostname not in {"t.me", "telegram.me"}
        or parsed.username
        or parsed.port is not None
    ):
        raise ValueError("join_url_must_be_https_telegram_link")
    return normalized


async def _telegram_result(client: httpx.AsyncClient, method: str, payload: dict) -> dict:
    bot = user_bot()
    if bot is None:
        raise TelegramCommunityError("telegram_bot_not_configured")
    try:
        response = await client.post(bot.method_url(method), json=payload)
        body = response.json()
    except Exception as exc:
        raise TelegramCommunityError("telegram_api_unavailable", type(exc).__name__) from exc
    if not isinstance(body, dict):
        raise TelegramCommunityError("telegram_api_rejected_request")
    if response.status_code != 200 or not body.get("ok"):
        raw_description = str(body.get("description") or "")[:200]
        raise TelegramCommunityError(
            _error_code(method, body.get("error_code"), raw_description.lower()),
            raw_description or None,
        )
    return body.get("result") or {}


def _error_code(method: str, error_code: object, description: str) -> str:
    if error_code == 401:
        return "telegram_bot_token_invalid"
    if error_code == 429:
        return "telegram_api_rate_limited"
    if method == "getChat" and "chat not found" in description:
        return "telegram_community_chat_not_found_or_bot_not_member"
    if method == "getChatMember":
        if any(marker in description for marker in _COMMUNITY_RIGHTS_MARKERS):
            return "telegram_bot_must_be_community_admin"
        if any(marker in description for marker in _COMMUNITY_UNREACHABLE_MARKERS):
            return "telegram_community_chat_not_found_or_bot_not_member"
        if any(marker in description for marker in _MEMBER_NOT_FOUND_MARKERS):
            return "telegram_member_not_found"
    return "telegram_api_rejected_request"


async def inspect_chat_as_admin(chat_id: str) -> TelegramChatInfo:
    bot = user_bot()
    if bot is None:
        raise TelegramCommunityError("telegram_bot_not_configured")
    client = telegram_client()
    chat = await _telegram_result(client, "getChat", {"chat_id": chat_id})
    if chat.get("id") is None or chat.get("type") not in {"group", "supergroup", "channel"}:
        raise TelegramCommunityError("telegram_chat_must_be_group_or_channel")
    bot_info = await _telegram_result(client, "getMe", {})
    if bot_info.get("id") is None:
        raise TelegramCommunityError("telegram_bot_not_configured")
    try:
        bot_member = await _telegram_result(
            client, "getChatMember", {"chat_id": chat["id"], "user_id": bot_info["id"]}
        )
    except TelegramCommunityError as exc:
        if exc.code == "telegram_member_not_found":
            raise TelegramCommunityError(
                "telegram_community_chat_not_found_or_bot_not_member", exc.description
            ) from exc
        raise
    if bot_member.get("status") not in {"administrator", "creator"}:
        raise TelegramCommunityError("telegram_bot_must_be_community_admin")

    username = chat.get("username")
    resolved_join_url = chat.get("invite_link")
    if not resolved_join_url and username:
        resolved_join_url = f"https://t.me/{username}"
    title = chat.get("title") or chat.get("first_name") or chat.get("username")
    return TelegramChatInfo(
        chat_id=str(chat["id"]),
        title=str(title)[:128] if title else None,
        join_url=str(resolved_join_url)[:512] if resolved_join_url else None,
    )


async def _get_member_status(chat_id: str, telegram_id: int) -> bool:
    bot = user_bot()
    if bot is None:
        raise TelegramCommunityError("telegram_bot_not_configured")
    member = await _telegram_result(
        telegram_client(),
        "getChatMember",
        {"chat_id": chat_id, "user_id": telegram_id},
    )
    member_status = member.get("status")
    if member_status in {"creator", "administrator", "member"}:
        return True
    if member_status == "restricted":
        return bool(member.get("is_member"))
    if member_status in {"left", "kicked"}:
        return False
    raise TelegramCommunityError("telegram_api_returned_unknown_member_status")


async def _persist_membership(
    telegram_id: int,
    chat_id: str,
    is_member: bool,
    *,
    update_id: int | None = None,
) -> MembershipCheck:
    now = datetime.now(timezone.utc)
    async with AsyncSessionFactory() as db:
        from app.services.subscription_segments import lock_accounting
        await lock_accounting(db)
        settings_row = await db.get(TelegramCommunityDiscountSettings, 1)
        if not is_offer_enabled(settings_row):
            return MembershipCheck(configured=False, verified=False, is_member=None)
        if settings_row.chat_id != chat_id:
            return MembershipCheck(configured=True, verified=False, is_member=None)

        user_result = await db.execute(
            select(User)
            .where(User.telegram_id == telegram_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        user = user_result.scalar_one_or_none()
        if user is None:
            return MembershipCheck(configured=True, verified=True, is_member=is_member, verified_at=now)

        membership_result = await db.execute(
            select(TelegramCommunityMembership)
            .where(
                TelegramCommunityMembership.user_id == user.id,
                TelegramCommunityMembership.chat_id == chat_id,
            )
            .with_for_update()
        )
        membership = membership_result.scalar_one_or_none()
        if (
            update_id is not None
            and membership is not None
            and membership.last_update_id is not None
            and update_id <= membership.last_update_id
        ):
            provisioning = None
            if membership.is_member:
                provisioning = await _maybe_grant_free_subscription(db, user, settings_row, now)
                if provisioning is not None:
                    await db.commit()
                    await _provision_community_plan(db, user, provisioning)
            return MembershipCheck(
                configured=True,
                verified=True,
                is_member=membership.is_member,
                verified_at=membership.verified_at,
            )

        if membership is None:
            membership = TelegramCommunityMembership(
                user_id=user.id,
                chat_id=chat_id,
                is_member=is_member,
                verified_at=now,
                last_update_id=update_id,
            )
            db.add(membership)
        else:
            membership.is_member = is_member
            membership.verified_at = now
            if update_id is not None:
                membership.last_update_id = update_id
        provisioning = (
            await _maybe_grant_free_subscription(db, user, settings_row, now)
            if is_member
            else None
        )
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            return await _persist_membership(telegram_id, chat_id, is_member, update_id=update_id)

        if provisioning is not None:
            await _provision_community_plan(db, user, provisioning)

        return MembershipCheck(
            configured=True,
            verified=True,
            is_member=is_member,
            verified_at=now,
        )


async def _maybe_grant_free_subscription(
    db: AsyncSession,
    user: User,
    settings_row: TelegramCommunityDiscountSettings,
    now: datetime,
) -> tuple[Plan, datetime] | None:
    configured = benefits(settings_row).get("free_subscription")
    if not isinstance(configured, dict) or user.is_banned:
        return None

    claim = await db.get(TelegramCommunityFreeSubscriptionClaim, user.id)
    if claim is not None:
        return None
    has_active_subscription = (
        user.subscription_status == "active"
        and user.subscription_expires_at is not None
        and user.subscription_expires_at > now
    )
    if has_active_subscription:
        return None

    plan = await db.scalar(
        select(Plan).where(
            Plan.id == configured["plan_id"],
            Plan.is_active.is_(True),
            Plan.is_archived.is_(False),
        )
    )
    if plan is None:
        logger.warning(
            "Telegram community free-plan reward skipped for user %s: plan %s is unavailable",
            user.id,
            configured["plan_id"],
        )
        return None

    expiry = now + timedelta(days=configured["duration_days"])
    from app.services.subscription_segments import grant_personal_time
    await grant_personal_time(db, user, configured["duration_days"] * 86400, now)
    db.add(TelegramCommunityFreeSubscriptionClaim(
        user_id=user.id,
        plan_id=plan.id,
        duration_days=configured["duration_days"],
        granted_at=now,
        expires_at=expiry,
    ))
    user.subscription_status = "active"
    user.subscription_expires_at = expiry
    user.current_plan_name = plan.name
    user.current_plan_period_id = None
    user.traffic_limit_bytes = plan.traffic_limit_bytes
    user.subscription_state_locked = False
    user.planless_migration_pending = False
    return plan, expiry


async def _provision_community_plan(
    db: AsyncSession, user: User, provisioning: tuple[Plan, datetime]
) -> None:
    plan, expiry = provisioning
    await db.commit()
    try:
        from app.services.user.provisioning import provision_remnawave

        await provision_remnawave(
            db,
            user,
            expire_at=expiry,
            traffic_limit_bytes=plan.traffic_limit_bytes,
            plan=plan,
        )
    except Exception as exc:
        logger.warning(
            "Telegram community free-plan provisioning failed for user %s: %s",
            user.id,
            exc,
        )


async def refresh_membership(telegram_id: int | None) -> MembershipCheck:
    if telegram_id is None:
        return MembershipCheck(configured=False, verified=False, is_member=None)
    async with AsyncSessionFactory() as db:
        settings_row = await db.get(TelegramCommunityDiscountSettings, 1)
        if not is_offer_enabled(settings_row):
            return MembershipCheck(configured=False, verified=False, is_member=None)
        chat_id = settings_row.chat_id
        user_result = await db.execute(select(User.id).where(User.telegram_id == telegram_id))
        if user_result.scalar_one_or_none() is None:
            return MembershipCheck(configured=True, verified=False, is_member=None)

    try:
        is_member = await _get_member_status(chat_id, telegram_id)
    except TelegramCommunityError as exc:
        if exc.code == "telegram_member_not_found":
            logger.info(
                "Telegram community membership: telegram_id=%s is unknown to chat %s (%s); stored as not a member",
                telegram_id, chat_id, exc.description or "—",
            )
            return await _persist_membership(telegram_id, chat_id, False)
        log = logger.error if exc.code in COMMUNITY_CONFIGURATION_ERRORS else logger.warning
        log(
            "Telegram community membership check failed: telegram_id=%s chat=%s code=%s description=%s; "
            "membership stays unverified until the next check",
            telegram_id, chat_id, exc.code, exc.description or "—",
        )
        return MembershipCheck(configured=True, verified=False, is_member=None)
    return await _persist_membership(telegram_id, chat_id, is_member)


async def stored_membership(user_id: int) -> bool:
    async with AsyncSessionFactory() as db:
        settings_row = await db.get(TelegramCommunityDiscountSettings, 1)
        if not is_offer_enabled(settings_row):
            return False
        membership = await db.get(
            TelegramCommunityMembership,
            {"user_id": user_id, "chat_id": settings_row.chat_id},
        )
        return bool(membership and membership.is_member)


async def apply_membership_update(
    telegram_id: int, chat_id: str, is_member: bool, update_id: int
) -> MembershipCheck:
    return await _persist_membership(telegram_id, chat_id, is_member, update_id=update_id)


async def refresh_for_pricing(db: AsyncSession, user: User) -> bool | None:
    if user.telegram_id is None:
        return False if is_offer_enabled(await db.get(TelegramCommunityDiscountSettings, 1)) else None
    await db.commit()
    result = await refresh_membership(user.telegram_id)
    await db.refresh(user)
    if not result.configured:
        return None
    if not result.verified:
        raise CommunityMembershipUnavailable("community_membership_unavailable")
    return result.is_member


async def discount_percent(
    db: AsyncSession,
    user_id: int,
    telegram_id: int | None,
    plan_id: int,
    membership_override: bool | None = None,
) -> int:
    if telegram_id is None:
        return 0
    settings_row = await db.get(TelegramCommunityDiscountSettings, 1)
    configured_benefits = benefits(settings_row)
    if (
        not is_offer_enabled(settings_row)
        or not configured_benefits["discount_enabled"]
        or plan_id not in (settings_row.plan_ids or [])
    ):
        return 0
    if membership_override is False:
        return 0
    if membership_override is True:
        return settings_row.discount_percent

    membership = await db.get(
        TelegramCommunityMembership,
        {"user_id": user_id, "chat_id": settings_row.chat_id},
    )
    return settings_row.discount_percent if membership and membership.is_member else 0


async def current_status(db: AsyncSession, user: User) -> dict:
    settings_row = await db.get(TelegramCommunityDiscountSettings, 1)
    enabled = is_offer_enabled(settings_row)
    membership = None
    if enabled and user.telegram_id is not None:
        membership = await db.get(
            TelegramCommunityMembership,
            {"user_id": user.id, "chat_id": settings_row.chat_id},
        )
    configured_benefits = benefits(settings_row)
    claim_status = None
    if (
        enabled
        and membership is not None
        and membership.is_member
        and configured_benefits["free_subscription"] is not None
    ):
        claim = await db.get(TelegramCommunityFreeSubscriptionClaim, user.id)
        if claim is not None:
            claim_status = "claimed"
        elif (
            user.subscription_status == "active"
            and user.subscription_expires_at is not None
            and user.subscription_expires_at > datetime.now(timezone.utc)
        ):
            claim_status = "not_eligible"
        else:
            claim_status = "available"
    return {
        "enabled": enabled,
        "community_name": display_name(settings_row) if enabled else None,
        "join_url": join_url(settings_row) if enabled else None,
        "discount_percent": settings_row.discount_percent if enabled else None,
        "plan_ids": list(settings_row.plan_ids or []) if enabled else [],
        "benefits": configured_benefits,
        "free_subscription_claim_status": claim_status,
        "is_member": membership.is_member if membership is not None else None,
        "verified_at": membership.verified_at if membership is not None else None,
    }


async def bot_start_context(db: AsyncSession, telegram_id: int) -> dict:
    status = await current_status_for_telegram_id(db, telegram_id)
    settings_row = await db.get(TelegramCommunityDiscountSettings, 1)
    status["chat_id"] = settings_row.chat_id if is_offer_enabled(settings_row) else None
    return status


async def current_status_for_telegram_id(db: AsyncSession, telegram_id: int) -> dict:
    user_result = await db.execute(select(User).where(User.telegram_id == telegram_id))
    user = user_result.scalar_one_or_none()
    if user is None:
        return {"enabled": False, "community_name": None, "join_url": None,
                "discount_percent": None, "plan_ids": [], "is_member": None, "verified_at": None,
                "benefits": benefits(None), "free_subscription_claim_status": None}
    return await current_status(db, user)


async def admin_settings(db: AsyncSession) -> dict:
    row = await db.get(TelegramCommunityDiscountSettings, 1)
    return admin_settings_from_row(row)


def admin_settings_from_row(row: TelegramCommunityDiscountSettings | None) -> dict:
    if row is None:
        return {
            "enabled": False,
            "chat_id": None,
            "chat_title_override": None,
            "resolved_chat_title": None,
            "community_name": None,
            "join_url_override": None,
            "resolved_join_url": None,
            "join_url": None,
            "discount_percent": 10,
            "plan_ids": [],
            "benefits": benefits(None),
            "bot_admin_verified_at": None,
        }
    return {
        "enabled": row.enabled,
        "chat_id": row.chat_id,
        "chat_title_override": row.chat_title_override,
        "resolved_chat_title": row.resolved_chat_title,
        "community_name": display_name(row),
        "join_url_override": row.join_url_override,
        "resolved_join_url": row.resolved_join_url,
        "join_url": join_url(row),
        "discount_percent": row.discount_percent,
        "plan_ids": list(row.plan_ids or []),
        "benefits": benefits(row),
        "bot_admin_verified_at": row.bot_admin_verified_at,
    }
