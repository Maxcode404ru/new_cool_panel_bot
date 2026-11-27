import html
import logging
import re

from aiogram import F, Router
from aiogram.filters import CommandStart
from aiogram.types import CallbackQuery, LabeledPrice, Message

from config import settings
from handlers.community_offer import show_start_community_offer
from keyboards.inline import profile_keyboard, terms_keyboard
from keyboards.reply import main_reply_keyboard
from middlewares.i18n import detect_language, get_translations, remember_language
from services import api, payment_methods as pm
from utils.emoji import e
from utils.helpers import (
    answer_error,
    calc_stars,
    current_plan_label,
    error_text,
    format_ban_message,
    format_date,
    format_name,
    frozen_action_text,
    is_subscription_frozen,
    maintenance_guard,
    plan_display_name,
    plan_traffic_label,
    stars_invoice_title,
    subscription_status_text,
)
from utils.stars_payload import build_subscription_stars_payload, build_topup_stars_payload

logger = logging.getLogger(__name__)
router = Router()
_TERMS_ACCEPT_CALLBACKS = {"terms:accept", "terms:accept:new"}

# Referral codes: uppercase letters+digits excluding 0/O/1/I, 6-12 chars —
# mirrors backend/app/services/user_service.py's _REFERRAL_CODE_RE. Other
# deep-link formats use distinct prefixes: c_<label>, topup_<n>, pay_<a>_<b>.
_REFERRAL_CODE_RE = re.compile(r"^[23456789ABCDEFGHJKLMNPQRSTUVWXYZ]{6,12}$", re.IGNORECASE)
_CAMPAIGN_START_RE = re.compile(r"^c_([A-Za-z0-9_-]{1,62})$")


def build_profile_text(user: dict, t: dict) -> str:
    name = html.escape(format_name(user, t))
    plan_name = html.escape(current_plan_label(user, t))
    status_text = subscription_status_text(user, t)
    balance = float(user.get("balance", 0))
    reg_date = format_date(user.get("created_at"))

    text = t["profile_text"].format(
        e_user=e("user"),
        e_id=e("id"),
        e_name=e("name"),
        e_plan=e("plan"),
        e_balance=e("balance"),
        e_calendar=e("calendar"),
        telegram_id=user["telegram_id"],
        name=name,
        plan_name=plan_name,
        status=status_text,
        balance=f"{balance:.2f}",
        reg_date=reg_date,
    )
    if is_subscription_frozen(user):
        text += "\n\n" + frozen_action_text(user, t)
    return text


def build_welcome_text(
    user: dict, t: dict, welcome_key: str, brand_name: str | None = None,
) -> str:
    template = t[welcome_key]
    if "{brand}" in template and not brand_name:
        raise ValueError("branding name is required by the welcome template")
    return template.format(
        name=html.escape(format_name(user, t)),
        brand=html.escape(brand_name or "", quote=False),
    )


async def show_profile(target, user: dict, t: dict, edit: bool = False) -> None:
    text = build_profile_text(user, t)
    has_sub = user.get("subscription_status") == "active"
    kb = profile_keyboard(t, has_subscription=has_sub)

    if edit and isinstance(target, CallbackQuery):
        await target.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    elif isinstance(target, CallbackQuery):
        await target.message.answer(text, reply_markup=kb, parse_mode="HTML")
    else:
        await target.answer(text, reply_markup=kb, parse_mode="HTML")


def _needs_terms(user: dict) -> bool:
    return settings.terms_agreement_enabled and not user.get("terms_accepted_at")


async def _show_terms_gate(send, t: dict, is_new_user: bool = False) -> None:
    await send(
        t["terms_text"].format(e_agreement=e("agreement"), e_privacy=e("privacy")),
        parse_mode="HTML",
        reply_markup=terms_keyboard(t, is_new_user=is_new_user),
        disable_web_page_preview=True,
    )


def _parse_topup_amount(args: str | None) -> int | None:
    """Cabinet-initiated topup deep-link: /start?start=topup_<amount_rub>.
    Just format parsing — the live minimum is checked where this is used,
    once payment methods have been fetched."""
    if not args or not args.startswith("topup_"):
        return None
    try:
        return int(args.split("_", 1)[1])
    except (ValueError, IndexError):
        return None


def _parse_campaign_label(args: str | None) -> str | None:
    if not args:
        return None
    match = _CAMPAIGN_START_RE.fullmatch(args)
    return match.group(1) if match else None


async def _send_topup_stars_invoice(
    message: Message,
    amount: int,
    methods: list[dict],
    t: dict,
    brand_name: str | None = None,
) -> None:
    if brand_name is None:
        try:
            brand_name = await api.get_branding_name()
        except Exception as exc:
            logger.error("get_branding_name for Stars top-up failed: %s", exc)
            await message.answer(error_text(t, exc=exc), parse_mode="HTML")
            return

    stars = calc_stars(float(amount), pm.stars_rate_to_rub(methods), settings.stars_min_amount)
    payload = build_topup_stars_payload(message.from_user.id, stars)
    title = stars_invoice_title(t["topup_stars_title"], brand_name)
    await message.answer_invoice(
        title=title,
        description=t["topup_stars_description"].format(amount=amount),
        payload=payload,
        currency="XTR",
        prices=[LabeledPrice(label=title, amount=stars)],
    )


def _parse_pay_deeplink(args: str | None) -> tuple[int, int] | None:
    """Cabinet-initiated subscription deep-link: /start?start=pay_<plan_id>_<period_id>."""
    if not args or not args.startswith("pay_"):
        return None
    parts = args.split("_")
    if len(parts) != 3:
        return None
    try:
        return int(parts[1]), int(parts[2])
    except ValueError:
        return None


async def _send_subscription_stars_invoice(
    message: Message,
    plan_id: int,
    period_id: int,
    methods: list[dict],
    t: dict,
    lang: str,
    brand_name: str | None = None,
) -> None:
    """Look up the requested plan/period and send a Stars invoice for it, if valid."""
    try:
        plans = await api.get_plans(lang, message.from_user.id)
    except Exception as exc:
        logger.error("get_plans failed for pay deeplink: %s", exc)
        await message.answer(error_text(t, exc=exc), parse_mode="HTML")
        return

    plan = next((p for p in plans if p["id"] == plan_id), None)
    if not plan or plan.get("plan_type") != "periodic":
        return
    period = next((p for p in plan.get("periods", []) if p["id"] == period_id), None)
    if not period:
        return

    try:
        quote = await api.quote_subscription(message.from_user.id, plan_id, period_id)
    except Exception as exc:
        logger.error("quote_subscription failed for pay deeplink: %s", exc)
        await message.answer(error_text(t, exc=exc), parse_mode="HTML")
        return
    if quote.get("error_code"):
        # Same silent-skip as the missing-plan/period cases above — this is a
        # deep link with no screen to show a rejection message on.
        return
    price = quote["total"]

    stars = calc_stars(float(price), pm.stars_rate_to_rub(methods), settings.stars_min_amount)
    traffic_label = plan_traffic_label(plan, t)
    try:
        payload = build_subscription_stars_payload(
            plan_id=plan_id,
            period_id=period_id,
            telegram_id=message.from_user.id,
            quoted_plan_price_rub=quote["plan_price"],
            promo_code=quote.get("promo_code"),
        )
    except (ArithmeticError, KeyError, TypeError, ValueError) as exc:
        logger.error("Stars invoice payload creation failed for pay deeplink: %s", exc)
        await message.answer(error_text(t), parse_mode="HTML")
        return

    if brand_name is None:
        try:
            brand_name = await api.get_branding_name()
        except Exception as exc:
            logger.error("get_branding_name for Stars subscription failed: %s", exc)
            await message.answer(error_text(t, exc=exc), parse_mode="HTML")
            return

    await message.answer_invoice(
        title=stars_invoice_title(
            t["payment_stars_title"], brand_name, plan_display_name(plan),
        ),
        description=t["payment_stars_description"].format(
            days=period["duration_days"],
            traffic=traffic_label,
        ),
        payload=payload,
        currency="XTR",
        prices=[LabeledPrice(label=plan_display_name(plan), amount=stars)],
    )


@router.message(CommandStart())
async def cmd_start(message: Message, t: dict) -> None:
    from_user = message.from_user
    args = message.text.split(maxsplit=1)[1] if len(message.text.split()) > 1 else None
    campaign_label = _parse_campaign_label(args)
    referral_code = (
        args
        if campaign_label is None and args and _REFERRAL_CODE_RE.match(args)
        else None
    )
    topup_amount = _parse_topup_amount(args)
    pay_deeplink = _parse_pay_deeplink(args)

    try:
        user = await api.register_user(
            telegram_id=from_user.id,
            username=from_user.username,
            first_name=from_user.first_name,
            last_name=from_user.last_name,
            referral_code=referral_code,
            campaign_label=campaign_label,
        )
    except Exception as exc:
        logger.error("register_user failed: %s", exc)
        await message.answer(
            error_text(t, exc=exc), parse_mode="HTML",
        )
        return

    if user.get("is_banned"):
        t_ban = get_translations(user.get("language_code") or "ru")
        await message.answer(format_ban_message(t_ban, user))
        return

    is_first_time = not user.get("language_selected")
    if is_first_time:
        detected_lang = detect_language(from_user.language_code)
        try:
            user = await api.set_language(from_user.id, detected_lang)
        except Exception as exc:
            logger.error("auto-detect set_language failed: %s", exc)

    remember_language(from_user.id, user.get("language_code") or "ru")
    t = get_translations(user.get("language_code") or "ru")

    if _needs_terms(user):
        await _show_terms_gate(message.answer, t, is_new_user=is_first_time)
        return

    brand_name = None
    if is_first_time:
        try:
            brand_name = await api.get_branding_name()
        except Exception as exc:
            logger.error("get_branding_name for welcome failed: %s", exc)
            await message.answer(error_text(t, exc=exc), parse_mode="HTML")
            return

    if topup_amount or pay_deeplink:
        language = user.get("language_code") or "ru"
        if await maintenance_guard(message, t, language):
            try:
                methods = await api.get_payment_methods()
            except Exception as exc:
                logger.error("get_payment_methods for start deeplink failed: %s", exc)
                await message.answer(error_text(t, exc=exc), parse_mode="HTML")
            else:
                stars_enabled = pm.stars_enabled(methods)
                if topup_amount and stars_enabled and topup_amount >= pm.stars_topup_min_amount(methods):
                    await _send_topup_stars_invoice(message, topup_amount, methods, t, brand_name)
                elif pay_deeplink and stars_enabled:
                    await _send_subscription_stars_invoice(
                        message, pay_deeplink[0], pay_deeplink[1], methods, t, language,
                        brand_name,
                    )

    welcome_key = "welcome_new" if is_first_time else "welcome_back"
    if welcome_key == "welcome_new" and brand_name is None:
        try:
            brand_name = await api.get_branding_name()
        except Exception as exc:
            logger.error("get_branding_name for welcome failed: %s", exc)
            await message.answer(error_text(t, exc=exc), parse_mode="HTML")
            return
    await message.answer(
        build_welcome_text(user, t, welcome_key, brand_name),
        reply_markup=main_reply_keyboard(t),
    )
    await show_profile(message, user, t)
    await show_start_community_offer(message, from_user.id, t)


@router.callback_query(F.data.in_(_TERMS_ACCEPT_CALLBACKS))
async def cb_accept_terms(call: CallbackQuery, t: dict) -> None:
    is_new_user = call.data == "terms:accept:new"
    brand_name = None
    if is_new_user:
        try:
            brand_name = await api.get_branding_name()
        except Exception as exc:
            logger.error("get_branding_name for terms acceptance failed: %s", exc)
            await call.message.answer(error_text(t, exc=exc), parse_mode="HTML")
            await call.answer()
            return

    try:
        user = await api.accept_terms(call.from_user.id)
    except Exception as exc:
        logger.error("accept_terms failed: %s", exc)
        await answer_error(call, t, exc=exc)
        return

    await call.message.edit_text(t["terms_accepted"].format(e_ok=e("success")), parse_mode="HTML")
    await call.message.answer(
        build_welcome_text(
            user,
            t,
            "welcome_new" if is_new_user else "welcome_back",
            brand_name,
        ),
        reply_markup=main_reply_keyboard(t),
    )
    await show_profile(call, user, t)
    await show_start_community_offer(call.message, call.from_user.id, t)
    await call.answer()
