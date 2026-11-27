import re

ERROR_CODES: dict[str, tuple[str, str]] = {
    # ─── Access and authentication ───────────────────────────────────────────
    "user_banned": ("E1001", "Пользователь заблокирован"),
    "admin_access_required": ("E1002", "Требуются права администратора"),
    "unknown_provider": ("E1003", "Неизвестный провайдер авторизации"),
    "provider_already_connected": ("E1004", "Провайдер уже привязан к аккаунту"),
    "potential_legacy_identity_support_required": ("E1005", "Нужна ручная проверка старой личности"),
    "link_state_missing_initiator": ("E1006", "В состоянии привязки нет инициатора"),
    "initiator_not_found": ("E1007", "Инициатор привязки не найден"),
    "invalid_or_expired_state": ("E1008", "Состояние входа недействительно или истекло"),
    "legacy_identity_user_missing": ("E1009", "Пользователь старой личности не найден"),
    "cannot_ban_owner": ("E1010", "Владельца нельзя заблокировать"),
    "target_user_not_found": ("E1011", "Целевой пользователь не найден"),
    "user_id_required": ("E1012", "Не указан ID пользователя"),
    "invalid_page": ("E1013", "Некорректный номер страницы"),
    "invalid_page_size": ("E1014", "Некорректный размер страницы"),
    # ─── Turnstile ───────────────────────────────────────────────────────────
    "turnstile_not_configured": ("E1101", "Turnstile не настроен"),
    "turnstile_unavailable": ("E1102", "Turnstile недоступен"),
    "turnstile_verification_failed": ("E1103", "Проверка Turnstile не пройдена"),
    "turnstile_challenge_invalid": ("E1104", "Задание Turnstile недействительно"),
    "turnstile_context_invalid": ("E1105", "Контекст Turnstile недействителен"),
    "turnstile_endpoint_rate_limited": ("E1106", "Слишком много запросов Turnstile"),
    "invalid_turnstile_cooldown_minutes": ("E1107", "Некорректная задержка Turnstile"),
    # ─── Payments and billing ────────────────────────────────────────────────
    "plan_unavailable": ("E2001", "Тариф недоступен для покупки"),
    "no_active_subscription": ("E2002", "Нет активной подписки"),
    "insufficient_balance": ("E2003", "Недостаточно средств"),
    "sufficient_balance": ("E2004", "Баланса уже достаточно"),
    "device_addon_unavailable": ("E2005", "Докупка устройств недоступна"),
    "provider_unavailable": ("E2006", "Платёжный провайдер недоступен"),
    "payment_provider_disabled": ("E2007", "Платёжный провайдер отключён"),
    "provider_exchange_failed": ("E2008", "Ошибка обмена у провайдера"),
    "payment_method_not_found": ("E2009", "Способ оплаты не найден"),
    "duplicate_payment_method": ("E2010", "Такой способ оплаты уже существует"),
    "stale_payment_method_order": ("E2011", "Порядок способов оплаты устарел"),
    "provider_not_supported_for_shortfall_topup": ("E2012", "Провайдер не поддерживает доплату разницы"),
    "rate_only_for_stars": ("E2013", "Курс доступен только для Telegram Stars"),
    "webhook_not_supported_for_stars": ("E2014", "Webhook не поддерживается для Telegram Stars"),
    "unknown_payment_provider": ("E2015", "Неизвестный платёжный провайдер"),
    "invalid_payment_provider_enabled": ("E2016", "Некорректный флаг провайдера"),
    "invalid_payment_description_template": ("E2017", "Некорректный шаблон описания платежа"),
    "invalid_quantity": ("E2018", "Некорректное количество"),
    "invalid_quoted_plan_price": ("E2019", "Некорректная зафиксированная цена тарифа"),
    "moxin_not_configured": ("E2020", "Moxin не настроен"),
    "moxin_configuration_error": ("E2021", "Ошибка конфигурации Moxin"),
    "payment_method_disabled": ("E2022", "Способ оплаты отключён"),
    "payment_provider_error": ("E2023", "Ошибка платёжного провайдера"),
    "payment_amount_below_minimum": ("E2024", "Сумма ниже минимума"),
    "payment_amount_above_maximum": ("E2025", "Сумма выше максимума"),
    "moxin_fields_only": ("E2026", "Moxin принимает только fields"),
    "moxin_uses_shop_id": ("E2027", "Moxin использует shop_id"),
    "invalid_moxin_secret": ("E2028", "Некорректный секрет Moxin"),
    "invalid_payment_provider_secret": ("E2029", "Некорректный секрет провайдера"),
    "invalid_payment_webhook_signature": ("E2030", "Неверная подпись webhook"),
    "invalid_payment_webhook": ("E2031", "Некорректный webhook платежа"),
    "payment_webhook_too_large": ("E2032", "Webhook платежа слишком большой"),
    "invalid_payment_timeout": ("E2033", "Некорректный таймаут платежа"),
    "cispay_not_configured": ("E2034", "cisPay не настроен"),
    "cispay_configuration_error": ("E2035", "Ошибка конфигурации cisPay"),
    "invalid_cispay_api_key": ("E2036", "Некорректный API-ключ cisPay"),
    "payment_method_unavailable": ("E2037", "Способ оплаты больше не поддерживается"),
    # ─── Subscription, devices and Remnawave ────────────────────────────────
    "remnawave_unavailable": ("E3001", "Remnawave недоступен"),
    "subscription_page_not_found": ("E3002", "Страница подписки не найдена"),
    "remnawave_profile_missing": ("E3003", "Профиль Remnawave отсутствует"),
    "device_limit_max_exceeded": ("E3004", "Превышен максимальный лимит устройств"),
    "plan_not_found": ("E3005", "Тариф не найден"),
    "plan_period_not_found": ("E3006", "Период тарифа не найден"),
    "invalid_plan_location_id": ("E3007", "Некорректная локация тарифа"),
    "invalid_plan_location_icon": ("E3008", "Некорректная иконка локации"),
    "plan_location_icon_not_found": ("E3009", "Иконка локации не найдена"),
    "payment_not_found": ("E3010", "Платёж не найден"),
    # ─── Campaigns, content and administration ──────────────────────────────
    "campaign_not_found": ("E4001", "Кампания не найдена"),
    "campaign_label_conflict": ("E4002", "Метка кампании уже занята"),
    "campaign_label_immutable": ("E4003", "Метку кампании нельзя изменить"),
    "campaign_none_bonus_must_be_exclusive": ("E4004", "Бонус NONE должен быть единственным"),
    "duplicate_campaign_bonus_type": ("E4005", "Дублирующийся тип бонуса кампании"),
    "invalid_campaign_bonus_amount": ("E4006", "Некорректная сумма бонуса кампании"),
    "invalid_campaign_cashback_value": ("E4007", "Некорректный процент кэшбэка кампании"),
    "invalid_campaign_cashback_minimum": ("E4008", "Некорректный минимум кэшбэка кампании"),
    "campaign_plan_not_found_or_inactive": ("E4009", "Тариф кампании не найден или отключён"),
    "campaign_period_not_found": ("E4010", "Период кампании не найден"),
    "campaign_privilege_not_found": ("E4011", "Привилегия кампании не найдена"),
    "invalid_range": ("E4012", "Некорректный диапазон"),
    "invalid_time_zone": ("E4013", "Некорректный часовой пояс"),
    "date_bounds_only_allowed_for_custom_range": ("E4014", "Границы дат допустимы только для custom"),
    "start_date_required": ("E4015", "Требуется дата начала"),
    "end_date_required": ("E4016", "Требуется дата окончания"),
    "invalid_start_date": ("E4017", "Некорректная дата начала"),
    "invalid_end_date": ("E4018", "Некорректная дата окончания"),
    "invalid_date_range": ("E4019", "Некорректный диапазон дат"),
    "start_date_before_campaign": ("E4020", "Дата начала раньше кампании"),
    "end_date_after_today": ("E4021", "Дата окончания в будущем"),
    "community_benefit_required": ("E4022", "Требуется бонус сообщества"),
    "community_discount_plan_required": ("E4023", "Требуется тариф со скидкой сообщества"),
    "community_free_plan_not_found_or_inactive": ("E4024", "Бесплатный тариф сообщества не найден"),
    "information_section_disabled": ("E4025", "Раздел информации отключён"),
    "item_not_found": ("E4026", "Элемент не найден"),
    "broadcast_not_found": ("E4027", "Рассылка не найдена"),
    "broadcast_not_editable": ("E4028", "Рассылка недоступна для редактирования"),
    "broadcast_field_locked": ("E4029", "Поле рассылки заблокировано"),
    "broadcast_media_presence_locked": ("E4030", "Наличие медиа в рассылке заблокировано"),
    "broadcast_body_required": ("E4031", "Требуется текст рассылки"),
    "broadcast_body_too_long": ("E4032", "Текст рассылки слишком длинный"),
    "broadcast_target_ref_required": ("E4033", "Требуется ссылка на цель рассылки"),
    "media_asset_not_found": ("E4034", "Медиафайл не найден"),
    "scheduled_at_timezone_required": ("E4035", "Для отложенной рассылки нужен часовой пояс"),
    "scheduled_at_in_past": ("E4036", "Время рассылки уже прошло"),
    "unknown_rate_limit_rule": ("E4037", "Неизвестное правило rate limit"),
    "unknown_notification_event": ("E4038", "Неизвестное событие уведомлений"),
    "unknown_ticket_category": ("E4039", "Неизвестная категория тикета"),
    "balance_adjustment_amount_invalid": ("E4040", "Некорректная сумма корректировки"),
    "balance_adjustment_would_be_negative": ("E4041", "Баланс стал бы отрицательным"),
    "balance_adjustment_amount_out_of_range": ("E4042", "Сумма корректировки вне диапазона"),
    "duplicate_rate_limit_rule": ("E4043", "Дублирующееся правило rate limit"),
    "duplicate_update_service": ("E4044", "Дублирующийся сервис обновлений"),
    "ends_at_timezone_required": ("E4045", "Требуется часовой пояс окончания"),
    "invalid_chat_target": ("E4046", "Некорректный чат Telegram"),
    "invalid_timezone": ("E4047", "Некорректный часовой пояс"),
    "invalid_remnawave_url": ("E4048", "Некорректный URL Remnawave"),
    "invalid_s3_url": ("E4049", "Некорректный URL S3"),
    "invalid_brand_name": ("E4050", "Некорректное название бренда"),
    "invalid_logo_url": ("E4051", "Некорректный URL логотипа"),
    "unsupported_logo_image": ("E4052", "Неподдерживаемое изображение логотипа"),
    "logo_file_too_large": ("E4053", "Файл логотипа слишком большой"),
    "logo_source_unavailable": ("E4054", "Источник логотипа недоступен"),
    "brand_logo_not_found": ("E4055", "Логотип бренда не найден"),
    "session_not_found": ("E4056", "Сессия миграции не найдена"),
    "session_not_running": ("E4057", "Сессия миграции не выполняется"),
    "session_not_stopped": ("E4058", "Сессия миграции не остановлена"),
    "session_not_ready": ("E4059", "Сессия миграции не готова"),
    "session_not_finished": ("E4060", "Сессия миграции не завершена"),
    "another_session_already_active": ("E4061", "Уже есть активная сессия миграции"),
    "nothing_to_resume": ("E4062", "Нечего возобновлять"),
    "config_immutable_once_running": ("E4063", "Конфигурация неизменяема после запуска"),
    "conflict_code_mismatch": ("E4064", "Код конфликта не совпадает"),
    "file_too_large": ("E4065", "Файл слишком большой"),
    "invalid_provider_category": ("E4066", "Некорректная категория провайдера"),
    "invalid_user_scope": ("E4067", "Некорректная область пользователей"),
    "item_not_conflict": ("E4068", "Элемент не является конфликтом"),
    "item_not_failed": ("E4069", "Элемент не находится в ошибке"),
    "session_not_in_a_repairable_state": ("E4070", "Сессия не подлежит восстановлению"),
    "unsupported_conflict_action": ("E4071", "Неподдерживаемое действие конфликта"),
    "user_id_not_a_candidate": ("E4072", "Пользователь не является кандидатом"),
    # ─── System and infrastructure ──────────────────────────────────────────
    "unsupported_update_service": ("E5001", "Неподдерживаемый сервис обновлений"),
    "unsupported_service_version_report": ("E5002", "Неподдерживаемый отчёт о версии"),
    "error_report_too_large": ("E5003", "Отчёт об ошибках слишком большой"),
    "service_busy": ("E5004", "Сервис перегружен"),
    "maintenance_active": ("E5005", "Идут технические работы"),
    "rate_limit_exceeded": ("E5006", "Превышен лимит запросов"),
    "qr_data_required": ("E5007", "Не переданы данные для QR-кода"),
    "error_report_empty": ("E5008", "Отчёт об ошибках не содержит строк"),
    # ─── Subscription abuse ─────────────────────────────────────────────────
    "abuse_alert_not_found": ("E6001", "Оповещение об абьюзе не найдено"),
    "abuse_alert_not_open": ("E6002", "Оповещение об абьюзе уже закрыто"),
    "invalid_abuse_status": ("E6003", "Некорректный статус абьюза"),
    "invalid_ban_duration": ("E6004", "Некорректный срок блокировки"),
    "unsupported_abuse_action": ("E6005", "Неподдерживаемое действие с абьюзом"),
}

STATUS_ERROR_NUMBERS = {
    400: "E9000",
    401: "E9001",
    402: "E9002",
    403: "E9003",
    404: "E9004",
    409: "E9005",
    413: "E9006",
    422: "E9007",
    429: "E9008",
    500: "E9009",
    502: "E9010",
    503: "E9011",
    504: "E9012",
}

_CODE_RE = re.compile(
    r"\b(" + "|".join(sorted(map(re.escape, ERROR_CODES), key=len, reverse=True)) + r")\b"
)


def number_for(code: str | None) -> str | None:
    if not code:
        return None
    entry = ERROR_CODES.get(code)
    return entry[0] if entry else None


def description_for(number: str) -> str | None:
    for code_number, description in ERROR_CODES.values():
        if code_number == number:
            return description
    return None


def code_from_detail(detail: object) -> str | None:
    if isinstance(detail, str):
        return detail if detail in ERROR_CODES else None
    if isinstance(detail, dict):
        code = detail.get("code")
        return code if isinstance(code, str) and code in ERROR_CODES else None
    return None


def number_from_detail(detail: object) -> str | None:
    return number_for(code_from_detail(detail))


def number_from_text(text: str) -> str | None:
    match = _CODE_RE.search(text or "")
    return number_for(match.group(1)) if match else None


def number_for_status(status_code: int) -> str:
    return STATUS_ERROR_NUMBERS.get(status_code, "E9000" if status_code >= 500 else "E9000")
