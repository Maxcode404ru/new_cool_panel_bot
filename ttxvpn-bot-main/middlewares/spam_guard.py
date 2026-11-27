import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    TelegramObject,
)

from config import settings
from middlewares.i18n import translations_for
from services import captcha as captcha_svc
from utils.emoji import e_plain

logger = logging.getLogger(__name__)


def _action_key(event: CallbackQuery | Message) -> str:
    """Bucket key for the sliding-window spam counter.

    Callbacks: keyed by exact callback_data (per-button limit).
    Messages: keyed by command (e.g. "/start") or a generic text bucket —
    catches command spam (e.g. /start flood) without rate-limiting unrelated commands together.
    """
    if isinstance(event, CallbackQuery):
        return event.data or ""
    text = event.text or event.caption or ""
    return text.split()[0] if text.startswith("/") else "msg:text"


class SpamGuardMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        is_callback = isinstance(event, CallbackQuery)
        is_message = isinstance(event, Message)

        if is_message and event.successful_payment:
            return await handler(event, data)

        if (not is_callback and not is_message) or not event.from_user:
            return await handler(event, data)

        if not settings.captcha_enabled:
            return await handler(event, data)

        uid = event.from_user.id
        action_key = _action_key(event)
        t = translations_for(event.from_user)

        async def _notify(text: str) -> None:
            if is_callback:
                await event.answer(text, show_alert=True)
            else:
                try:
                    await event.answer(text)
                except Exception as exc:
                    logger.warning("SpamGuard: failed to notify (%s)", type(exc).__name__)

        # ── User is blocked ───────────────────────────────────────────────────
        if captcha_svc.is_blocked(uid):
            minutes = captcha_svc.block_remaining_minutes(uid)
            await _notify(t["captcha_blocked_short"].format(minutes=minutes))
            return

        # ── Awaiting captcha answer ───────────────────────────────────────────
        if captcha_svc.is_awaiting_captcha(uid):
            if is_callback and action_key.startswith("captcha:"):
                try:
                    given = int(action_key.split(":")[1])
                except (IndexError, ValueError):
                    await event.answer(
                        t["error_generic"].format(e_error=e_plain("error")), show_alert=True,
                    )
                    return

                correct, attempts_left = captcha_svc.verify_answer(
                    uid, given, settings.captcha_block_minutes
                )
                if correct:
                    await event.answer(t["captcha_success"], show_alert=True)
                    try:
                        await event.message.delete()
                    except Exception:
                        pass
                elif attempts_left == 0:
                    await event.answer(
                        t["captcha_blocked"].format(minutes=settings.captcha_block_minutes),
                        show_alert=True,
                    )
                    try:
                        await event.message.delete()
                    except Exception:
                        pass
                else:
                    await event.answer(
                        t["captcha_wrong"].format(attempts=attempts_left),
                        show_alert=True,
                    )
                return

            # Messages (including repeated commands) are blocked until the captcha is passed
            await _notify(t["captcha_pending"])
            return

        # ── Don't count repeated captcha button presses ───────────────────────
        if is_callback and action_key.startswith("captcha:"):
            return await handler(event, data)

        # ── Check for spam ─────────────────────────────────────────────────────
        is_spam = captcha_svc.record_event(
            uid,
            action_key,
            settings.captcha_spam_threshold,
            settings.captcha_timeout_seconds,
        )

        if is_spam:
            question, options = captcha_svc.generate_captcha(uid, settings.captcha_attempts)
            keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [
                    InlineKeyboardButton(text=str(options[0]), callback_data=f"captcha:{options[0]}"),
                    InlineKeyboardButton(text=str(options[1]), callback_data=f"captcha:{options[1]}"),
                ],
                [
                    InlineKeyboardButton(text=str(options[2]), callback_data=f"captcha:{options[2]}"),
                    InlineKeyboardButton(text=str(options[3]), callback_data=f"captcha:{options[3]}"),
                ],
            ])
            bot = data.get("bot")
            if bot:
                try:
                    await bot.send_message(
                        uid,
                        t["captcha_text"].format(question=question),
                        parse_mode="HTML",
                        reply_markup=keyboard,
                    )
                except Exception as exc:
                    logger.warning("SpamGuard: failed to send captcha (%s)", type(exc).__name__)
            if is_callback:
                await event.answer()
            return

        return await handler(event, data)
