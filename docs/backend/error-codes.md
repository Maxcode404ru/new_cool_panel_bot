# Номера ошибок

Единый справочник стабильных номеров ошибок backend. Номер помогает быстро
найти причину в этом документе, в логах и в жалобе пользователя, не раскрывая
внутренние детали, SQL или ответы провайдеров.

## Оглавление

- [Как устроены номера](#как-устроены-номера)
- [Где номер виден](#где-номер-виден)
- [Категории](#категории)
- [Справочник](#справочник)
- [Добавление нового номера](#добавление-нового-номера)

## Как устроены номера

Формат — `E` и четыре цифры. Диапазоны:

| Диапазон | Категория |
|---|---|
| `E1000–E1199` | Авторизация, доступ, Turnstile |
| `E2000–E2999` | Платежи, баланс, платёжные и внешние провайдеры |
| `E3000–E3999` | Подписка, устройства, Remnawave |
| `E4000–E4999` | Админка, контент, кампании, миграции |
| `E5000–E5999` | Инфраструктура, rate limit, QR |
| `E6000–E6999` | Абьюз подписок |
| `E9000–E9099` | Общие ответы по HTTP-статусу, когда конкретный код не сопоставлен |

Номер не меняется после публикации: новый код получает следующий свободный
номер в своём диапазоне. Один номер соответствует одному смысловому коду.

## Где номер виден

- **HTTP:** заголовок `X-Error-Number` добавляется к любому ответу с ошибкой.
  Конкретный код из `detail` имеет приоритет; иначе используется общий номер
  по HTTP-статусу. Тело ответа не меняется, поэтому старые клиенты совместимы.
- **Логи:** формат строки содержит поля `service` (`backend`, `frontend`, `bot`)
  и `error_number` (`E####` или `-`). Для warning/error номер определяется по
  коду в тексте записи. Frontend и bot присылают свои error/warning строки в
  `POST /api/system/errors`, backend пишет их в `logs/frontend.log` и
  `logs/bot.log` с тем же полем `service`.
- **Frontend:** заголовок доступен через CORS (`Access-Control-Expose-Headers`),
  серверный proxy frontend должен сохранить его. Клиент показывает номер рядом
  с локализованным текстом ошибки и передаёт его в поддержку.
- **Bot:** номер доступен в заголовке ответа backend. Текст пользователю
  остаётся локализованным, номер показывается в технической строке или логе.

## Категории

- **E1xxx** — вход, сессии, привязка провайдеров, права администратора,
  Turnstile.
- **E2xxx** — создание счетов, проверка платежей, баланс, платёжные методы и
  внешние провайдеры входа.
- **E3xxx** — тарифы, подписка, устройства, связь с Remnawave.
- **E4xxx** — административные настройки, кампании, рассылки, миграции.
- **E5xxx** — перегрузка, обслуживание, rate limit, отчёты и QR.
- **E6xxx** — превышение лимита IP и действия по абьюзу.
- **E9xxx** — общий ответ по статусу (`401`, `404`, `422`, `500` и т. п.).

## Справочник

| Номер | Код | Значение |
|---|---|---|
| `E1001` | `user_banned` | Пользователь заблокирован |
| `E1002` | `admin_access_required` | Требуются права администратора |
| `E1003` | `unknown_provider` | Неизвестный провайдер авторизации |
| `E1004` | `provider_already_connected` | Провайдер уже привязан к аккаунту |
| `E1005` | `potential_legacy_identity_support_required` | Нужна ручная проверка старой личности |
| `E1006` | `link_state_missing_initiator` | В состоянии привязки нет инициатора |
| `E1007` | `initiator_not_found` | Инициатор привязки не найден |
| `E1008` | `invalid_or_expired_state` | Состояние входа недействительно или истекло |
| `E1009` | `legacy_identity_user_missing` | Пользователь старой личности не найден |
| `E1010` | `cannot_ban_owner` | Владельца нельзя заблокировать |
| `E1011` | `target_user_not_found` | Целевой пользователь не найден |
| `E1012` | `user_id_required` | Не указан ID пользователя |
| `E1013` | `invalid_page` | Некорректный номер страницы |
| `E1014` | `invalid_page_size` | Некорректный размер страницы |
| `E1015` | `terms_required` | Требуется согласие с условиями |
| `E1016` | `admin_permission_required` | Недостаточно прав для действия |
| `E1017` | `campaign_access_denied` | Кампания вне области доступа |
| `E1018` | `owner_access_immutable` | Права владельца изменить нельзя |
| `E1019` | `employee_not_found` | Сотрудник не найден |
| `E1020` | `employee_user_not_found` | Пользователь для сотрудника не найден |
| `E1021` | `employee_already_exists` | Пользователь уже является сотрудником |
| `E1022` | `invalid_admin_permission` | Неизвестное право доступа |
| `E1023` | `campaign_scope_not_applicable` | Ограничение кампаний доступно только партнёру |
| `E1024` | `campaign_scope_invalid` | Некорректное ограничение кампаний |
| `E1025` | `invalid_admin_role` | Некорректная роль сотрудника |
| `E1101` | `turnstile_not_configured` | Turnstile не настроен |
| `E1102` | `turnstile_unavailable` | Turnstile недоступен |
| `E1103` | `turnstile_verification_failed` | Проверка Turnstile не пройдена |
| `E1104` | `turnstile_challenge_invalid` | Задание Turnstile недействительно |
| `E1105` | `turnstile_context_invalid` | Контекст Turnstile недействителен |
| `E1106` | `turnstile_endpoint_rate_limited` | Слишком много запросов Turnstile |
| `E1107` | `invalid_turnstile_cooldown_minutes` | Некорректная задержка Turnstile |
| `E2001` | `plan_unavailable` | Тариф недоступен для покупки |
| `E2002` | `no_active_subscription` | Нет активной подписки |
| `E2003` | `insufficient_balance` | Недостаточно средств |
| `E2004` | `sufficient_balance` | Баланса уже достаточно |
| `E2005` | `device_addon_unavailable` | Докупка устройств недоступна |
| `E2006` | `provider_unavailable` | Внешний провайдер недоступен |
| `E2007` | `payment_provider_disabled` | Платёжный провайдер отключён |
| `E2008` | `provider_exchange_failed` | Ошибка обмена у провайдера |
| `E2009` | `payment_method_not_found` | Способ оплаты не найден |
| `E2010` | `duplicate_payment_method` | Такой способ оплаты уже существует |
| `E2011` | `stale_payment_method_order` | Порядок способов оплаты устарел |
| `E2012` | `provider_not_supported_for_shortfall_topup` | Провайдер не поддерживает доплату разницы |
| `E2013` | `rate_only_for_stars` | Курс доступен только для Telegram Stars |
| `E2014` | `webhook_not_supported_for_stars` | Webhook не поддерживается для Telegram Stars |
| `E2015` | `unknown_payment_provider` | Неизвестный платёжный провайдер |
| `E2016` | `invalid_payment_provider_enabled` | Некорректный флаг провайдера |
| `E2017` | `invalid_payment_description_template` | Некорректный шаблон описания платежа |
| `E2018` | `invalid_quantity` | Некорректное количество |
| `E2019` | `invalid_quoted_plan_price` | Некорректная зафиксированная цена тарифа |
| `E2020` | `moxin_not_configured` | Moxin не настроен |
| `E2021` | `moxin_configuration_error` | Ошибка конфигурации Moxin |
| `E2022` | `payment_method_disabled` | Способ оплаты отключён |
| `E2023` | `payment_provider_error` | Ошибка платёжного провайдера |
| `E2024` | `payment_amount_below_minimum` | Сумма ниже минимума |
| `E2025` | `payment_amount_above_maximum` | Сумма выше максимума |
| `E2026` | `moxin_fields_only` | Moxin принимает только fields |
| `E2027` | `moxin_uses_shop_id` | Moxin использует shop_id |
| `E2028` | `invalid_moxin_secret` | Некорректный секрет Moxin |
| `E2029` | `invalid_payment_provider_secret` | Некорректный секрет провайдера |
| `E2030` | `invalid_payment_webhook_signature` | Неверная подпись webhook |
| `E2031` | `invalid_payment_webhook` | Некорректный webhook платежа |
| `E2032` | `payment_webhook_too_large` | Webhook платежа слишком большой |
| `E2033` | `invalid_payment_timeout` | Некорректный таймаут платежа |
| `E2034` | `cispay_not_configured` | cisPay не настроен |
| `E2035` | `cispay_configuration_error` | Ошибка конфигурации cisPay |
| `E2036` | `invalid_cispay_api_key` | Некорректный API-ключ cisPay |
| `E2037` | `payment_method_unavailable` | Способ оплаты больше не поддерживается |
| `E2038` | `anore_not_configured` | Anore не настроен |
| `E2039` | `anore_configuration_error` | Ошибка конфигурации Anore |
| `E2040` | `invalid_anore_api_key` | Некорректный API-ключ Anore |
| `E2041` | `invalid_anore_webhook_secret` | Некорректный секрет webhook Anore |
| `E2042` | `anore_uses_shop_id` | Anore использует shop_id |
| `E2043` | `invalid_payment_provider_field` | Поле не поддерживается этим провайдером |
| `E2044` | `gift_plan_not_public` | Подарить можно только публичный тариф |
| `E2045` | `gift_review_required` | Требуется проверка подарка |
| `E2046` | `stars_rate_reconciliation_required` | Требуется сверка курса Telegram Stars |
| `E2047` | `stars_fulfillment_pending` | Выдача Telegram Stars ожидает подтверждения |
| `E2048` | `stars_charge_conflict` | Конфликт списания Telegram Stars |
| `E2049` | `stars_reservation_not_found` | Резерв Telegram Stars не найден |
| `E2050` | `stars_reservation_mismatch` | Параметры резерва Telegram Stars не совпали |
| `E2051` | `stars_reservation_expired` | Резерв Telegram Stars истёк |
| `E2052` | `gift_refunded_to_balance` | Подарок возвращён на баланс |
| `E2053` | `payment_refunded_to_balance` | Оплата возвращена на баланс |
| `E2054` | `invoice_creation_unresolved` | Исход создания счёта не подтверждён |
| `E2055` | `payment_not_creating` | Платёж не находится в состоянии резервирования |
| `E2056` | `payment_requeue_requires_external_id` | Для повторной проверки нужен идентификатор платежа провайдера |
| `E2057` | `rollypay_not_configured` | RollyPay не настроен |
| `E2058` | `rollypay_configuration_error` | Ошибка конфигурации RollyPay |
| `E2059` | `invalid_rollypay_api_key` | Некорректный API-ключ RollyPay |
| `E2060` | `invalid_rollypay_webhook_secret` | Некорректный секрет webhook RollyPay |
| `E2061` | `rollypay_uses_api_key` | RollyPay использует API-ключ кассы |
| `E3001` | `remnawave_unavailable` | Remnawave недоступен |
| `E3002` | `subscription_page_not_found` | Страница подписки не найдена |
| `E3003` | `remnawave_profile_missing` | Профиль Remnawave отсутствует |
| `E3004` | `device_limit_max_exceeded` | Превышен максимальный лимит устройств |
| `E3005` | `plan_not_found` | Тариф не найден |
| `E3006` | `plan_period_not_found` | Период тарифа не найден |
| `E3007` | `invalid_plan_location_id` | Некорректная локация тарифа |
| `E3008` | `invalid_plan_location_icon` | Некорректная иконка локации |
| `E3009` | `plan_location_icon_not_found` | Иконка локации не найдена |
| `E3010` | `payment_not_found` | Платёж не найден |
| `E3011` | `location_not_found` | Локация не найдена |
| `E3012` | `unknown_flag_code` | Неизвестный код флага |
| `E3013` | `duplicate_location` | Такая локация уже существует для сквада |
| `E3014` | `flag_not_found` | Флаг не найден |
| `E3015` | `invalid_location_name` | Некорректное название локации |
| `E3016` | `invalid_squad_id` | Некорректный идентификатор сквада |
| `E3017` | `invalid_location_sort_order` | Некорректный порядок локации |
| `E3018` | `invalid_squad_order` | Некорректный порядок сквадов |
| `E3019` | `stale_squad_order` | Порядок сквадов изменился |
| `E3020` | `invalid_location_order` | Некорректный порядок локаций |
| `E3021` | `stale_location_order` | Порядок локаций изменился |
| `E3022` | `plan_deletion_disabled` | Удаление тарифов отключено |
| `E3023` | `user_provisioning_in_progress` | Доставка подписки требует завершения или сверки |
| `E3024` | `subscription_delivery_not_found` | Намерение доставки подписки не найдено |
| `E3025` | `subscription_delivery_not_reconciliation_required` | Намерение доставки не требует сверки |
| `E3026` | `subscription_delivery_pending_state` | Сначала завершите или повторите отложенное состояние доставки |
| `E3027` | `subscription_delivery_baseline_conflict` | Локальное состояние изменилось; откат baseline небезопасен |
| `E4001` | `campaign_not_found` | Кампания не найдена |
| `E4002` | `campaign_label_conflict` | Метка кампании уже занята |
| `E4003` | `campaign_label_immutable` | Метку кампании нельзя изменить |
| `E4004` | `campaign_none_bonus_must_be_exclusive` | Бонус NONE должен быть единственным |
| `E4005` | `duplicate_campaign_bonus_type` | Дублирующийся тип бонуса кампании |
| `E4006` | `invalid_campaign_bonus_amount` | Некорректная сумма бонуса кампании |
| `E4007` | `invalid_campaign_cashback_value` | Некорректный процент кэшбэка кампании |
| `E4008` | `invalid_campaign_cashback_minimum` | Некорректный минимум кэшбэка кампании |
| `E4009` | `campaign_plan_not_found_or_inactive` | Тариф кампании не найден или отключён |
| `E4010` | `campaign_period_not_found` | Период кампании не найден |
| `E4011` | `campaign_privilege_not_found` | Привилегия кампании не найдена |
| `E4012` | `invalid_range` | Некорректный диапазон |
| `E4013` | `invalid_time_zone` | Некорректный часовой пояс |
| `E4014` | `date_bounds_only_allowed_for_custom_range` | Границы дат допустимы только для custom |
| `E4015` | `start_date_required` | Требуется дата начала |
| `E4016` | `end_date_required` | Требуется дата окончания |
| `E4017` | `invalid_start_date` | Некорректная дата начала |
| `E4018` | `invalid_end_date` | Некорректная дата окончания |
| `E4019` | `invalid_date_range` | Некорректный диапазон дат |
| `E4020` | `start_date_before_campaign` | Дата начала раньше кампании |
| `E4021` | `end_date_after_today` | Дата окончания в будущем |
| `E4022` | `community_benefit_required` | Требуется бонус сообщества |
| `E4023` | `community_discount_plan_required` | Требуется тариф со скидкой сообщества |
| `E4024` | `community_free_plan_not_found_or_inactive` | Бесплатный тариф сообщества не найден |
| `E4025` | `information_section_disabled` | Раздел информации отключён |
| `E4026` | `item_not_found` | Элемент не найден |
| `E4027` | `broadcast_not_found` | Рассылка не найдена |
| `E4028` | `broadcast_not_editable` | Рассылка недоступна для редактирования |
| `E4029` | `broadcast_field_locked` | Поле рассылки заблокировано |
| `E4030` | `broadcast_media_presence_locked` | Наличие медиа в рассылке заблокировано |
| `E4031` | `broadcast_body_required` | Требуется текст рассылки |
| `E4032` | `broadcast_body_too_long` | Текст рассылки слишком длинный |
| `E4033` | `broadcast_target_ref_required` | Требуется ссылка на цель рассылки |
| `E4034` | `media_asset_not_found` | Медиафайл не найден |
| `E4035` | `scheduled_at_timezone_required` | Для отложенной рассылки нужен часовой пояс |
| `E4036` | `scheduled_at_in_past` | Время рассылки уже прошло |
| `E4037` | `unknown_rate_limit_rule` | Неизвестное правило rate limit |
| `E4038` | `unknown_notification_event` | Неизвестное событие уведомлений |
| `E4039` | `unknown_ticket_category` | Неизвестная категория тикета |
| `E4040` | `balance_adjustment_amount_invalid` | Некорректная сумма корректировки |
| `E4041` | `balance_adjustment_would_be_negative` | Баланс стал бы отрицательным |
| `E4042` | `balance_adjustment_amount_out_of_range` | Сумма корректировки вне диапазона |
| `E4043` | `duplicate_rate_limit_rule` | Дублирующееся правило rate limit |
| `E4044` | `duplicate_update_service` | Дублирующийся сервис обновлений |
| `E4045` | `ends_at_timezone_required` | Требуется часовой пояс окончания |
| `E4046` | `invalid_chat_target` | Некорректный чат Telegram |
| `E4047` | `invalid_timezone` | Некорректный часовой пояс |
| `E4048` | `invalid_remnawave_url` | Некорректный URL Remnawave |
| `E4049` | `invalid_s3_url` | Некорректный URL S3 |
| `E4050` | `invalid_brand_name` | Некорректное название бренда |
| `E4051` | `invalid_logo_url` | Некорректный URL логотипа |
| `E4052` | `unsupported_logo_image` | Неподдерживаемое изображение логотипа |
| `E4053` | `logo_file_too_large` | Файл логотипа слишком большой |
| `E4054` | `logo_source_unavailable` | Источник логотипа недоступен |
| `E4055` | `brand_logo_not_found` | Логотип бренда не найден |
| `E4056` | `session_not_found` | Сессия миграции не найдена |
| `E4057` | `session_not_running` | Сессия миграции не выполняется |
| `E4058` | `session_not_stopped` | Сессия миграции не остановлена |
| `E4059` | `session_not_ready` | Сессия миграции не готова |
| `E4060` | `session_not_finished` | Сессия миграции не завершена |
| `E4061` | `another_session_already_active` | Уже есть активная сессия миграции |
| `E4062` | `nothing_to_resume` | Нечего возобновлять |
| `E4063` | `config_immutable_once_running` | Конфигурация неизменяема после запуска |
| `E4064` | `conflict_code_mismatch` | Код конфликта не совпадает |
| `E4065` | `file_too_large` | Файл слишком большой |
| `E4066` | `invalid_provider_category` | Некорректная категория провайдера |
| `E4067` | `invalid_user_scope` | Некорректная область пользователей |
| `E4068` | `item_not_conflict` | Элемент не является конфликтом |
| `E4069` | `item_not_failed` | Элемент не находится в ошибке |
| `E4070` | `session_not_in_a_repairable_state` | Сессия не подлежит восстановлению |
| `E4071` | `unsupported_conflict_action` | Неподдерживаемое действие конфликта |
| `E4072` | `user_id_not_a_candidate` | Пользователь не является кандидатом |
| `E4073` | `plan_has_open_payments` | Есть незавершённые платежи по тарифу |
| `E4074` | `plan_period_has_open_payments` | Есть незавершённые платежи за период |
| `E4075` | `broadcast_dispatch_active` | Рассылка ещё отправляется |
| `E4076` | `plan_defaults_have_open_payments` | Есть незавершённые платежи по условиям тарифа по умолчанию |
| `E4077` | `invalid_brand_support_url` | Некорректная ссылка поддержки |
| `E4078` | `invalid_brand_news_url` | Некорректная ссылка новостного канала |
| `E5001` | `unsupported_update_service` | Неподдерживаемый сервис обновлений |
| `E5002` | `unsupported_service_version_report` | Неподдерживаемый отчёт о версии |
| `E5003` | `error_report_too_large` | Отчёт об ошибках слишком большой |
| `E5004` | `service_busy` | Сервис перегружен |
| `E5005` | `maintenance_active` | Идут технические работы |
| `E5006` | `rate_limit_exceeded` | Превышен лимит запросов |
| `E5007` | `qr_data_required` | Не переданы данные для QR-кода |
| `E5008` | `error_report_empty` | Отчёт об ошибках не содержит строк |
| `E5009` | `backup_settings_unavailable` | Настройки резервирования недоступны |
| `E5010` | `backup_storage_not_found` | Хранилище резервных копий не найдено |
| `E5011` | `pitr_switch_requires_operator` | Изменение хранилища PITR требует действий оператора |
| `E5012` | `backup_storage_incomplete` | Хранилище резервных копий настроено не полностью |
| `E5013` | `backup_storage_name_exists` | Название хранилища уже используется |
| `E5014` | `pitr_storage_in_use` | Хранилище используется PITR |
| `E5015` | `backup_storage_connection_failed` | Проверка хранилища не выполнена |
| `E5016` | `backup_password_required` | Не задан пароль резервного копирования |
| `E5017` | `backup_job_not_found` | Задание резервного копирования не найдено |
| `E5018` | `backup_storage_request_failed` | Операция с хранилищем не выполнена |
| `E5019` | `backup_file_not_found` | Резервная копия не найдена |
| `E5020` | `invalid_cursor` | Некорректный курсор списка |
| `E5021` | `backup_storage_location_exists` | Это расположение хранилища уже настроено |
| `E6001` | `abuse_alert_not_found` | Оповещение об абьюзе не найдено |
| `E6002` | `abuse_alert_not_open` | Оповещение об абьюзе уже закрыто |
| `E6003` | `invalid_abuse_status` | Некорректный статус абьюза |
| `E6004` | `invalid_ban_duration` | Некорректный срок блокировки |
| `E6005` | `unsupported_abuse_action` | Неподдерживаемое действие с абьюзом |

## Добавление нового номера

1. Добавьте код и следующий свободный номер в
   `services/backend/app/services/error_codes.py` в подходящий диапазон.
2. Обновите таблицу этого документа в том же коммите.
3. Не переиспользуйте номер для другого смысла и не удаляйте старые записи:
   номер остаётся в справочнике, даже если код перестал возвращаться.
4. Новый код в `detail` должен быть `snake_case`; для структурированного
   `detail` используйте поле `code`.

Общие номера `E9000–E9012` закреплены за HTTP-статусами: `400` → `E9000`,
`401` → `E9001`, `402` → `E9002`, `403` → `E9003`, `404` → `E9004`,
`409` → `E9005`, `413` → `E9006`, `422` → `E9007`, `429` → `E9008`,
`500` → `E9009`, `502` → `E9010`, `503` → `E9011`, `504` → `E9012`.
