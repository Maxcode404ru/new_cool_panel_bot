import html as _html
import logging
from datetime import datetime, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.config import settings
from app.database import AsyncSessionFactory
from app.services.notification_settings import get_effective_notification_settings
from app.services import telegram_notify

logger = logging.getLogger(__name__)

_NOTIFICATION_KEY = "notification"
_ERROR_KEY = "error"
_PAYMENT_PROVIDER_DISPLAY_NAMES = {"moxin": "Moxin", "2328pay": "2328 Pay", "cispay": "cisPay"}


def payment_provider_display_name(provider: str) -> str:
    return _PAYMENT_PROVIDER_DISPLAY_NAMES.get(provider, provider)


def _now_str() -> str:
    try:
        tz = ZoneInfo(settings.notify_timezone)
    except Exception:
        tz = timezone.utc
    return datetime.now(tz).strftime("%H:%M:%S %d.%m.%Y")


def _fmt_date(dt: datetime | None) -> str:
    if not dt:
        return "—"
    try:
        tz = ZoneInfo(settings.notify_timezone)
    except Exception:
        tz = timezone.utc
    return dt.astimezone(tz).strftime("%d.%m.%Y")


def _user_line(name: str, username: str | None) -> str:
    uname = f"@{username}" if username else "—"
    return f"{_html.escape(name)} | {uname}"


async def _send(
    event_key: str,
    text: str,
    document: tuple[str, bytes] | None = None,
    error_channel: bool = False,
) -> None:
    try:
        async with AsyncSessionFactory() as db:
            notification_settings = await get_effective_notification_settings(db)
    except Exception as exc:
        logger.warning("Unable to load notification settings for %s: %s", event_key, exc)
        return

    if not notification_settings.events.get(event_key, True):
        return
    target = notification_settings.error_chat if error_channel else notification_settings.notification_chat
    key = _ERROR_KEY if error_channel else _NOTIFICATION_KEY
    await telegram_notify.notify(key, target or "", text, document=document)


# ─── 1. Startup ────────────────────────────────────────────────────────────

async def notify_startup(
    version: str | None,
    total_users: int,
    trial_users: int,
    active_users: int,
    banned_users: int,
    total_balance: Decimal,
) -> None:
    text = (
        "🚀 <b>Prisma — запущен</b>\n\n"
        f"📦 Версия: {version or 'неизвестна'}\n"
        f"👥 Пользователей всего: {total_users}\n"
        f"🎁 С триал-подпиской: {trial_users}\n"
        f"✅ С активной подпиской: {active_users}\n"
        f"🚫 Заблокировано: {banned_users}\n"
        f"💰 Общий баланс всех аккаунтов: {total_balance:.2f} ₽\n\n"
        f"🕐 {_now_str()}"
    )
    await _send("startup", text)


# ─── 2. Trial activated ──────────────────────────────────────────────────────

async def notify_trial_activated(
    name: str,
    username: str | None,
    telegram_id: int,
    referrer_telegram_id: int | None,
) -> None:
    referrer = str(referrer_telegram_id) if referrer_telegram_id else "отсутствует"
    text = (
        "🎁 <b>Активация триал-подписки</b>\n\n"
        f"👤 {_user_line(name, username)}\n"
        f"🆔 <code>{telegram_id}</code>\n"
        f"🤝 Реферал: {referrer}\n\n"
        f"🕐 {_now_str()}"
    )
    await _send("trial_activated", text)


# ─── 3. Balance top-up ───────────────────────────────────────────────────────

async def notify_balance_topup(
    name: str,
    username: str | None,
    telegram_id: int,
    is_first: bool,
    provider: str,
    amount: Decimal,
    balance_after: Decimal,
    internal_id: str,
    external_id: str | None,
    confirmation_method: str,
    created_at: datetime | None,
    completed_at: datetime | None,
) -> None:
    topup_type = "Первое" if is_first else "Обычное"
    confirm_text = {
        "webhook": "автоматически через вебхук",
        "manual_check": "вручную (кнопка «Проверить платёж»)",
        "auto_check": "автоматически (фоновая проверка)",
        "timeout": "не подтверждён (истёк срок проверки)",
        "stars": "Telegram Stars",
    }.get(confirmation_method, confirmation_method)

    text = (
        "💳 <b>Пополнение баланса</b>\n\n"
        f"👤 {_user_line(name, username)}\n"
        f"🆔 <code>{telegram_id}</code>\n"
        f"🔄 Тип: {topup_type}\n"
        f"🏦 Платёжная система: {payment_provider_display_name(provider)}\n"
        f"💰 Сумма: +{amount:.2f} ₽ → баланс: {balance_after:.2f} ₽\n\n"
        "⚙️ <b>Технические данные</b>\n"
        f"• ID платежа: <code>{internal_id}</code>\n"
        f"• Внешний ID: <code>{external_id or '—'}</code>\n"
        f"• Подтверждение: {confirm_text}\n"
        f"• Создан: {_fmt_date(created_at)}\n"
        f"• Завершён: {_fmt_date(completed_at)}\n\n"
        f"🕐 {_now_str()}"
    )
    await _send("balance_topup", text)


# ─── 4 / 5. Subscription purchase & renewal ────────────────────────────────

def _device_addon_line(device_addon_price: Decimal | None, device_addon_count: int | None) -> str:
    if not device_addon_count:
        return ""
    if device_addon_price:
        return f"📱 Устройств: {device_addon_count} (+{device_addon_price:.2f} ₽)\n"
    return f"📱 Устройств: {device_addon_count}\n"


async def notify_subscription_purchase(
    name: str,
    username: str | None,
    telegram_id: int,
    plan_name: str,
    duration_days: int,
    expires_at: datetime,
    price: Decimal,
    balance_after: Decimal,
    device_addon_price: Decimal | None = None,
    device_addon_count: int | None = None,
) -> None:
    text = (
        "🛡 <b>Покупка подписки</b>\n\n"
        f"👤 {_user_line(name, username)}\n"
        f"🆔 <code>{telegram_id}</code>\n"
        f"📦 Тариф: {plan_name} — {duration_days} дн. (до {_fmt_date(expires_at)})\n"
        f"{_device_addon_line(device_addon_price, device_addon_count)}"
        f"💵 Стоимость: {price:.2f} ₽ · остаток баланса: {balance_after:.2f} ₽\n\n"
        f"🕐 {_now_str()}"
    )
    await _send("subscription_purchase", text)


async def notify_subscription_renewal(
    name: str,
    username: str | None,
    telegram_id: int,
    was_active: bool,
    plan_name: str,
    duration_days: int,
    expires_at: datetime,
    price: Decimal,
    balance_after: Decimal,
    device_addon_price: Decimal | None = None,
    device_addon_count: int | None = None,
) -> None:
    renewal_type = "с активной подпиской" if was_active else "с истёкшей подпиской"
    text = (
        "🔁 <b>Продление подписки</b>\n\n"
        f"👤 {_user_line(name, username)}\n"
        f"🆔 <code>{telegram_id}</code>\n"
        f"⏳ Тип продления: {renewal_type}\n"
        f"📦 Тариф: {plan_name} — {duration_days} дн. (до {_fmt_date(expires_at)})\n"
        f"{_device_addon_line(device_addon_price, device_addon_count)}"
        f"💵 Стоимость: {price:.2f} ₽ · остаток баланса: {balance_after:.2f} ₽\n\n"
        f"🕐 {_now_str()}"
    )
    await _send("subscription_renewal", text)


async def notify_payment_failed(
    name: str | None,
    username: str | None,
    telegram_id: int | None,
    payment_id: int,
    provider: str,
    amount: Decimal,
    reason: str,
) -> None:
    text = (
        "❌ <b>Платёж не завершён</b>\n\n"
        f"👤 {_user_line(name or 'Пользователь', username)}\n"
        f"🆔 <code>{telegram_id if telegram_id is not None else '—'}</code>\n"
        f"💳 Платёж: <code>{payment_id}</code> · {payment_provider_display_name(provider)}\n"
        f"💰 Сумма: {amount:.2f} ₽\n"
        f"🗒 Причина: {_html.escape(reason)}\n\n"
        f"🕐 {_now_str()}"
    )
    await _send("payment_failed", text)


_PAYMENT_DISPUTE_TITLES = {
    "disputed": "⚠️ <b>Открыт спор по платежу</b>",
    "resolved": "✅ <b>Спор по платежу закрыт в пользу сервиса</b>",
    "chargebacked": "↩️ <b>Платёж возвращён клиенту (chargeback)</b>",
    "refunded": "↩️ <b>Платёж возвращён клиенту (cisPay)</b>",
}


async def notify_payment_dispute(
    stage: str,
    name: str | None,
    username: str | None,
    telegram_id: int | None,
    payment_id: int,
    provider: str,
    amount: Decimal,
    balance_after: Decimal | None = None,
    subscription_frozen: bool = False,
) -> None:
    lines = [
        _PAYMENT_DISPUTE_TITLES[stage],
        "",
        f"👤 {_user_line(name or 'Пользователь', username)}",
        f"🆔 <code>{telegram_id if telegram_id is not None else '—'}</code>",
        f"💳 Платёж: <code>{payment_id}</code> · {payment_provider_display_name(provider)}",
        f"💰 Сумма: {amount:.2f} ₽",
    ]
    if stage in {"chargebacked", "refunded"}:
        lines.append(f"💵 Баланс после списания: {balance_after:.2f} ₽" if balance_after is not None else "💵 Баланс после списания: —")
        lines.append(f"🛡 Подписка заморожена: {'да' if subscription_frozen else 'нет'}")
    lines.extend(["", f"🕐 {_now_str()}"])
    await _send("payment_dispute", "\n".join(lines))


# ─── 6. Device add-on purchase ───────────────────────────────────────────────

async def notify_device_addon_purchase(
    name: str,
    username: str | None,
    telegram_id: int,
    devices_before: int,
    devices_bought: int,
    devices_total: int,
    spent: Decimal,
    balance_after: Decimal,
    addon_expires_at: datetime,
) -> None:
    text = (
        "📱 <b>Докупка устройств</b>\n\n"
        f"👤 {_user_line(name, username)}\n"
        f"🆔 <code>{telegram_id}</code>\n"
        f"🔢 Устройств: {devices_before} → +{devices_bought} → {devices_total}\n"
        f"💵 Потрачено: {spent:.2f} ₽ · остаток баланса: {balance_after:.2f} ₽\n"
        f"📅 Действует до: {_fmt_date(addon_expires_at)}\n\n"
        f"🕐 {_now_str()}"
    )
    await _send("device_addon_purchase", text)


# ─── Plan auto-disabled ──────────────────────────────────────────────────────

async def notify_plan_auto_disabled(plan_name: str, squad_ids: list[str]) -> None:
    squads_line = ", ".join(f"<code>{_html.escape(s)}</code>" for s in squad_ids) or "—"
    text = (
        "⛔️ <b>Тариф автоматически отключён от продажи</b>\n\n"
        f"📦 Тариф: {_html.escape(plan_name)}\n"
        f"🧩 Squad UUID: {squads_line}\n"
        "🗒 Remnawave подтвердил (errorCode A018), что сквад больше не существует на панели.\n\n"
        f"🕐 {_now_str()}"
    )
    await _send("plan_auto_disabled", text)


async def notify_plan_squads_removed(plan_name: str, removed: list[str], kept: list[str]) -> None:
    removed_line = ", ".join(f"<code>{_html.escape(s)}</code>" for s in removed) or "—"
    kept_line = ", ".join(f"<code>{_html.escape(s)}</code>" for s in kept) or "—"
    text = (
        "🧹 <b>Из тарифа удалены отсутствующие сквады</b>\n\n"
        f"📦 Тариф: {_html.escape(plan_name)}\n"
        f"🧩 Удалены: {removed_line}\n"
        f"🧩 Остались: {kept_line}\n"
        "🗒 Сквадов больше нет на панели Remnawave; пользователи тарифа получат оставшиеся сквады.\n\n"
        f"🕐 {_now_str()}"
    )
    await _send("plan_squads_removed", text)


# ─── Subscription abuse ─────────────────────────────────────────────────────

def _abuse_keyboard(alert_id: int) -> dict:
    return {
        "inline_keyboard": [
            [
                {"text": "⛔ Заблокировать", "callback_data": f"abuse:block:{alert_id}"},
                {"text": "⏳ Бан на 7 дней", "callback_data": f"abuse:block7:{alert_id}"},
            ],
            [
                {"text": "⏳ Бан на 30 дней", "callback_data": f"abuse:block30:{alert_id}"},
                {"text": "🔁 Перевыпустить подписку", "callback_data": f"abuse:reissue:{alert_id}"},
            ],
            [{"text": "✅ Игнорировать", "callback_data": f"abuse:dismiss:{alert_id}"}],
        ]
    }


async def notify_subscription_abuse(
    alert_id: int,
    name: str,
    username: str | None,
    telegram_id: int | None,
    plan_name: str | None,
    ip_count: int,
    device_limit: int,
) -> bool:
    text = (
        "🚨 <b>Абьюз подписки: превышен лимит IP</b>\n\n"
        f"👤 {_user_line(name, username)}\n"
        f"🆔 <code>{telegram_id if telegram_id is not None else '—'}</code>\n"
        f"📦 Тариф: {_html.escape(plan_name or '—')}\n"
        f"🌐 Уникальных IP: {ip_count}\n"
        f"📱 Лимит устройств: {device_limit}\n\n"
        "⚙️ <b>Действия</b>\n"
        "• Заблокировать аккаунт полностью или на срок\n"
        "• Перевыпустить ссылку подписки\n"
        "• Игнорировать предупреждение\n\n"
        f"🕐 {_now_str()}"
    )
    try:
        async with AsyncSessionFactory() as db:
            notification_settings = await get_effective_notification_settings(db)
    except Exception as exc:
        logger.warning("Unable to load notification settings for subscription_abuse: %s", exc)
        return False
    if not notification_settings.events.get("subscription_abuse", True):
        return True

    from app.services import telegram_auth

    owner_id = telegram_auth.parse_owner_id(settings.owner_id)
    if owner_id is not None:
        if await telegram_notify.send_to_user(owner_id, text, reply_markup=_abuse_keyboard(alert_id)):
            return True
        logger.warning("Could not send the subscription-abuse alert to OWNER_ID; using the notification chat")

    return await telegram_notify.notify(
        _NOTIFICATION_KEY,
        notification_settings.notification_chat or "",
        text,
    )


# ─── 7. Referral reward ────────────────────────────────────────────────────

async def notify_referral_reward(
    referrer_name: str,
    referrer_username: str | None,
    referrer_telegram_id: int,
    referrer_reward: Decimal,
    referred_name: str,
    referred_username: str | None,
    referred_telegram_id: int,
    topup_amount: Decimal,
    cashback: Decimal,
    referrer_bonus: Decimal,
    referred_bonus: Decimal,
    is_first: bool,
) -> None:
    topup_label = "Первое пополнение" if is_first else "Пополнение"
    referrer_parts = [f"кэшбэк {cashback:.2f} ₽"]
    if referrer_bonus:
        referrer_parts.append(f"бонус {referrer_bonus:.2f} ₽")
    text = (
        "🤝 <b>Реферальное вознаграждение</b>\n\n"
        f"👆 Реферер: {_user_line(referrer_name, referrer_username)}\n"
        f"   🆔 <code>{referrer_telegram_id}</code> · <b>+{referrer_reward:.2f} ₽</b>"
        f" ({', '.join(referrer_parts)})\n\n"
        f"👇 Реферал: {_user_line(referred_name, referred_username)}\n"
        f"   🆔 <code>{referred_telegram_id}</code>"
        + (f" · <b>+{referred_bonus:.2f} ₽</b> (бонус)" if referred_bonus else "") + "\n\n"
        f"💳 {topup_label}: {topup_amount:.2f} ₽\n"
        f"🕐 {_now_str()}"
    )
    await _send("referral_reward", text)


# ─── Critical alerts ────────────────────────────────────────────────────────

async def send_critical_alert(text: str) -> bool:
    try:
        async with AsyncSessionFactory() as db:
            notification_settings = await get_effective_notification_settings(db)
    except Exception as exc:
        logger.warning("Unable to load notification settings for a critical alert: %s", exc)
        return False
    return await telegram_notify.notify(_ERROR_KEY, notification_settings.error_chat or "", text)


# ─── Error reports ──────────────────────────────────────────────────────────

async def notify_error_report(
    category: str,
    type_counts: dict[str, int],
    total: int,
    raw_log_text: str,
    dropped_lines: int = 0,
) -> None:
    types_lines = "\n".join(
        f"• {_html.escape(name)}: {count}" for name, count in type_counts.items()
    ) or "—"
    dropped_line = f"🗑 Потеряно строк: {dropped_lines}\n" if dropped_lines else ""
    text = (
        "🔴 <b>Ошибки</b>\n\n"
        f"🗂 Категория: {category}\n"
        f"🧩 Типы:\n{types_lines}\n"
        f"🔢 Всего: {total}\n"
        f"{dropped_line}\n"
        f"🕐 {_now_str()}"
    )
    filename = f"errors_{category.lower()}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.txt"
    await _send(
        "error_report",
        text,
        document=(filename, raw_log_text.encode("utf-8")),
        error_channel=True,
    )
