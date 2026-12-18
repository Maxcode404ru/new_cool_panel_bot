import html
import logging

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, InputMediaPhoto

from handlers.start import build_profile_text
from keyboards.inline import (
    back_keyboard,
    devices_overview_keyboard,
    payment_balance_keyboard,
    payment_methods_keyboard,
    periods_keyboard,
    plans_keyboard,
    profile_keyboard,
    subscription_keyboard,
)
from services import api, payment_methods as pm
from utils.emoji import e
from utils.helpers import (
    answer_error,
    error_text,
    format_datetime,
    frozen_notice,
    get_cached_plan,
    get_user_or_error,
    gift_hold_notice,
    gift_quote_error_text,
    is_giftable_plan,
    is_subscription_frozen,
    maintenance_guard,
    plan_display_name,
    subscription_traffic_block,
)
from utils.plan_catalog import plan_catalog_pages, plan_catalog_rich_message

logger = logging.getLogger(__name__)
router = Router()


async def load_plans(state: FSMContext, lang: str, telegram_id: int) -> list:
    """Plan catalog for the current selection flow, cached in FSM state so
    opening a plan does not refetch what the plans screen just fetched. Every
    entry point clears state first, so an admin catalog change still takes
    effect the next time the user opens the screen."""
    data = await state.get_data()
    if (
        data.get("plan_language") == lang
        and data.get("plan_telegram_id") == telegram_id
        and data.get("plans")
    ):
        return data["plans"]
    plans = await api.get_plans(lang, telegram_id)
    await state.update_data(
        plans=plans,
        plan_language=lang,
        plan_telegram_id=telegram_id,
    )
    return plans


async def load_device_overview(
    call: CallbackQuery, t: dict, back_callback: str = "menu:connection"
) -> dict | None:
    """Device screen data, or None after showing the unavailable notice."""
    error: Exception | None = None
    try:
        overview = await api.get_device_overview(call.from_user.id)
    except Exception as exc:
        logger.error("get_device_overview failed: %s", exc)
        error = exc
        overview = None
    if not overview:
        unavailable_text = error_text(t, exc=error) if error else t["devices_unavailable"]
        await call.message.edit_text(
            unavailable_text,
            parse_mode="HTML",
            reply_markup=back_keyboard(t, back_callback),
        )
        return None
    return overview


def _plan_description_block(plan: dict, t: dict) -> str:
    description = str(plan.get("description") or "").strip()
    if not description:
        return ""
    return t["plan_description"].format(description=html.escape(description))


@router.callback_query(F.data == "menu:refresh")
async def cb_refresh_legacy(call: CallbackQuery, t: dict) -> None:
    error: Exception | None = None
    try:
        user = await api.get_user(call.from_user.id)
    except Exception as exc:
        logger.error("get_user failed for removed refresh callback: %s", exc)
        error = exc
        user = None
    if not user:
        await answer_error(call, t, exc=error)
        return
    text = build_profile_text(user, t)
    has_sub = user.get("subscription_status") == "active"
    try:
        await call.message.edit_text(text, reply_markup=profile_keyboard(t, has_subscription=has_sub), parse_mode="HTML")
    except Exception as exc:
        if "message is not modified" not in str(exc):
            raise
    await call.answer(t["toast_refresh_removed"])


@router.callback_query(F.data == "menu:back")
async def cb_back(call: CallbackQuery, state: FSMContext, t: dict) -> None:
    # Cancels any in-flight FSM flow — "menu:back" also doubles as the cancel
    # target for free-text entry flows (topup amount, device-addon decrease).
    await state.clear()
    user = await get_user_or_error(call, t)
    if not user:
        return
    text = build_profile_text(user, t)
    has_sub = user.get("subscription_status") == "active"
    await call.message.edit_text(text, reply_markup=profile_keyboard(t, has_subscription=has_sub), parse_mode="HTML")
    await call.answer()


async def show_plan_catalog(
    call: CallbackQuery, state: FSMContext, t: dict, lang: str,
    mode: str, page: int = 0, *, reset: bool = True, user: dict | None = None,
) -> None:
    data = await state.get_data()
    if reset or data.get("plan_catalog_mode") != mode:
        await state.clear()
    back_callback = {
        "change": "menu:connection",
        "gift": "menu:back",
    }.get(mode, "menu:back")
    if user is None:
        user = await get_user_or_error(call, t)
        if not user:
            return
    if not await maintenance_guard(call, t, lang, back_callback):
        return
    await state.update_data(plan_back_callback=back_callback, plan_catalog_mode=mode)
    try:
        status = await api.get_system_status()
        if not status.get("remnawave_online"):
            await call.message.edit_text(
                t["technical_works"].format(e_maintenance=e("maintenance")),
                parse_mode="HTML", reply_markup=back_keyboard(t, back_callback),
            )
            await call.answer()
            return
        plans = await load_plans(state, lang, call.from_user.id)
    except Exception as exc:
        logger.error("Plan catalog failed: %s", exc)
        await call.message.edit_text(
            error_text(t, exc=exc), parse_mode="HTML", reply_markup=back_keyboard(t, back_callback),
        )
        await call.answer()
        return
    if mode == "gift":
        plans = [plan for plan in plans if is_giftable_plan(plan)]
    if not plans:
        await call.message.edit_text(
            t["no_gift_plans" if mode == "gift" else "no_plans"],
            parse_mode="HTML",
            reply_markup=back_keyboard(t, back_callback),
        )
        await call.answer()
        return

    if mode == "change":
        header_key = "change_plan_header"
    elif mode == "gift":
        header_key = "gift_catalog_header"
    else:
        header_key = "plans_header"
    header = t[header_key].format(
        e_subscribe=e("subscribe"),
        e_gift=e("promo"),
    )
    notice = frozen_notice(user, t) if mode == "subscribe" else ""
    pages = plan_catalog_pages(plans, t, header, notice)
    page = min(page, len(pages) - 1)
    try:
        await call.message.edit_text(
            rich_message=plan_catalog_rich_message(
                pages[page], t, header, notice, page=page, page_count=len(pages),
            ),
            reply_markup=plans_keyboard(
                pages[page], t, back_callback=back_callback,
                page=page, page_count=len(pages), catalog_mode=mode,
            ),
            parse_mode=None,
        )
    except TelegramBadRequest as exc:
        if "message is not modified" not in exc.message:
            raise
    await call.answer()


async def _show_renewal(
    call: CallbackQuery, state: FSMContext, t: dict, lang: str, user: dict,
) -> None:
    """Open renewal of the active plan before the full catalog."""
    back_callback = "menu:back"
    await state.clear()
    if not await maintenance_guard(call, t, lang, back_callback):
        return
    try:
        status = await api.get_system_status()
        if not status.get("remnawave_online"):
            await call.message.edit_text(
                t["technical_works"].format(e_maintenance=e("maintenance")),
                parse_mode="HTML",
                reply_markup=back_keyboard(t, back_callback),
            )
            await call.answer()
            return
        plans = await load_plans(state, lang, call.from_user.id)
    except Exception as exc:
        logger.error("Renewal catalog failed: %s", exc)
        await call.message.edit_text(
            error_text(t, exc=exc),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, back_callback),
        )
        await call.answer()
        return

    plan = next(
        (item for item in plans if item.get("name") == user.get("current_plan_name")),
        None,
    )
    if not plan:
        await show_plan_catalog(call, state, t, lang, "subscribe", user=user)
        return

    await state.update_data(
        plan=plan,
        plan_back_callback=back_callback,
        plan_language=lang,
        plan_telegram_id=call.from_user.id,
        renewal_flow=True,
    )
    periods = plan.get("periods") or []
    if len(periods) > 1:
        await call.message.edit_text(
            t["renewal_period_header"].format(
                e_subscribe=e("subscribe"),
                plan_name=html.escape(plan_display_name(plan)),
                description=_plan_description_block(plan, t),
            ),
            reply_markup=periods_keyboard(plan["id"], periods, t, back_callback=back_callback),
            parse_mode="HTML",
        )
        await call.answer()
        return

    await _show_payment_options(call, state, t, lang, plan, periods[0] if periods else None, user)
    await call.answer()


@router.callback_query(F.data == "menu:subscribe")
async def cb_subscribe(call: CallbackQuery, state: FSMContext, t: dict, lang: str) -> None:
    user = await get_user_or_error(call, t)
    if not user:
        return
    if user.get("subscription_status") == "active" and user.get("current_plan_name"):
        await _show_renewal(call, state, t, lang, user)
        return
    await show_plan_catalog(call, state, t, lang, "subscribe", user=user)


@router.callback_query(F.data == "menu:change_plan")
async def cb_change_plan(call: CallbackQuery, state: FSMContext, t: dict, lang: str) -> None:
    await show_plan_catalog(call, state, t, lang, "change")


@router.callback_query(F.data.startswith("catalog:"))
async def cb_catalog_page(call: CallbackQuery, state: FSMContext, t: dict, lang: str) -> None:
    parts = call.data.split(":")
    if (
        len(parts) != 3 or parts[1] not in {"subscribe", "change", "gift"}
        or not parts[2].isascii() or not parts[2].isdigit() or len(parts[2]) > 8
    ):
        await answer_error(call, t)
        return
    await show_plan_catalog(call, state, t, lang, parts[1], int(parts[2]), reset=False)


@router.callback_query(F.data.startswith("plan:"))
async def cb_plan_selected(call: CallbackQuery, state: FSMContext, t: dict, lang: str) -> None:
    user = await get_user_or_error(call, t)
    if not user:
        return
    state_data = await state.get_data()
    if not await maintenance_guard(
        call, t, lang, state_data.get("plan_back_callback", "menu:back")
    ):
        return
    plan_id = int(call.data.split(":")[1])
    try:
        plans = await load_plans(state, lang, call.from_user.id)
    except Exception as exc:
        logger.error("get_plans failed: %s", exc)
        await call.message.edit_text(
            error_text(t, exc=exc), parse_mode="HTML", reply_markup=back_keyboard(t),
        )
        await call.answer()
        return
    plan = next((p for p in plans if p["id"] == plan_id), None)
    if not plan:
        await answer_error(call, t)
        return

    plan_back_callback = state_data.get("plan_back_callback", "menu:back")
    renewal_flow = bool(state_data.get("renewal_flow"))
    await state.clear()
    # Cached immediately (not just once a period is picked) so cb_period_selected
    # and every downstream payment handler can read it back instead of each
    # re-fetching the full catalog — see utils.helpers.get_cached_plan().
    await state.update_data(
        plan=plan,
        plan_back_callback=plan_back_callback,
        plan_language=lang,
        plan_telegram_id=call.from_user.id,
        renewal_flow=renewal_flow,
    )
    periods = plan.get("periods") or []

    # Only worth a separate screen when there's an actual choice — a single
    # (or missing, e.g. non-periodic plan) period skips straight to payment
    # options using the plan's legacy price/duration_days.
    if len(periods) > 1:
        await call.message.edit_text(
            t["renewal_period_header" if renewal_flow else "period_select_header"].format(
                e_subscribe=e("subscribe"),
                plan_name=html.escape(plan_display_name(plan)),
                description=_plan_description_block(plan, t),
            ),
            reply_markup=periods_keyboard(plan_id, periods, t, back_callback=plan_back_callback),
            parse_mode="HTML",
        )
        await call.answer()
        return

    await _show_payment_options(call, state, t, lang, plan, periods[0] if periods else None, user)
    await call.answer()


@router.callback_query(F.data.startswith("period:"))
async def cb_period_selected(call: CallbackQuery, state: FSMContext, t: dict, lang: str) -> None:
    user = await get_user_or_error(call, t)
    if not user:
        return
    state_data = await state.get_data()
    if not await maintenance_guard(
        call, t, lang, state_data.get("plan_back_callback", "menu:back")
    ):
        return
    _, plan_id, period_id = call.data.split(":")
    try:
        plan = await get_cached_plan(state, int(plan_id))
    except Exception as exc:
        logger.error("get_plans for selected period failed: %s", exc)
        await call.message.edit_text(
            error_text(t, exc=exc), parse_mode="HTML", reply_markup=back_keyboard(t),
        )
        await call.answer()
        return
    if not plan:
        await answer_error(call, t)
        return
    period = next((p for p in plan.get("periods", []) if str(p["id"]) == period_id), None)
    if not period:
        await answer_error(call, t)
        return

    await _show_payment_options(call, state, t, lang, plan, period, user)
    await call.answer()


# error_code values quote_subscription can return, mapped onto existing
# device-addon locale keys (same reasons purchase_device_addon/quote_device_addon
# use — an active sticky addon can't renew/carry over onto the target plan).
_QUOTE_ERROR_KEYS = {
    "device_addon_unavailable": "device_addon_unavailable",
    "device_limit_max_exceeded": "device_addon_limit_reached",
    "gift_period_required": "gift_unavailable",
    "gift_plan_missing": "gift_unavailable",
    "gift_plan_not_public": "gift_unavailable",
}


def _format_quote_breakdown(quote: dict, t: dict) -> str:
    """Itemized "plan + addon renewal + switch surcharge" block appended to
    the payment header — only shown when the total is more than the bare
    plan price, so a renewal/switch with an active device addon doesn't
    surprise the user with an unexplained higher charge."""
    addon_renewal = float(quote.get("auto_renew_addon_price") or 0)
    switch_surcharge = float(quote.get("switch_addon_surcharge") or 0)
    converted_days = int(quote.get("converted_days") or 0)
    if addon_renewal <= 0 and switch_surcharge <= 0 and converted_days <= 0:
        return ""
    lines = [t["quote_line_plan"].format(price=f"{float(quote['plan_price']):.2f}")]
    if addon_renewal > 0:
        lines.append(t["quote_line_addon_renewal"].format(price=f"{addon_renewal:.2f}"))
    if switch_surcharge > 0:
        lines.append(t["quote_line_addon_switch"].format(price=f"{switch_surcharge:.2f}"))
    if converted_days > 0:
        lines.append(t["quote_line_converted_days"].format(days=converted_days))
    return "\n\n" + t["quote_breakdown_intro"] + "\n" + "\n".join(f"• {line}" for line in lines)


async def _show_payment_options(
    call: CallbackQuery, state: FSMContext, t: dict, lang: str, plan: dict, period: dict | None,
    user: dict, *, gift: bool = False,
) -> None:
    """Stashes the chosen period (if any) in FSM state — read back by every
    provider handler downstream (Stars/Heleket/Platega/balance) instead of
    threading it through every callback_data string — then shows either the
    single balance-pay button (enough funds) or a flat payment-method list.
    The exact amount is always POST /payments/subscription/quote's `total`,
    never the bare plan/period price — a renewal or plan switch can add a
    sticky-addon surcharge on top that only the quote knows about. Gift mode
    reuses the screen with a gift marker and gift-only payment callbacks."""
    plan_id = int(plan["id"])
    period_id = period["id"] if period else None
    if gift and period_id is None:
        await call.message.edit_text(
            t["gift_unavailable"].format(e_error=e("error")),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, "menu:gift"),
        )
        return
    state_data = await state.get_data()
    plan_back_callback = state_data.get("plan_back_callback", "menu:back")
    payment_back_callback = (
        f"gift:plan:{plan_id}" if gift
        else f"plan:{plan_id}" if len(plan.get("periods") or []) > 1
        else plan_back_callback
    )
    try:
        if gift:
            quote = await api.quote_subscription(
                call.from_user.id, plan_id, period_id,
                is_gift=True, device_addon_quantity=0,
            )
        else:
            quote = await api.quote_subscription(call.from_user.id, plan_id, period_id)
    except Exception as exc:
        logger.error("quote_subscription failed: %s", exc)
        text = (gift_quote_error_text(exc, t) if gift else None) or error_text(t, exc=exc)
        await call.message.edit_text(
            text,
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        return

    error_code = quote.get("error_code")
    if error_code:
        message_key = _QUOTE_ERROR_KEYS.get(error_code, "error_generic")
        await call.message.edit_text(
            t[message_key].format(e_warn=e("error"), e_error=e("error")),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        return
    if gift and quote.get("mode") != "gift":
        await call.message.edit_text(
            t["gift_unavailable"].format(e_error=e("error")),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        return

    await state.update_data(
        period_id=period_id,
        plan=plan,
        payment_back_callback=payment_back_callback,
        gift_flow=gift,
    )
    price = float(quote["total"])
    await state.update_data(quote_total=price)
    breakdown = _format_quote_breakdown(quote, t)

    balance = float(user.get("balance", 0))

    if balance >= price:
        text = t["payment_balance_header"].format(
            e_topup=e("topup"), plan_name=html.escape(plan_display_name(plan)), price=f"{price:.2f}",
            balance=f"{balance:.2f}", breakdown=breakdown,
            description=_plan_description_block(plan, t),
        )
        if gift:
            text = t["gift_marker"].format(e_gift=e("promo")) + "\n\n" + text
        kb = payment_balance_keyboard(
            plan_id,
            f"{price:.2f}",
            t,
            back_callback=payment_back_callback,
            gift=gift,
        )
    else:
        text = t["payment_method_header"].format(
            e_topup=e("topup"), plan_name=html.escape(plan_display_name(plan)), price=f"{price:.2f}", breakdown=breakdown,
            description=_plan_description_block(plan, t),
        )
        if gift:
            text = t["gift_marker"].format(e_gift=e("promo")) + "\n\n" + text
        try:
            methods = await api.get_payment_methods()
        except Exception as exc:
            logger.error("get_payment_methods for subscription failed: %s", exc)
            await call.message.edit_text(
                error_text(t, exc=exc),
                parse_mode="HTML",
                reply_markup=back_keyboard(t, payment_back_callback),
            )
            return
        kb = payment_methods_keyboard(
            plan_id,
            pm.flat_methods(methods, lang),
            t,
            back_callback=payment_back_callback,
            gift=gift,
        )
    await call.message.edit_text(text, reply_markup=kb, parse_mode="HTML")


def _devices_text(overview: dict, t: dict) -> str:
    try:
        device_limit = int(overview.get("device_limit") or 0)
    except (TypeError, ValueError):
        device_limit = 0
    try:
        addon_count = int(overview.get("device_addon_count") or 0)
    except (TypeError, ValueError):
        addon_count = 0
    devices = [device for device in (overview.get("devices") or []) if isinstance(device, dict)]

    lines = [
        t["devices_header"].format(e_connection=e("connection")),
        "",
        t["devices_limit_line"].format(limit=device_limit),
        t["devices_connected_line"].format(connected=len(devices)),
    ]
    max_limit = overview.get("device_limit_max")
    if max_limit is not None:
        lines.append(t["devices_max_line"].format(max_limit=max_limit))
    if addon_count > 0:
        lines.append(t["devices_addon_line"].format(count=addon_count))

    pending_target = overview.get("device_addon_pending_count")
    if pending_target is not None:
        lines.extend(["", t["devices_pending_decrease"].format(target=pending_target)])

    lines.extend(["", t["devices_list_heading"]])
    if devices:
        for device in devices:
            alias = str(device.get("alias") or "").strip()
            model = str(device.get("model") or "").strip()
            name = alias or model or t["device_default_name"]
            item = t["device_item"].format(
                name=html.escape(name),
                connected_at=html.escape(format_datetime(device.get("connected_at"))),
            )
            if alias and model:
                item += "\n  " + t["device_model"].format(model=html.escape(model))
            updated_at = device.get("updated_at")
            if updated_at:
                item += "\n  " + t["device_last_activity"].format(
                    updated_at=html.escape(format_datetime(updated_at)),
                )
            lines.append(item)
    else:
        lines.append(t["devices_empty"])
    return "\n".join(lines)


@router.callback_query(F.data == "devices:overview")
async def cb_devices_overview(call: CallbackQuery, state: FSMContext, t: dict) -> None:
    await state.clear()
    await call.answer()
    overview = await load_device_overview(call, t)
    if not overview:
        return
    await call.message.edit_text(
        _devices_text(overview, t),
        parse_mode="HTML",
        reply_markup=devices_overview_keyboard(t),
    )


# v1.0.0 shipped a separate buy/confirm/decrease flow for device add-ons; the
# +/- stepper on the devices screen replaced it. Buttons from those older
# messages are still live in users' chats, so they land on the current screen
# instead of doing nothing.
_LEGACY_DEVICE_ADDON_CALLBACKS = {
    "devices:addon:buy",
    "devices:addon:confirm",
    "devices:addon:decrease",
}


@router.callback_query(F.data.in_(_LEGACY_DEVICE_ADDON_CALLBACKS))
async def cb_devices_addon_legacy(call: CallbackQuery, state: FSMContext, t: dict) -> None:
    await cb_devices_overview(call, state, t)


async def _render_connection_screen(call: CallbackQuery, t: dict, user: dict) -> None:
    """Show the plan screen, replacing a QR photo with a new message because
    Telegram cannot turn a media message back into text."""
    url = user.get("subscription_url")
    if is_subscription_frozen(user):
        text = frozen_notice(user, t)
        keyboard = back_keyboard(t)
    elif not url or user.get("subscription_status") != "active":
        text = t["no_connection"].format(e_no=e("status_inactive"))
        keyboard = back_keyboard(t)
    else:
        text = t["connection_info"].format(
            e_connection=e("connection"),
            url=html.escape(str(url)),
            traffic_block=subscription_traffic_block(user, t),
        )
        keyboard = subscription_keyboard(t)
    hold_notice = gift_hold_notice(user, t)
    if hold_notice:
        text += "\n\n" + hold_notice
    if getattr(call.message, "photo", None):
        try:
            await call.message.delete()
        except TelegramBadRequest as exc:
            logger.info("QR message could not be deleted: %s", exc.message)
            try:
                await call.message.edit_reply_markup(reply_markup=None)
            except TelegramBadRequest:
                pass
        await call.message.answer(text, parse_mode="HTML", reply_markup=keyboard)
    else:
        await call.message.edit_text(text, parse_mode="HTML", reply_markup=keyboard)


@router.callback_query(F.data == "menu:connection")
async def cb_connection(call: CallbackQuery, state: FSMContext, t: dict) -> None:
    # "My plan" is also the cancel target for the device-addon quote/decrease
    # flows launched from here — clear any in-flight FSM state, same reason
    # cb_back does (menu.py's cb_back docstring has the full story).
    await state.clear()
    user = await get_user_or_error(call, t)
    if not user:
        return
    await _render_connection_screen(call, t, user)
    await call.answer()


@router.callback_query(F.data == "menu:connection:qr")
async def cb_connection_qr(call: CallbackQuery, state: FSMContext, t: dict) -> None:
    """Replace the plan screen with the unchanged backend QR; its back button
    re-renders the plan screen from current backend state."""
    await state.clear()
    user = await get_user_or_error(call, t)
    if not user:
        return
    url = user.get("subscription_url")
    if is_subscription_frozen(user) or not url or user.get("subscription_status") != "active":
        await _render_connection_screen(call, t, user)
        await call.answer()
        return
    try:
        image = await api.get_branding_qr(url)
    except Exception as exc:
        logger.warning("Branded subscription QR unavailable: %s", exc)
        await answer_error(call, t, exc=exc)
        return
    try:
        await call.message.edit_media(
            media=InputMediaPhoto(
                media=BufferedInputFile(image, filename="subscription-qr.png"),
                caption=t["connection_qr_caption"],
                parse_mode="HTML",
            ),
            reply_markup=back_keyboard(t, "menu:connection"),
        )
    except Exception as exc:
        logger.warning("Branded subscription QR display failed: %s", exc)
        await answer_error(call, t, exc=exc)
        return
    await call.answer()
