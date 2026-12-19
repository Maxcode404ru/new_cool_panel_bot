import html
import logging

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import (
    CallbackQuery,
    ChatMemberUpdated,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    Update,
)

from services import api

logger = logging.getLogger(__name__)
router = Router()

_CHECK_CALLBACK = "community_offer:check"


def _community_name(offer: dict) -> str | None:
    name = offer.get("community_name")
    return html.escape(str(name)) if name else None


def _discount_percent(offer: dict) -> int | None:
    try:
        percent = int(offer["discount_percent"])
    except (KeyError, TypeError, ValueError):
        return None
    return percent if 1 <= percent <= 100 else None


def _free_subscription(offer: dict) -> dict | None:
    benefits = offer.get("benefits")
    if not isinstance(benefits, dict):
        return None
    free = benefits.get("free_subscription")
    if not isinstance(free, dict):
        return None
    plan_id = free.get("plan_id")
    duration_days = free.get("duration_days")
    if (
        isinstance(plan_id, bool)
        or not isinstance(plan_id, int)
        or plan_id <= 0
        or isinstance(duration_days, bool)
        or not isinstance(duration_days, int)
        or not 1 <= duration_days <= 365
    ):
        return None
    return free


def _offer_text(key: str, offer: dict, t: dict) -> str | None:
    name = _community_name(offer)
    if name is None:
        return None

    benefits = offer.get("benefits")
    discount_enabled = (
        benefits.get("discount_enabled", True) is True
        if isinstance(benefits, dict)
        else True
    )
    percent = _discount_percent(offer) if discount_enabled else None
    lines = []
    if percent is not None:
        discount_key = (
            "community_offer_discount_active"
            if key == "community_offer_active"
            else "community_offer_discount_after_join"
        )
        lines.append(t[discount_key].format(percent=percent))

    free = _free_subscription(offer)
    claim_status = offer.get("free_subscription_claim_status")
    if free is not None:
        if claim_status == "claimed":
            lines.append(t["community_offer_free_claimed"])
        elif claim_status == "available" and key == "community_offer_active":
            lines.append(
                t["community_offer_free_available"].format(
                    duration_days=free["duration_days"],
                )
            )
        elif claim_status == "available" or (
            claim_status is None
            and key in {"community_offer_invite", "community_offer_unverified"}
        ):
            lines.append(t["community_offer_free_check"])

    if not lines:
        return None
    return t[key].format(community_name=name, benefits_text="\n".join(lines))


def _offer_keyboard(offer: dict, t: dict) -> InlineKeyboardMarkup:
    rows = []
    join_url = offer.get("join_url")
    if join_url:
        rows.append([InlineKeyboardButton(text=t["community_offer_join"], url=join_url)])
    rows.append([InlineKeyboardButton(
        text=t["community_offer_check"], callback_data=_CHECK_CALLBACK,
    )])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _merge_offer(initial: dict, current: dict) -> dict:
    merged = dict(initial)
    merged.update(current)
    for field in ("community_name", "join_url", "discount_percent", "chat_id"):
        if merged.get(field) is None:
            merged[field] = initial.get(field)
    return merged


async def _edit_offer_message(message: Message, text: str, **kwargs) -> None:
    try:
        await message.edit_text(text, **kwargs)
    except TelegramBadRequest as exc:
        if "message is not modified" not in exc.message:
            raise


async def show_start_community_offer(message: Message, telegram_id: int, t: dict) -> None:
    try:
        initial = await api.get_telegram_community_offer(telegram_id)
    except Exception as exc:
        logger.warning("Telegram community offer lookup failed: %s", exc)
        return
    if not initial.get("enabled"):
        return

    try:
        current = await api.check_telegram_community_membership(telegram_id)
    except Exception as exc:
        logger.warning("Telegram community membership check failed on start: %s", exc)
        current = {**initial, "is_member": None, "check_available": False}

    offer = _merge_offer(initial, current)
    if not offer.get("enabled"):
        return

    if offer.get("check_available") is not True or offer.get("is_member") is None:
        key = "community_offer_unverified"
    elif offer["is_member"] is True:
        if (
            not isinstance(offer.get("benefits"), dict)
            and initial.get("is_member") is not True
        ):
            return
        key = "community_offer_active"
    else:
        key = "community_offer_invite"

    text = _offer_text(key, offer, t)
    if text is None:
        logger.warning("Enabled Telegram community offer has incomplete display data")
        return
    await message.answer(
        text,
        parse_mode="HTML",
        reply_markup=None if key == "community_offer_active" else _offer_keyboard(offer, t),
    )


@router.callback_query(F.data == _CHECK_CALLBACK)
async def cb_check_community_offer(call: CallbackQuery, t: dict) -> None:
    try:
        initial = await api.get_telegram_community_offer(call.from_user.id)
    except Exception as exc:
        logger.warning("Telegram community offer lookup failed during manual check: %s", exc)
        initial = {}

    try:
        current = await api.check_telegram_community_membership(call.from_user.id)
    except Exception as exc:
        logger.warning("Telegram community membership check failed: %s", exc)
        if initial.get("enabled"):
            offer = _merge_offer(initial, {"is_member": None, "check_available": False})
            text = _offer_text("community_offer_unverified", offer, t)
            if text:
                await _edit_offer_message(
                    call.message,
                    text,
                    parse_mode="HTML",
                    reply_markup=_offer_keyboard(offer, t),
                )
        await call.answer(t["community_offer_check_unavailable"], show_alert=True)
        return

    offer = _merge_offer(initial, current)
    if not offer.get("enabled"):
        await _edit_offer_message(
            call.message,
            t["community_offer_disabled"],
            reply_markup=None,
        )
        await call.answer()
        return

    if offer.get("check_available") is not True or offer.get("is_member") is None:
        key = "community_offer_unverified"
        keyboard = _offer_keyboard(offer, t)
    elif offer["is_member"] is True:
        key = "community_offer_active"
        keyboard = None
    else:
        key = "community_offer_invite"
        keyboard = _offer_keyboard(offer, t)

    text = _offer_text(key, offer, t)
    if text:
        await _edit_offer_message(
            call.message,
            text,
            parse_mode="HTML",
            reply_markup=keyboard,
        )
    await call.answer()


def _membership_state(member) -> bool | None:
    status = getattr(member.status, "value", member.status)
    if status in {"creator", "administrator", "member"}:
        return True
    if status == "restricted":
        return bool(member.is_member)
    if status in {"left", "kicked"}:
        return False
    return None


def _matches_configured_chat(configured_chat_id: str, event: ChatMemberUpdated) -> bool:
    if configured_chat_id == str(event.chat.id):
        return True
    username = event.chat.username
    return bool(
        configured_chat_id.startswith("@")
        and username
        and configured_chat_id[1:].casefold() == username.casefold()
    )


@router.chat_member()
async def on_community_chat_member(chat_member: ChatMemberUpdated, event_update: Update) -> None:
    member = chat_member.new_chat_member
    is_member = _membership_state(member)
    if is_member is None or member.user.is_bot:
        return

    try:
        offer = await api.get_telegram_community_offer(member.user.id)
    except Exception as exc:
        logger.warning("Telegram community offer lookup failed during member update: %s", exc)
        return

    configured_chat_id = offer.get("chat_id")
    if (
        not offer.get("enabled")
        or not configured_chat_id
        or not _matches_configured_chat(str(configured_chat_id), chat_member)
    ):
        return

    try:
        await api.report_telegram_community_member_update(
            telegram_id=member.user.id,
            chat_id=str(configured_chat_id),
            is_member=is_member,
            update_id=event_update.update_id,
        )
    except Exception as exc:
        logger.warning("Telegram community member update delivery failed: %s", exc)
