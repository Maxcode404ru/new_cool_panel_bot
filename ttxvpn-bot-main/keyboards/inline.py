from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from config import settings
from services import api
from utils.emoji import e_icon
from utils.helpers import plan_display_name
from utils.plan_catalog import plan_catalog_price_label


def language_keyboard(t: dict) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🇷🇺 Русский", callback_data="settings:lang:ru")],
        [InlineKeyboardButton(text="🇬🇧 English", callback_data="settings:lang:en")],
        [InlineKeyboardButton(
            text=t["btn_back"],
            callback_data="settings:home",
            icon_custom_emoji_id=e_icon("back"),
        )],
    ])


def terms_keyboard(t: dict, is_new_user: bool = False) -> InlineKeyboardMarkup:
    callback_data = "terms:accept:new" if is_new_user else "terms:accept"
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=t["btn_terms_accept"],
            callback_data=callback_data,
            icon_custom_emoji_id=e_icon("success"),
        )],
    ])


def profile_keyboard(t: dict, has_subscription: bool = False) -> InlineKeyboardMarkup:
    rows = []
    if has_subscription:
        rows.append([InlineKeyboardButton(
            text=t["btn_my_connection"],
            callback_data="menu:connection",
            icon_custom_emoji_id=e_icon("connection"),
        )])
    subscribe_text = t["btn_renew"] if has_subscription else t["btn_subscribe"]
    rows.append([InlineKeyboardButton(
        text=subscribe_text,
        callback_data="menu:subscribe",
        icon_custom_emoji_id=e_icon("subscribe"),
    )])
    second_row = []
    second_row.append(InlineKeyboardButton(
        text=t["btn_topup"],
        callback_data="menu:topup",
        icon_custom_emoji_id=e_icon("topup"),
    ))
    second_row.append(InlineKeyboardButton(
        text=t["btn_promo"],
        callback_data="menu:promo",
        icon_custom_emoji_id=e_icon("promo"),
    ))
    rows.append(second_row)
    return InlineKeyboardMarkup(inline_keyboard=rows)


def settings_keyboard(t: dict) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=t["btn_settings_notifications"],
            callback_data="settings:notifications",
            icon_custom_emoji_id=e_icon("notifications"),
        )],
        [InlineKeyboardButton(
            text=t["btn_settings_language"],
            callback_data="settings:language",
            icon_custom_emoji_id=e_icon("info"),
        )],
        [InlineKeyboardButton(
            text=t["btn_close"],
            callback_data="ui:close",
            icon_custom_emoji_id=e_icon("close"),
        )],
    ])


def notifications_keyboard(t: dict, muted: bool) -> InlineKeyboardMarkup:
    state_text = t["dnd_state_on"] if muted else t["dnd_state_off"]
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=t["btn_dnd"].format(state=state_text),
            callback_data="settings:toggle_dnd",
            icon_custom_emoji_id=e_icon("dnd"),
        )],
        [InlineKeyboardButton(
            text=t["btn_back"],
            callback_data="settings:home",
            icon_custom_emoji_id=e_icon("back"),
        )],
    ])


def close_keyboard(t: dict) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=t["btn_close"],
            callback_data="ui:close",
            icon_custom_emoji_id=e_icon("close"),
        )],
    ])


# Ticket creation/dialogue lives on the website only (see README.md "Поддержка") —
# this keyboard just points there (opened as a Telegram Mini App, in-chat), with a
# direct Telegram fallback (regular url — a chat, not a website) if the site is down.
def support_mini_app_url() -> str:
    """Open the login gate directly so Telegram initData is available before
    the protected /support page can trigger a server-side redirect.

    Keep accepting the old `/support` value from an existing deployment .env;
    operators should not need to recreate the file just to receive the fix.
    """
    raw_url = settings.web_app_url.strip()
    try:
        parsed = urlsplit(raw_url)
    except ValueError:
        return raw_url

    if parsed.path.rstrip("/") != "/support":
        return raw_url

    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query["next"] = "/support"
    return urlunsplit((parsed.scheme, parsed.netloc, "/login", urlencode(query), parsed.fragment))


def support_keyboard(t: dict) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=t["btn_support_site"],
            web_app=WebAppInfo(url=support_mini_app_url()),
            icon_custom_emoji_id=e_icon("info"),
        )],
        [InlineKeyboardButton(
            text=t["btn_support_telegram"],
            url="https://t.me/prodTWENTUR",
            icon_custom_emoji_id=e_icon("info"),
        )],
        [InlineKeyboardButton(text=t["btn_close"], callback_data="ui:close", icon_custom_emoji_id=e_icon("close"))],
    ])


def public_web_origin() -> str:
    backend_origin = api.get_cached_public_origin()
    if backend_origin:
        return backend_origin
    parsed = urlsplit(settings.web_app_url)
    return f"{parsed.scheme}://{parsed.netloc}"


def connection_guide_url() -> str:
    return f"{public_web_origin()}/subscription/connect"


def faq_url() -> str:
    return f"{public_web_origin()}/info?tab=faq"


def information_keyboard(
    t: dict, visibility: dict[str, bool] | None = None
) -> InlineKeyboardMarkup:
    visibility = visibility or {}
    rows = []
    if visibility.get("news", True):
        rows.append([InlineKeyboardButton(
            text=t["btn_info_news"],
            url="https://t.me/TTXVPN",
            icon_custom_emoji_id=e_icon("info"),
        )])
    if visibility.get("faq", True):
        rows.append([InlineKeyboardButton(
            text=t["btn_info_faq"],
            web_app=WebAppInfo(url=faq_url()),
            icon_custom_emoji_id=e_icon("info"),
        )])
    if visibility.get("documents", True):
        rows.append([InlineKeyboardButton(
            text=t["btn_info_documents"],
            callback_data="info:documents",
            icon_custom_emoji_id=e_icon("info"),
        )])
    rows.append([InlineKeyboardButton(
        text=t["btn_close"],
        callback_data="ui:close",
        icon_custom_emoji_id=e_icon("close"),
    )])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def plans_keyboard(
    plans: list, t: dict, back_callback: str = "menu:back", *,
    page: int = 0, page_count: int = 1, catalog_mode: str = "subscribe",
) -> InlineKeyboardMarkup:
    rows = []
    for plan in plans:
        rows.append([InlineKeyboardButton(
            text=f"{plan_display_name(plan)} — {plan_catalog_price_label(plan, t)}",
            callback_data=f"plan:{plan['id']}",
            icon_custom_emoji_id=e_icon("plan"),
        )])
    navigation = []
    if page > 0:
        navigation.append(InlineKeyboardButton(
            text=t["plan_catalog_previous"], callback_data=f"catalog:{catalog_mode}:{page - 1}",
        ))
    if page + 1 < page_count:
        navigation.append(InlineKeyboardButton(
            text=t["plan_catalog_next"], callback_data=f"catalog:{catalog_mode}:{page + 1}",
        ))
    if navigation:
        rows.append(navigation)
    rows.append([InlineKeyboardButton(
        text=t["btn_back"],
        callback_data=back_callback,
        icon_custom_emoji_id=e_icon("back"),
    )])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# Icon per flat-method "kind" (services.payment_methods.flat_methods()).
_METHOD_ICON = {
    "platega": "platega", "heleket": "heleket", "moxin": "topup", "2328pay": "topup",
    "cispay": "topup", "rollypay": "topup", "stars": "stars",
}


def _method_label(m: dict, t: dict, with_min: bool) -> str:
    name = m["name"]
    if not with_min:
        return name
    return t["payment_method_label"].format(name=name, min_amount=f"{m['min_amount_rub']:.2f}")


def _method_callback_pay(m: dict, plan_id: int) -> str:
    if m["kind"] == "platega":
        return f"pay:platega:m:{m['method_id']}:{plan_id}"
    if m["kind"] == "heleket":
        return f"pay:heleket:m:{m['currency']}:{plan_id}"
    if m["kind"] in ("moxin", "2328pay", "cispay", "rollypay"):
        return f"pay:{m['kind']}:m:{m['method_key']}:{plan_id}"
    return f"pay:stars:{plan_id}"


def _method_callback_topup(m: dict) -> str:
    if m["kind"] == "platega":
        return f"topup:method:platega:{m['method_id']}"
    if m["kind"] == "heleket":
        return f"topup:method:heleket:{m['currency']}"
    if m["kind"] in ("moxin", "2328pay", "cispay", "rollypay"):
        return f"topup:method:{m['kind']}:{m['method_key']}"
    return "topup:method:stars"


def payment_methods_keyboard(
    plan_id: int,
    methods: list[dict],
    t: dict,
    back_callback: str | None = None,
) -> InlineKeyboardMarkup:
    """Flat payment-method list for subscription purchase — one row per
    live method (mirrors the cabinet's topup-method-modal.tsx), no more
    provider-first navigation. `methods` is
    services.payment_methods.flat_methods() output; each `name` is the
    operator-configured label for the current interface language."""
    rows = [
        [InlineKeyboardButton(
            text=_method_label(m, t, with_min=False),
            callback_data=_method_callback_pay(m, plan_id),
            icon_custom_emoji_id=e_icon(_METHOD_ICON[m["kind"]]),
        )]
        for m in methods
    ]
    back_cb = back_callback if back_callback is not None else f"plan:{plan_id}"
    rows.append([InlineKeyboardButton(
        text=t["btn_back"],
        callback_data=back_cb,
        icon_custom_emoji_id=e_icon("back"),
    )])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def topup_methods_keyboard(t: dict, methods: list[dict], back_cb: str) -> InlineKeyboardMarkup:
    """Flat payment-method list for balance top-up, each row showing its
    live minimum amount ("SBP — from 10.00 ₽"), matching the cabinet's
    topup-method-modal.tsx exactly. Method names come from the backend."""
    rows = [
        [InlineKeyboardButton(
            text=_method_label(m, t, with_min=True),
            callback_data=_method_callback_topup(m),
            icon_custom_emoji_id=e_icon(_METHOD_ICON[m["kind"]]),
        )]
        for m in methods
    ]
    rows.append([InlineKeyboardButton(
        text=t["btn_back"], callback_data=back_cb, icon_custom_emoji_id=e_icon("back"),
    )])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def periods_keyboard(
    plan_id: int, periods: list, t: dict, back_callback: str = "menu:subscribe"
) -> InlineKeyboardMarkup:
    """Period-selection screen shown when a plan has more than one period."""
    rows = []
    for period in periods:
        rows.append([InlineKeyboardButton(
            text=t["period_button"].format(days=period["duration_days"], price=period["price"]),
            callback_data=f"period:{plan_id}:{period['id']}",
            icon_custom_emoji_id=e_icon("plan"),
        )])
    rows.append([InlineKeyboardButton(
        text=t["btn_back"],
        callback_data=back_callback,
        icon_custom_emoji_id=e_icon("back"),
    )])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def payment_balance_keyboard(
    plan_id: int,
    price,
    t: dict,
    back_callback: str | None = None,
) -> InlineKeyboardMarkup:
    """Shown instead of payment_methods_keyboard when the user's balance
    already covers the price — a single one-click "pay from balance" button."""
    back_cb = back_callback if back_callback is not None else f"plan:{plan_id}"
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=t["btn_pay_balance"].format(amount=price),
            callback_data=f"pay:balance:{plan_id}",
            icon_custom_emoji_id=e_icon("topup"),
        )],
        [InlineKeyboardButton(
            text=t["btn_back"],
            callback_data=back_cb,
            icon_custom_emoji_id=e_icon("back"),
        )],
    ])


def subscription_keyboard(t: dict) -> InlineKeyboardMarkup:
    """The active-subscription menu with QR, device, guide, and plan actions."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=t["btn_show_qr"],
            callback_data="menu:connection:qr",
            icon_custom_emoji_id=e_icon("connection"),
        )],
        [InlineKeyboardButton(
            text=t["btn_devices"],
            callback_data="devices:overview",
            icon_custom_emoji_id=e_icon("connection"),
        )],
        [InlineKeyboardButton(
            text=t["btn_connect_device"],
            web_app=WebAppInfo(url=connection_guide_url()),
            icon_custom_emoji_id=e_icon("connection"),
        )],
        [InlineKeyboardButton(
            text=t["btn_change_plan"],
            callback_data="menu:change_plan",
            icon_custom_emoji_id=e_icon("plan"),
        )],
        [InlineKeyboardButton(
            text=t["btn_back"],
            callback_data="menu:back",
            icon_custom_emoji_id=e_icon("back"),
        )],
    ])


def devices_overview_keyboard(t: dict) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=t["btn_device_adjust"],
            callback_data="devices:adjust",
            icon_custom_emoji_id=e_icon("connection"),
        )],
        [InlineKeyboardButton(
            text=t["btn_back"],
            callback_data="menu:connection",
            icon_custom_emoji_id=e_icon("back"),
        )],
    ])


def device_adjust_keyboard(
    t: dict,
    can_confirm: bool,
) -> InlineKeyboardMarkup:
    rows = [[
        InlineKeyboardButton(text="−", callback_data="devices:adjust:down", icon_custom_emoji_id=e_icon("back")),
        InlineKeyboardButton(text="+", callback_data="devices:adjust:up", icon_custom_emoji_id=e_icon("subscribe")),
    ]]
    if can_confirm:
        rows.append([InlineKeyboardButton(
            text=t["btn_device_adjust_confirm"],
            callback_data="devices:adjust:confirm",
            icon_custom_emoji_id=e_icon("success"),
        )])
    rows.append([InlineKeyboardButton(
        text=t["btn_back"],
        callback_data="devices:overview",
        icon_custom_emoji_id=e_icon("back"),
    )])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def pay_link_keyboard(
    t: dict,
    url: str,
    plan_id: int,
    provider: str | None = None,
    payment_id: int | None = None,
    owner_telegram_id: int | None = None,
    back_callback: str | None = None,
) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(
        text=t["btn_pay_open"],
        url=url,
        icon_custom_emoji_id=e_icon("topup"),
    )]]
    if provider and payment_id is not None and owner_telegram_id is not None:
        rows.append([InlineKeyboardButton(
            text=t["btn_check_payment"],
            callback_data=f"pay:check:{provider}:{payment_id}:{owner_telegram_id}",
            icon_custom_emoji_id=e_icon("refresh"),
        )])
    back_cb = back_callback if back_callback is not None else f"plan:{plan_id}"
    rows.append([InlineKeyboardButton(
        text=t["btn_back"],
        callback_data=back_cb,
        icon_custom_emoji_id=e_icon("back"),
    )])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def payment_after_topup_keyboard(t: dict, has_subscription: bool) -> InlineKeyboardMarkup:
    """Keyboard shown after a successful balance top-up."""
    subscribe_text = t["btn_renew"] if has_subscription else t["btn_subscribe"]
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=t["btn_profile"],
            callback_data="ui:close",
            icon_custom_emoji_id=e_icon("user"),
        )],
        [InlineKeyboardButton(
            text=subscribe_text,
            callback_data="menu:subscribe",
            icon_custom_emoji_id=e_icon("subscribe"),
        )],
    ])


def payment_after_subscription_keyboard(t: dict) -> InlineKeyboardMarkup:
    """Keyboard shown after a successful subscription payment."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=t["btn_profile"],
            callback_data="ui:close",
            icon_custom_emoji_id=e_icon("user"),
        )],
        [InlineKeyboardButton(
            text=t["btn_my_connection"],
            callback_data="menu:connection",
            icon_custom_emoji_id=e_icon("connection"),
        )],
    ])


def promo_retry_keyboard(t: dict) -> InlineKeyboardMarkup:
    """Shown after a failed promo-code attempt (invalid/ineligible) — lets
    the user immediately retry instead of navigating back to the profile."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=t["btn_promo_retry"],
            callback_data="menu:promo",
            icon_custom_emoji_id=e_icon("promo"),
        )]
    ])


def back_keyboard(t: dict, callback: str = "menu:back") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=t["btn_back"],
            callback_data=callback,
            icon_custom_emoji_id=e_icon("back"),
        )]
    ])
