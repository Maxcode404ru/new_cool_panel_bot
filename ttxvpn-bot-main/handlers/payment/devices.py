"""Device add-on stepper: quote, purchase and scheduled decrease."""

import logging
from decimal import ROUND_CEILING

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery

from handlers.menu import load_device_overview
from keyboards.inline import back_keyboard, device_adjust_keyboard, topup_methods_keyboard
from services import api, payment_methods as pm
from services.api import ApiDeviceAddonError, ApiInsufficientBalanceError
from utils.emoji import e
from utils.helpers import error_text, get_user_or_error, maintenance_guard

logger = logging.getLogger(__name__)
router = Router()


# ─── Device add-on ─────────────────────────────────────────────────────────

_DEVICE_ADDON_ERROR_KEYS = {
    "no_active_subscription": "device_addon_no_subscription",
    "device_addon_unavailable": "device_addon_unavailable",
    "device_limit_max_exceeded": "device_addon_limit_reached",
    "plan_unavailable": "device_addon_unavailable",
}


_MAX_DEVICE_ADDON_QUANTITY = 20


def _device_adjust_int(data: dict, key: str, default: int = 0) -> int:
    try:
        return int(data.get(key, default))
    except (TypeError, ValueError):
        return default


def _device_adjust_text(
    data: dict,
    t: dict,
    quote_price: str | float | None = None,
    quote_error: str | None = None,
) -> str:
    current_limit = _device_adjust_int(data, "device_limit")
    current_addon = _device_adjust_int(data, "device_addon_count")
    target_addon = _device_adjust_int(data, "device_target_addon", current_addon)
    base_limit = max(current_limit - current_addon, 0)
    target_limit = base_limit + target_addon

    lines = [
        t["device_adjust_header"].format(e_connection=e("connection")),
        "",
        t["device_adjust_current_limit"].format(limit=current_limit),
        t["device_adjust_new_limit"].format(limit=target_limit),
        t["device_adjust_current_addon"].format(count=current_addon),
    ]
    if target_addon != current_addon:
        lines.append(t["device_adjust_new_addon"].format(count=target_addon))

    max_limit = data.get("device_limit_max")
    if max_limit is not None:
        lines.append(t["devices_max_line"].format(max_limit=max_limit))

    pending_target = data.get("device_addon_pending_count")
    if pending_target is not None:
        lines.extend(["", t["devices_pending_decrease"].format(target=pending_target)])

    delta = target_addon - current_addon
    if delta > 0:
        if quote_error:
            lines.extend(["", quote_error])
        elif quote_price is not None:
            lines.extend(["", t["device_adjust_price"].format(price=f"{float(quote_price):.2f}")])
    elif delta < 0:
        lines.extend(["", t["device_adjust_decrease_notice"]])

    return "\n".join(lines)


async def _render_device_adjust(call: CallbackQuery, state: FSMContext, t: dict) -> None:
    data = await state.get_data()
    current_addon = _device_adjust_int(data, "device_addon_count")
    target_addon = _device_adjust_int(data, "device_target_addon", current_addon)
    delta = target_addon - current_addon
    quote_price: str | float | None = None
    quote_error: str | None = None

    if delta > 0:
        try:
            result = await api.quote_device_addon(call.from_user.id, quantity=delta)
            error_code = result.get("error_code")
            if error_code:
                message_key = _DEVICE_ADDON_ERROR_KEYS.get(error_code, "device_adjust_quote_error")
                quote_error = t[message_key]
            else:
                quote_price = result.get("price")
                if quote_price is None:
                    quote_error = t["device_adjust_quote_error"]
        except Exception as exc:
            logger.error("quote_device_addon adjustment failed: %s", exc)
            quote_error = (
                error_text(t, exc=exc)
                if api.is_backend_unavailable(exc)
                or isinstance(exc, api.ApiRateLimitError)
                or (isinstance(exc, api.ApiHttpError) and exc.detail == "maintenance_active")
                else t["device_adjust_quote_error"]
            )

    await state.update_data(device_quote_price=quote_price, device_quote_error=quote_error)
    can_confirm = delta < 0 or (delta > 0 and quote_price is not None and quote_error is None)
    try:
        await call.message.edit_text(
            _device_adjust_text(data, t, quote_price=quote_price, quote_error=quote_error),
            parse_mode="HTML",
            reply_markup=device_adjust_keyboard(t, can_confirm=can_confirm),
        )
    except Exception as exc:
        if "message is not modified" not in str(exc):
            raise


@router.callback_query(F.data == "devices:adjust")
async def cb_device_adjust_start(call: CallbackQuery, state: FSMContext, t: dict) -> None:
    await state.clear()
    if not await get_user_or_error(call, t):
        return
    await call.answer()
    overview = await load_device_overview(call, t)
    if not overview:
        return

    current_addon = _device_adjust_int(overview, "device_addon_count")
    await state.update_data(
        device_limit=_device_adjust_int(overview, "device_limit"),
        device_limit_max=overview.get("device_limit_max"),
        device_addon_count=current_addon,
        device_addon_pending_count=overview.get("device_addon_pending_count"),
        device_target_addon=current_addon,
    )
    await _render_device_adjust(call, state, t)


@router.callback_query(F.data == "devices:adjust:up")
@router.callback_query(F.data == "devices:adjust:down")
async def cb_device_adjust_step(call: CallbackQuery, state: FSMContext, t: dict, lang: str) -> None:
    data = await state.get_data()
    if "device_target_addon" not in data:
        await call.answer(t["device_adjust_expired"], show_alert=True)
        return

    current_addon = _device_adjust_int(data, "device_addon_count")
    target_addon = _device_adjust_int(data, "device_target_addon", current_addon)
    current_limit = _device_adjust_int(data, "device_limit")
    base_limit = max(current_limit - current_addon, 0)
    max_limit = data.get("device_limit_max")
    if max_limit is None:
        max_addon = current_addon + _MAX_DEVICE_ADDON_QUANTITY
    else:
        try:
            max_addon = min(
                current_addon + _MAX_DEVICE_ADDON_QUANTITY,
                max(current_addon, int(max_limit) - base_limit),
            )
        except (TypeError, ValueError):
            max_addon = current_addon

    if call.data.endswith(":up"):
        next_target = min(target_addon + 1, max_addon)
    else:
        next_target = max(target_addon - 1, 0)
    if next_target == target_addon:
        await call.answer(t["device_adjust_limit_reached"], show_alert=True)
        return

    if next_target > current_addon and not await maintenance_guard(
        call, t, lang, "devices:overview"
    ):
        return
    await state.update_data(device_target_addon=next_target)
    await call.answer()
    await _render_device_adjust(call, state, t)


@router.callback_query(F.data == "devices:adjust:confirm")
async def cb_device_adjust_confirm(call: CallbackQuery, state: FSMContext, t: dict, lang: str) -> None:
    if not await get_user_or_error(call, t):
        return
    data = await state.get_data()
    if "device_target_addon" not in data:
        await call.answer(t["device_adjust_expired"], show_alert=True)
        return

    current_addon = _device_adjust_int(data, "device_addon_count")
    target_addon = _device_adjust_int(data, "device_target_addon", current_addon)

    if target_addon == current_addon:
        await state.clear()
        await call.message.edit_text(
            t["device_adjust_no_change"],
            parse_mode="HTML",
            reply_markup=back_keyboard(t, "devices:overview"),
        )
        return

    if not await maintenance_guard(call, t, lang, "devices:overview"):
        return
    await call.answer()

    if target_addon > current_addon:
        quantity = target_addon - current_addon
        try:
            result = await api.purchase_device_addon(call.from_user.id, quantity=quantity)
        except ApiInsufficientBalanceError as exc:
            if exc.required_topup is None:
                await call.message.edit_text(error_text(t), parse_mode="HTML")
                return
            required = int(exc.required_topup.to_integral_value(rounding=ROUND_CEILING))
            await state.clear()
            await state.update_data(prefill_amount=required)
            await call.message.edit_text(
                t["device_addon_insufficient_balance"].format(e_warn=e("error"), amount=required),
                parse_mode="HTML",
                reply_markup=back_keyboard(t, "devices:overview"),
            )
            try:
                methods = await api.get_payment_methods()
            except Exception as exc:
                logger.error("get_payment_methods after device adjustment shortfall failed: %s", exc)
                await call.message.answer(error_text(t, exc=exc), parse_mode="HTML")
                return
            flat = pm.flat_methods(methods, lang)
            if flat:
                await call.message.answer(
                    t["topup_select_method"].format(e_topup=e("topup")),
                    parse_mode="HTML",
                    reply_markup=topup_methods_keyboard(t, flat, "devices:overview"),
                )
            return
        except ApiDeviceAddonError as exc:
            message_key = _DEVICE_ADDON_ERROR_KEYS.get(exc.code, "error_generic")
            await call.message.edit_text(
                t[message_key].format(e_warn=e("error"), e_error=e("error")), parse_mode="HTML",
            )
            return
        except Exception as exc:
            logger.error("device-addon adjustment purchase failed: %s", exc)
            await call.message.edit_text(error_text(t, exc=exc), parse_mode="HTML")
            return

        await state.clear()
        await call.message.edit_text(
            t["device_addon_purchased"].format(
                e_ok=e("success"),
                devices_total=result.get("devices_total", target_addon),
                price=result.get("price", "0.00"),
            ),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, "devices:overview"),
        )
        return

    try:
        result = await api.decrease_device_addon(call.from_user.id, target_addon)
    except ApiDeviceAddonError:
        await call.message.edit_text(
            t["device_addon_decrease_rejected"].format(e_warn=e("error")), parse_mode="HTML",
        )
        return
    except Exception as exc:
        logger.error("device-addon adjustment decrease failed: %s", exc)
        await call.message.edit_text(error_text(t, exc=exc), parse_mode="HTML")
        return

    await state.clear()
    pending_target = result.get("pending_target")
    if pending_target is not None:
        text = t["device_addon_decrease_scheduled"].format(e_ok=e("success"), target=pending_target)
    else:
        text = t["device_addon_decrease_noop"].format(
            e_ok=e("success"), current=result.get("current_count", current_addon),
        )
    await call.message.edit_text(
        text,
        parse_mode="HTML",
        reply_markup=back_keyboard(t, "devices:overview"),
    )
