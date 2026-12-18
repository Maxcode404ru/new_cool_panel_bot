import html
import logging
import math
from datetime import datetime
from decimal import Decimal

from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from services import api
from utils.emoji import e, e_plain

logger = logging.getLogger(__name__)


async def answer_telegram_unavailable(target: Message, t: dict) -> None:
    """Best-effort localized notice after a final Telegram delivery failure."""
    try:
        await target.answer(
            t["error_backend_unavailable"].format(e_warn=e("warning")),
            parse_mode="HTML",
        )
    except Exception:
        pass


def format_date(iso: str | None) -> str:
    if not iso:
        return "—"
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return dt.strftime("%d.%m.%Y")
    except Exception:
        return iso


def format_datetime(iso: str | None) -> str:
    if not iso:
        return "—"
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return dt.strftime("%d.%m.%Y %H:%M")
    except Exception:
        return iso


# answerCallbackQuery caps its text at 200 characters and fails the whole call
# when that is exceeded, so an alert carrying an admin-written ban reason is
# truncated rather than lost.
ALERT_MAX_CHARS = 200
TELEGRAM_INVOICE_TITLE_MAX_LENGTH = 32


def _truncate_invoice_text(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    if limit <= 0:
        return ""
    if limit == 1:
        return "…"
    return value[:limit - 1].rstrip() + "…"


def stars_invoice_title(template: str, brand_name: str, plan_name: str | None = None) -> str:
    """Format a localized Stars title and keep it within Telegram's 32-character limit."""
    if plan_name is None:
        static = template.format(brand="")
        brand_limit = max(0, TELEGRAM_INVOICE_TITLE_MAX_LENGTH - len(static))
        return template.format(brand=_truncate_invoice_text(brand_name, brand_limit))

    static = template.format(brand="", plan_name="")
    dynamic_limit = max(0, TELEGRAM_INVOICE_TITLE_MAX_LENGTH - len(static))
    # Keep both identifying parts visible when an admin-configured brand or a
    # plan label is longer than the Telegram invoice title permits.
    brand_limit = min(len(brand_name), max(1, dynamic_limit // 3))
    plan_limit = max(0, dynamic_limit - brand_limit)
    title = template.format(
        brand=_truncate_invoice_text(brand_name, brand_limit),
        plan_name=_truncate_invoice_text(plan_name, plan_limit),
    )
    return _truncate_invoice_text(title, TELEGRAM_INVOICE_TITLE_MAX_LENGTH)


def format_ban_message(t: dict, user: dict) -> str:
    """Builds the ban message shown to the user — reason/until are appended
    only when the admin actually set them (both optional). Plain text only
    (no HTML tags) since this is also used for CallbackQuery.answer(...,
    show_alert=True), which renders plain text, unlike message.answer()."""
    lines = [t["error_banned"]]
    reason = user.get("ban_reason")
    until = user.get("ban_until")
    if reason:
        lines.append(t["error_banned_reason"].format(reason=reason))
    if until:
        lines.append(t["error_banned_until"].format(until=format_datetime(until)))
    lines.append(t["error_banned_access"])
    return "\n".join(lines)


def format_name(user_data: dict, t: dict) -> str:
    first = user_data.get("first_name") or ""
    last = user_data.get("last_name") or ""
    name = f"{first} {last}".strip()
    return name or t["profile_default_name"]


def plan_display_name(plan: dict) -> str:
    """User-facing catalog label; `name` stays the stable plan key."""
    return str(plan.get("display_name") or "").strip() or str(plan["name"])


def is_giftable_plan(plan: dict | None) -> bool:
    """Gifts are limited to periodic public plans with at least one period.

    Older backend responses omit ``is_public``; only an explicit false makes
    the plan non-public, so those older catalogs keep their gift entry.
    """
    return bool(
        plan
        and plan.get("plan_type") == "periodic"
        and plan.get("periods")
        and plan.get("is_public") is not False
    )


def gift_quote_error_text(exc: BaseException, t: dict) -> str | None:
    """Map gift-specific quote HTTP errors to the localized gift notice."""
    if isinstance(exc, api.ApiHttpError) and exc.detail in {
        "gift_period_required",
        "gift_plan_missing",
        "gift_plan_not_public",
        "gift_activation_failed",
    }:
        return t["gift_unavailable"].format(e_warn=e("error"), e_error=e("error"))
    return None


def current_plan_label(user: dict, t: dict) -> str:
    return user.get("current_plan_display_name") or user.get("current_plan_name") or t["plan_none"]


def is_subscription_frozen(user: dict | None) -> bool:
    return bool(user and user.get("subscription_frozen_at"))


def frozen_days(user: dict) -> int:
    try:
        seconds = int(user.get("subscription_frozen_seconds") or 0)
    except (TypeError, ValueError):
        return 0
    return max(0, math.ceil(seconds / 86400))


def balance_debt(user: dict) -> Decimal:
    try:
        balance = Decimal(str(user.get("balance", 0)))
    except (ArithmeticError, ValueError):
        return Decimal(0)
    return -balance if balance < 0 else Decimal(0)


def frozen_action_text(user: dict, t: dict) -> str:
    debt = balance_debt(user)
    if debt > 0:
        return t["subscription_frozen_topup"].format(amount=f"{debt:.2f}")
    return t["subscription_frozen_resuming"]


def frozen_notice(user: dict, t: dict) -> str:
    """Full paused-subscription block, or "" when the subscription is not frozen."""
    if not is_subscription_frozen(user):
        return ""
    return t["subscription_frozen_notice"].format(
        e_frozen=e("status_frozen"),
        days=frozen_days(user),
        action=frozen_action_text(user, t),
    )


GIFT_HOLD_PERSONAL = "personal_period"
GIFT_HOLD_PAUSED = "gift_paused"


def gift_hold_notice(user: dict | None, t: dict) -> str:
    """Explain paused gift time without naming the buyer or their balance.

    `personal_period` means the user's own paid period is still running, so
    nothing is paused for them yet and no notice is shown. A missing field
    (older backend) is treated the same as null.
    """
    status = (user or {}).get("gift_hold_status")
    if status == GIFT_HOLD_PAUSED:
        return t["subscription_gift_paused_notice"].format(e_warn=e("warning"))
    # GIFT_HOLD_PERSONAL keeps the user's own paid period; null/absent is an
    # older backend with no held gifts.
    return ""


def subscription_success_text(user: dict | None, t: dict) -> str:
    """Body after a paid subscription; a term paid while in debt stays frozen."""
    if is_subscription_frozen(user):
        return t["payment_success_frozen"].format(e_ok=e("success")) + "\n\n" + frozen_notice(user, t)
    expires = format_date(user.get("subscription_expires_at")) if user else "—"
    text = t["payment_success"].format(e_ok=e("success"), expires=expires, e_connection=e("connection"))
    hold = gift_hold_notice(user, t)
    return text + ("\n\n" + hold if hold else "")


def topup_success_text(balance, user: dict | None, t: dict) -> str:
    text = t["payment_topup_success"].format(e_ok=e("success"), balance=balance)
    notice = frozen_notice(user, t) if user else ""
    return f"{text}\n\n{notice}" if notice else text


def subscription_status_text(user: dict, t: dict) -> str:
    if is_subscription_frozen(user):
        return t["subscription_frozen"].format(e_frozen=e("status_frozen"), days=frozen_days(user))
    status = user.get("subscription_status", "inactive")
    expires = format_date(user.get("subscription_expires_at"))
    if status == "active":
        return t["subscription_active"].format(e_ok=e("status_active"), expires=expires)
    elif status == "expired":
        return t["subscription_expired"].format(e_exp=e("status_expired"), expires=expires)
    return t["subscription_inactive"].format(e_no=e("status_inactive"))


def plan_traffic_label(plan: dict, t: dict) -> str:
    limit = plan.get("traffic_limit_bytes")
    if not limit:
        return t["plan_traffic_unlimited"]
    gb = limit / (1024 ** 3)
    return t["plan_traffic_gb"].format(gb=int(gb) if gb == int(gb) else f"{gb:.1f}")


_TRAFFIC_RESET_MODE_KEYS = {
    "global_monthly": "subscription_traffic_reset_global",
    "billing_cycle_monthly": "subscription_traffic_reset_billing",
}


def traffic_reset_at_label(user: dict, t: dict) -> str:
    """Planned next traffic reset date, or "" for unknown/legacy responses."""
    key = _TRAFFIC_RESET_MODE_KEYS.get(user.get("traffic_reset_mode"))
    reset_at = user.get("traffic_reset_at")
    if not key or not reset_at:
        return ""
    date = format_date(reset_at)
    if date == "—":
        return ""
    return t[key].format(date=date)


def subscription_traffic_block(user: dict, t: dict) -> str:
    """Subscription-screen traffic limit and next-reset block, prefixed for embedding."""
    lines = []
    if "traffic_limit_bytes" in user:
        lines.append(t["subscription_traffic_limit"].format(
            e_traffic=e("traffic"),
            traffic=plan_traffic_label(user, t),
        ))
    reset = traffic_reset_at_label(user, t)
    if reset:
        lines.append(reset)
    return "\n" + "\n".join(lines) if lines else ""


def _error_text(t: dict, key: str, exc: Exception | None, plain: bool) -> str:
    emoji = e_plain if plain else e
    if isinstance(exc, api.ApiRateLimitError):
        return t["error_rate_limit"].format(
            e_warn=emoji("warning"), seconds=exc.retry_after,
        )
    if isinstance(exc, api.ApiHttpError) and exc.detail == "gift_plan_not_public":
        return t["gift_unavailable"].format(
            e_warn=emoji("error"), e_error=emoji("error"),
        )
    if api.is_payment_provider_error(exc):
        return t["error_payment_provider"].format(e_error=emoji("error"))
    if isinstance(exc, api.ApiHttpError) and exc.status == 503 and exc.detail == "maintenance_active":
        if plain:
            return t["maintenance_plain"].format(message=t["maintenance_default"])
        return t["technical_works"].format(e_maintenance=emoji("maintenance"))
    if api.is_backend_unavailable(exc):
        return t["error_backend_unavailable"].format(e_warn=emoji("warning"))
    return t[key].format(e_error=emoji("error"), e_warn=emoji("error"))


def error_text(t: dict, key: str = "error_generic", exc: Exception | None = None) -> str:
    """Error body for message/edit_text call sites."""
    return _error_text(t, key, exc, plain=False)


def plain_error_text(t: dict, key: str = "error_generic", exc: Exception | None = None) -> str:
    """Error body without HTML markup for plain Telegram messages."""
    return _error_text(t, key, exc, plain=True)


async def answer_error(
    call: CallbackQuery,
    t: dict,
    key: str = "error_generic",
    exc: Exception | None = None,
) -> None:
    """Alert popups render plain text, so they get the plain fallback emoji."""
    await call.answer(plain_error_text(t, key, exc), show_alert=True)


async def _resolve_active_user(telegram_id: int, t: dict) -> tuple[dict | None, str | None]:
    """Returns (user, error_text). error_text is plain text so the same result
    works for alert popups and for plain messages."""
    try:
        user = await api.get_user(telegram_id)
    except Exception as exc:
        logger.error("get_user failed: %s", exc)
        return None, plain_error_text(t, exc=exc)
    if not user:
        return None, plain_error_text(t)
    if user.get("is_banned"):
        return None, format_ban_message(t, user)
    return user, None


async def get_user_or_error(call: CallbackQuery, t: dict) -> dict | None:
    """Fetches the calling user, rejecting (with a user-facing alert) if
    they're not found, banned, or the backend call itself fails. Shared by
    every handler that needs to gate on ban status before proceeding —
    always use this instead of calling services.api.get_user() directly in
    a handler, so a banned user can never reach a screen that skips it.
    Every screen that can lead to a charge goes through this gate: the
    backend's internal payment endpoints do not check the ban flag."""
    user, error = await _resolve_active_user(call.from_user.id, t)
    if error:
        await call.answer(error[:ALERT_MAX_CHARS], show_alert=True)
    return user


async def block_reason(telegram_id: int, t: dict) -> str | None:
    """Plain-text reason the user must not proceed — banned, unknown, or the
    backend could not confirm — or None when they may. For surfaces that
    answer through their own API (pre-checkout), where the helpers above
    cannot reply. Fails closed on purpose: rejecting a pre-checkout costs the
    user nothing, while letting it through charges them for a payment the
    backend may then refuse."""
    _, error = await _resolve_active_user(telegram_id, t)
    return error


async def get_user_or_error_message(message: Message, t: dict) -> dict | None:
    """Message-handler counterpart of get_user_or_error, for the free-text
    FSM steps (top-up amount, promo code) that also reach a charge."""
    user, error = await _resolve_active_user(message.from_user.id, t)
    if error:
        await message.answer(error)
    return user


def maintenance_text(status: dict, t: dict, plain: bool = False) -> str:
    message = str(status.get("message") or "").strip()
    if plain:
        return t["maintenance_plain"].format(
            message=message or t["maintenance_default"],
        )
    if not message:
        return t["technical_works"].format(e_maintenance=e("maintenance"))
    return t["maintenance_active"].format(
        e_maintenance=e("maintenance"), message=html.escape(message),
    )


async def maintenance_guard(
    target: CallbackQuery | Message,
    t: dict,
    lang: str,
    back_callback: str = "menu:back",
) -> bool:
    """Stops a user-changing flow when backend maintenance is active.

    A failed status check is fail-open here because the backend remains the
    final authority and rejects protected mutations itself.
    """
    try:
        status = await api.get_maintenance(lang)
    except api.ApiRateLimitError as exc:
        if isinstance(target, CallbackQuery):
            await answer_error(target, t, exc=exc)
        else:
            await target.answer(error_text(t, exc=exc), parse_mode="HTML")
        return False
    except Exception as exc:
        logger.warning("maintenance status check failed: %s", exc)
        return True

    if not status.get("active"):
        return True

    text = maintenance_text(status, t)
    from keyboards.inline import back_keyboard

    if isinstance(target, CallbackQuery):
        await target.message.edit_text(
            text,
            parse_mode="HTML",
            reply_markup=back_keyboard(t, back_callback),
        )
        await target.answer()
    else:
        await target.answer(
            text,
            parse_mode="HTML",
            reply_markup=back_keyboard(t, back_callback),
        )
    return False


async def get_cached_plan(state: FSMContext, plan_id: int) -> dict | None:
    """Reads the plan dict menu.py's plan/period-selection screens stash in
    FSM state, instead of every downstream step of the purchase chain
    (Stars/Heleket/Platega/balance) re-fetching the full catalog on its own —
    a single purchase used to trigger 4-6 redundant `GET /plans` round trips.
    Falls back to a fresh fetch if the cached plan is missing or stale
    (defensive — should only happen if a handler is reached out of the
    normal plan-selection flow)."""
    data = await state.get_data()
    cached = data.get("plan")
    if cached and cached.get("id") == plan_id:
        return cached
    plans = await api.get_plans(data.get("plan_language"), data.get("plan_telegram_id"))
    return next((p for p in plans if p["id"] == plan_id), None)
