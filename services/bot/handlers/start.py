import html
import logging
import re

from aiogram import F, Router
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from handlers import login
from handlers.community_offer import show_start_community_offer
from handlers.stars_flow import (
    send_subscription_stars_invoice,
    send_topup_stars_invoice,
)
from keyboards.inline import profile_keyboard, terms_keyboard
from keyboards.reply import main_reply_keyboard
from middlewares.i18n import detect_language, get_translations, remember_language
from services import api, payment_methods as pm
from utils import documents as documents_util
from utils.emoji import e
from utils.helpers import (
    answer_error,
    current_plan_label,
    error_text,
    format_ban_message,
    format_date,
    format_name,
    frozen_action_text,
    gift_hold_notice,
    is_subscription_frozen,
    maintenance_guard,
    subscription_status_text,
)

logger = logging.getLogger(__name__)
router = Router()
_TERMS_ACCEPT_CALLBACKS = {"terms:accept", "terms:accept:new"}

# Current bot referral validation: 6-12 chars with 0/O/1/I excluded. Backend
# custom codes are broader, so login payloads are checked first in cmd_start.
# A plain start payload can be both a referral code and a campaign label:
# both are forwarded and the backend resolves the non-conflicting namespace.
_REFERRAL_CODE_RE = re.compile(r"^[23456789ABCDEFGHJKLMNPQRSTUVWXYZ]{6,12}$", re.IGNORECASE)
_CAMPAIGN_LABEL_RE = re.compile(r"^[A-Za-z0-9_-]{1,62}$")
# Prefixes owned by built-in deep links or by the retired `c_` campaign form.
# The backend reserves them case-insensitively, so they are never labels.
_RESERVED_START_PREFIXES = ("login", "topup_", "pay_", "c_")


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
    hold_notice = gift_hold_notice(user, t)
    if hold_notice:
        text += "\n\n" + hold_notice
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


async def _terms_document_lines(lang: str, t: dict) -> list[str]:
    public_origin = api.require_public_origin()
    try:
        backend_documents = await api.get_documents(lang)
    except Exception as exc:
        if not api.was_backend_failure_logged(exc):
            logger.warning("get_documents for terms gate failed (%s)", type(exc).__name__)
        backend_documents = []

    by_slug: dict[str, dict] = {}
    for document in backend_documents:
        if not isinstance(document, dict):
            continue
        slug = str(document.get("slug") or "").strip()
        if slug:
            by_slug[slug] = document

    lines = []
    legal_slugs = set()
    for slug, name_key, icon_key in documents_util.LEGAL_DOCUMENTS:
        row = by_slug.get(slug, {})
        name = str(row.get("name") or "").strip() or t[name_key]
        url = (
            documents_util.backend_document_url(row)
            or documents_util.legal_document_url(public_origin, slug)
        )
        lines.append(f"{e(icon_key)} {documents_util.format_document_item(t, url, name)}")
        legal_slugs.add(slug)

    for slug, row in by_slug.items():
        if slug in legal_slugs:
            continue
        name = str(row.get("name") or "").strip()
        url = documents_util.backend_document_url(row)
        if not name or not url:
            logger.warning("Skipping terms-gate document without a valid backend URL")
            continue
        lines.append(documents_util.format_document_item(t, url, name))
    return lines


async def _show_terms_gate(send, t: dict, lang: str, is_new_user: bool = False) -> None:
    try:
        lines = await _terms_document_lines(lang, t)
    except api.PublicOriginUnavailableError as exc:
        logger.error("Terms gate cannot render document links: %s", exc)
        await send(error_text(t, exc=exc), parse_mode="HTML")
        return
    await send(
        "\n".join(lines) + "\n\n" + t["terms_text"],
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
    """Plain campaign label from the bot link (`?start=<label>`).

    The retired `c_<label>` form is not stripped or forwarded any more, and
    built-in payloads (`login`, `topup_`, `pay_`) keep priority.
    """
    if not args:
        return None
    if args.lower().startswith(_RESERVED_START_PREFIXES):
        return None
    return args if _CAMPAIGN_LABEL_RE.fullmatch(args) else None


def _parse_start_args(args: str | None) -> tuple[str | None, str | None, int | None, tuple[int, int] | None]:
    campaign_label = _parse_campaign_label(args)
    # A plain payload can match both namespaces; the backend resolves which
    # existing entity it is, so both fields are forwarded.
    referral_code = args if args and _REFERRAL_CODE_RE.match(args) else None
    return campaign_label, referral_code, _parse_topup_amount(args), _parse_pay_deeplink(args)


def _preferred_language(status: dict, language_code: str | None) -> str:
    stored = status.get("language_code")
    if stored in {"ru", "en"}:
        return stored
    return detect_language(language_code)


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


async def _send_pay_deeplink_stars(
    message: Message,
    plan_id: int,
    period_id: int,
    t: dict,
    lang: str,
    brand_name: str | None = None,
) -> None:
    """Look up the requested plan/period and reserve a Stars invoice for it."""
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

    await send_subscription_stars_invoice(
        message, t, message.from_user.id, plan, period, brand_name=brand_name,
    )


@router.message(CommandStart())
async def cmd_start(message: Message, t: dict, state: FSMContext | None = None) -> None:
    from_user = message.from_user
    parts = (message.text or "").split(maxsplit=1)
    args = parts[1] if len(parts) > 1 else None

    is_login_payload, login_code = login.parse_start_login_payload(args)
    if is_login_payload:
        # Website login codes are confirmed before the terms gate and ordinary
        # start parsing: a valid code is the user's website consent, while an
        # invalid one must not fall through to referral/campaign/topup/pay.
        if login_code is None:
            await login.answer_invalid_login_code(message, t)
        else:
            await login.confirm_login_code(message, t, login_code)
        return

    _, _, topup_amount, pay_deeplink = _parse_start_args(args)

    try:
        status = await api.get_bot_terms_status(from_user.id)
    except Exception as exc:
        logger.error("get_bot_terms_status failed: %s", exc)
        await message.answer(error_text(t, exc=exc), parse_mode="HTML")
        return

    if not status["terms_accepted"]:
        lang = _preferred_language(status, from_user.language_code)
        remember_language(from_user.id, lang)
        # Telegram's callback for the gate only carries the gate message, not
        # the original /start payload, so keep it until terms:accept.
        if state is not None:
            await state.update_data(start_args=args)
        await _show_terms_gate(
            message.answer, get_translations(lang), lang, is_new_user=not status["user_exists"]
        )
        return

    try:
        user = await api.get_user(from_user.id)
    except Exception as exc:
        logger.error("get_user failed: %s", exc)
        await message.answer(error_text(t, exc=exc), parse_mode="HTML")
        return
    if not user:
        await message.answer(error_text(t), parse_mode="HTML")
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
                if topup_amount and topup_amount > 0 and stars_enabled:
                    await send_topup_stars_invoice(
                        message, t, from_user.id, topup_amount, brand_name=brand_name,
                    )
                elif pay_deeplink and stars_enabled:
                    await _send_pay_deeplink_stars(
                        message, pay_deeplink[0], pay_deeplink[1], t, language,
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
async def cb_accept_terms(
    call: CallbackQuery, t: dict, state: FSMContext | None = None,
) -> None:
    from_user = call.from_user
    lang = detect_language(getattr(from_user, "language_code", None))
    remember_language(from_user.id, lang)
    t = get_translations(lang)
    # The callback message is the gate text; the original /start payload was
    # kept in FSM state when the gate was shown.
    args = (await state.get_data()).get("start_args") if state is not None else None
    campaign_label, referral_code, _, _ = _parse_start_args(args)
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
        user = await api.accept_bot_terms(
            telegram_id=from_user.id,
            username=getattr(from_user, "username", None),
            first_name=getattr(from_user, "first_name", None),
            last_name=getattr(from_user, "last_name", None),
            language_code=lang,
            referral_code=referral_code,
            campaign_label=campaign_label,
        )
    except Exception as exc:
        logger.error("accept_bot_terms failed: %s", exc)
        await answer_error(call, t, exc=exc)
        return

    if state is not None:
        # The payload has been forwarded (or the account already existed);
        # do not let an old gate button replay it.
        await state.clear()

    if user.get("is_banned"):
        await call.message.answer(format_ban_message(t, user))
        await call.answer()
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
