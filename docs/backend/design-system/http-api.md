# Дизайн-система HTTP API

Обязательные правила HTTP-контракта backend: именование URL, методы и коды
статуса, авторизация, схемы, ошибки, пагинация, статусы, время и деньги,
секреты, SSE и загрузки. Общие принципы и чек-лист — в
[README дизайн-системы](README.md), каталог маршрутов — в [API](../api.md).

## Оглавление

- [Именование URL и ресурсов](#именование-url-и-ресурсов)
- [Методы и коды статуса](#методы-и-коды-статуса)
- [Зависимости авторизации](#зависимости-авторизации)
- [Схемы запросов и валидация](#схемы-запросов-и-валидация)
- [Схемы ответов и имена полей](#схемы-ответов-и-имена-полей)
- [Контракт ошибок](#контракт-ошибок)
- [Пагинация и списки](#пагинация-и-списки)
- [Словарь статусов](#словарь-статусов)
- [Время, деньги и идентификаторы](#время-деньги-и-идентификаторы)
- [Секреты в API](#секреты-в-api)
- [Server-Sent Events](#server-sent-events)
- [Загрузки и медиа](#загрузки-и-медиа)

## Именование URL и ресурсов

- **Префикс:** каждый маршрут начинается с `/api`. `/api/v1` не используется;
  имя пакета роутеров `app/api/v1` — только внутреннее.
- **Сначала аудитория:** `/api/admin/...`, `/api/me/...`, затем ресурс.
- **Ресурсы — существительные во множественном числе** в kebab-case:
  `payment-methods`, `promo-codes`, `bulk-actions`, `ad-campaigns`,
  `rate-limits`, `auth-providers`, `subscription-pages`.
- **Синглтоны — в единственном числе:** `/api/me/subscription`,
  `/api/admin/settings/turnstile`, `/api/exchange-rate`.
- **Сегменты пути — только kebab-case.** Без `snake_case` и camelCase в путях
  (`login-code`, `topup-shortfall`, `device-limit`, `read-all`).
- **Идентификаторы — параметры пути** в `{snake_case}`: `/{user_id}`,
  `/{telegram_id}`, `/{session_id}`. Маршруты бота адресуют пользователя по
  `telegram_id`; маршруты кабинета и админки — по внутреннему `user_id`.
- **Действия, не являющиеся CRUD,** — сегмент-глагол после ресурса, всегда
  `POST`: `/add-days`, `/deduct-days`, `/regenerate-link`, `/accept-terms`,
  `/activate-account`, `/dry-run`, `/preview-recipients`, `/read-all`.
- **Потоки** заканчиваются на `/stream` (host nginx опирается на этот суффикс
  для небуферизованного проксирования).
- **Query-параметры** — в `snake_case` (`page`, `page_size`, `status_filter`,
  `query`).

## Методы и коды статуса

Допустимые методы: `GET`, `POST`, `PATCH`, `DELETE` (CORS allow-list содержит
ровно эти четыре). `PUT` не используется.

| Метод | Использование |
|---|---|
| `GET` | Чтение; никогда не меняет состояние |
| `POST` | Создание и любое действие вне CRUD (включая идемпотентные, например проверку платежа) |
| `PATCH` | Частичное изменение: пропущенные поля не меняются |
| `DELETE` | Удаление; для записей, на которые ссылаются платежи или пользователи, предпочтительно отключение |

Коды успеха:

| Код | Когда |
|---|---|
| `200` | По умолчанию для чтения, изменений и действий, возвращающих тело |
| `201` | Создание, возвращающее созданный ресурс |
| `202` | Работа принята и продолжается в фоне |
| `204` | Успех без тела (удаления, подтверждения) |

Коды ошибок и их смысл в проекте:

| Код | Смысл |
|---|---|
| `400` | Запрос корректен, но операция неприменима (`device_addon_unavailable`, `sufficient_balance`, `terms_required`) |
| `401` | JWT отсутствует, некорректен или истёк |
| `402` | Недостаточно средств; тело содержит недостающую сумму (см. [структурированные детали](#структурированные-детали)) |
| `403` | Аутентифицирован, но не допущен: не администратор, заблокирован (`user_banned`), неверный внутренний ключ, требуется Turnstile |
| `404` | Ресурс не существует или не виден вызывающему |
| `409` | Конфликт состояния: дубликат, уже подключено, неверная стадия жизненного цикла, устаревший порядок |
| `413` | Тело или загрузка превышает лимит размера |
| `422` | Ошибка валидации: ошибки FastAPI/Pydantic и доменная валидация административного ввода |
| `429` | Rate limit; всегда с `Retry-After` |
| `502` | Upstream (Remnawave, платёжный провайдер) ответил ошибкой или непригодными данными |
| `503` | Зависимость или функция недоступна: провайдер выключен/не настроен, обслуживание, исчерпан пул БД (`service_busy`, `Retry-After: 1`), drain |

Правила:

- Статус выбирается по смыслу, а не по удобству: выключенный провайдер —
  `503`, ответ провайдера с ошибкой — `502`.
- Ресурс, который вызывающий не должен видеть, — `404`, а не `403`, чтобы не
  раскрывать существование (правило IDOR).
- Webhook-и отвечают `200 {"ok": true}` на каждое принятое или намеренно
  проигнорированное уведомление, чтобы провайдер прекратил повторы; неверная
  подпись — `400`: `Invalid signature` у Heleket и `Invalid headers` у Platega
  (прежний контракт), `invalid_payment_webhook_signature` у Moxin, 2328 Pay,
  cisPay и Anore.

## Зависимости авторизации

Источник: `services/backend/app/api/deps.py`. Маршруты используют готовые алиасы;
проверки ключа или JWT внутри роутера не реализуются заново.

| Алиас | Принимает | Использование |
|---|---|---|
| `CabinetAuth` | Bearer JWT → `dict` сессии | Маршруты кабинета, которым нужна только сессия |
| `CurrentUser` | Bearer JWT → `User` (с переходом по merge-перенаправлениям) | Маршруты кабинета, работающие с пользователем |
| `OptionalCurrentUser` | Bearer JWT или ничего | Публичные маршруты с персонализацией |
| `AdminAuth` | Bearer JWT владельца (`OWNER_ID`) или сотрудника с правом на действие; неизвестный маршрут `/api/admin/*` закрыт для сотрудников fail-closed | Каждый маршрут `/api/admin/*` |
| `CabinetAuthSSE` / `AdminAuthSSE` | Заголовок Bearer или `?token=` | Только маршруты `/stream` (EventSource не умеет задавать заголовки); значение query редактируется в access-логах |
| `InternalAuth` | `X-Internal-Key` (сравнение за постоянное время) | Маршруты бота и служебные маршруты `/api/system/*` |
| `PitrConfigAuth` | `X-PITR-Config-Key` = `PITR_CONFIG_API_KEY` | Только `GET /api/system/pitr-config` для pgBackRest sidecar |
| `InternalOrCabinetAuth` / `InternalOrCabinetSession` | Любой из вариантов выше | Маршруты, общие для бота и кабинета |
| `DB` | `AsyncSession` в рамках запроса | Никогда на маршруте потока |

Фиксированные тела ошибок авторизации: `401 Not authenticated`,
`401 Invalid or expired token`, `403 Admin access required`, `403
admin_permission_required` (сотруднику не хватает конкретного права), `403
campaign_access_denied` (кампания вне области партнёра), `403 Forbidden`
(внутренний ключ), `403 user_banned`, `400 terms_required` (вход без явного
согласия с условиями). Сотрудники и матрица прав — в
[сотрудниках и ролях](../staff-roles.md).

## Схемы запросов и валидация

- Тела запросов — модели Pydantic v2, объявленные рядом с использующим их
  роутером (`Admin<Domain>Update`, `<Domain>Create`, `<Action>Request`). Общие
  модели находятся в `services/backend/app/schemas/`.
- Ввод ограничивается в схеме: `Field(max_length=...)`, `ge`/`le`,
  `Literal[...]` для перечислений. Свободный текст всегда имеет `max_length`.
- У моделей `PATCH` все поля необязательные (`| None = None`). Отсутствие поля
  в теле означает «без изменений»; роутер различает пропущенное поле и явный
  `null` через `model_fields_set` / `model_dump(exclude_unset=True)`. Явный
  `null` очищает nullable-значение (например `icon_source_url` тарифа или
  персональный override партнёрской программы), а для обязательных полей
  отклоняется. Секреты очищаются пустой строкой (см.
  [секреты в API](#секреты-в-api)).
- Модели административных настроек, которые могут получить лишние поля от
  старого или нового frontend, используют
  `model_config = ConfigDict(extra="ignore")`.
- Доменная валидация, которую Pydantic не выражает, возвращает `422` с кодом
  `snake_case` (`invalid_payment_description_template`, недопустимая пара метода,
  диапазон суммы).
- Query-параметры валидируются через `Query(ge=..., le=..., max_length=...)`.
- JSON запроса — в `snake_case`, как поля ответа.

## Схемы ответов и имена полей

- Каждый JSON-маршрут объявляет `response_model` (он входит в
  `route_contract.json`). Модели ответа заканчиваются на `Response`, `Out`,
  `Item` или `Page`; общие модели используют
  `ConfigDict(from_attributes=True)`.
- Имена полей — `snake_case`. В новых моделях нет алиасов.
- Ответы никогда не раскрывают внутренности ORM (`updated_by_user_id`,
  зашифрованные колонки, сырые payload провайдеров).

| Шаблон | Смысл | Примеры |
|---|---|---|
| `id`, `<entity>_id` | Внутренние целочисленные ID | `payment_id`, `ticket_id`, `method_id` |
| `telegram_id` | Telegram ID пользователя, nullable для аккаунтов только с OpenID | Список пользователей в админке |
| `external_id`, `<provider>_uuid` | Идентификаторы на стороне провайдера (строки) | `transaction_id`, `heleket_uuid` |
| `*_at` | Время с часовым поясом | `created_at`, `expires_at`, `terms_accepted_at` |
| `enabled` | Переключатель функции или записи | Способы оплаты, провайдеры, Turnstile |
| `*_configured` | Секрет только на запись задан | `client_secret_configured`, `api_key_configured` |
| `status` | Стадия жизненного цикла из фиксированного словаря | [Словарь статусов](#словарь-статусов) |
| `mode`, `scope` | Перечисляемый переключатель поведения | `mode`, `scope` Turnstile |
| `*_count`, `total` | Счётчики | `unread_count`, `sole_login_users_count` |
| `*_amount`, `price`, `balance` | Деньги | [Время, деньги и идентификаторы](#время-деньги-и-идентификаторы) |
| `*_percent` | Процент числом, а не долей | `markup_percent`, `discount_percent` |
| `display_name`, `*_display_name` | Подпись для показа на языке `lang` (затем язык аккаунта, затем `ru`); стабильный ключ остаётся в `name`/`*_name` | `display_name` тарифа, `current_plan_display_name` |
| `source` | Откуда взято значение (`database`, `unconfigured`) | Провайдеры авторизации |

Nullable означает «неизвестно или неприменимо», но никогда не «ошибка». Поле,
которое может быть `null`, описывается как nullable в контракте (например
`crypto_amount` Heleket).

## Контракт ошибок

### Форма

Каждая ошибка — JSON-объект с ключом `detail`, созданный `HTTPException` или
`JSONResponse` middleware:

```json
{ "detail": "plan_unavailable" }
```

- **Новые ошибки используют код `snake_case`** в `detail`, а не предложение.
  Frontend сопоставляет коды с локализованным текстом и выводит только
  известные коды (allow-list `src/lib/admin-settings-errors.ts`); неизвестный
  код заменяется общим сообщением.
- Коды описывают причину с точки зрения вызывающего:
  `<object>_not_found`, `<object>_unavailable`, `<object>_already_<state>`,
  `unknown_<thing>`, `unsupported_<thing>`, `<process>_not_<state>`.
- Тела ошибок никогда не содержат секретов, stack trace, SQL, ответов
  провайдеров или внутренних hostname.
- Каждый ответ с ошибкой дополнительно содержит заголовок `X-Error-Number`:
  конкретный номер из `detail` (`snake_case`-код или структурированный
  `{code, ...}`), иначе общий номер по HTTP-статусу. Тело ответа не меняется;
  CORS открывает заголовок через `Access-Control-Expose-Headers`. Полный
  справочник и правила нумерации — в [номерах ошибок](../error-codes.md).
- Ошибки валидации FastAPI сохраняют стандартную форму `422`
  (`detail: [{loc, msg, type}]`) и получают общий номер `E9007`.

### Структурированные детали

Если клиенту для восстановления нужны данные, `detail` — объект с `code`:

```json
{
  "detail": {
    "code": "insufficient_balance",
    "price": "499.00",
    "required_topup": "120.50"
  }
}
```

Деньги в структурированных деталях — десятичные строки.

### Тела уровня middleware

| Статус | Тело | Источник |
|---|---|---|
| `429` | `{"detail": "rate_limit_exceeded"}` + `Retry-After`; при активном Turnstile также `captcha_required: true`, `captcha_challenge` | `RateLimitMiddleware` |
| `403` | `{"detail": "turnstile_required", "captcha_required": true, "captcha_challenge": "..."}` | `RateLimitMiddleware`, Turnstile `always` |
| `503` | `{"detail": "maintenance_active"}` | `MaintenanceMiddleware` (пользовательские изменения под `/api/me`, `/api/payments`, `/api/promo`, `/api/referral`, `/api/users`) |
| `503` | `{"detail": "service_busy"}` + `Retry-After: 1` | Обработчик таймаута пула БД в `main.py` |

Клиенты считают сигналом показать Turnstile поле `captcha_required`, а не
только код статуса.

### Справочник кодов

| Область | Коды |
|---|---|
| Авторизация | `user_banned`, `unknown_provider`, `provider_already_connected`, `potential_legacy_identity_support_required`, `link_state_missing_initiator`, `initiator_not_found`, `invalid_or_expired_state`, `legacy_identity_user_missing` |
| Turnstile | `turnstile_not_configured`, `turnstile_unavailable`, `turnstile_verification_failed`, `turnstile_challenge_invalid`, `turnstile_context_invalid`, `turnstile_endpoint_rate_limited`, `invalid_turnstile_cooldown_minutes` |
| Локации тарифов | `invalid_plan_location_id`, `invalid_plan_location_icon`, `plan_location_icon_not_found`, `location_not_found`, `unknown_flag_code`, `duplicate_location`, `flag_not_found`, `invalid_location_name`, `invalid_squad_id`, `invalid_location_sort_order` |
| Коммерция | `plan_unavailable`, `no_active_subscription`, `insufficient_balance`, `sufficient_balance`, `device_addon_unavailable`, `provider_unavailable`, `payment_provider_disabled`, `provider_exchange_failed`, `payment_method_not_found`, `duplicate_payment_method`, `stale_payment_method_order`, `provider_not_supported_for_shortfall_topup`, `rate_only_for_stars`, `webhook_not_supported_for_stars`, `unknown_payment_provider`, `invalid_payment_provider_enabled`, `invalid_payment_description_template`, `invalid_quantity`, `invalid_quoted_plan_price`, `gift_period_required`, `gift_plan_not_public`, `gift_plan_missing`, `gift_activation_failed` |
| Moxin | `moxin_not_configured`, `moxin_configuration_error`, `payment_method_disabled`, `payment_provider_error`, `payment_amount_below_minimum`, `payment_amount_above_maximum`, `remnawave_unavailable`, `moxin_fields_only`, `moxin_uses_shop_id`, `invalid_moxin_secret`, `invalid_payment_provider_secret`, `invalid_payment_webhook_signature`, `invalid_payment_webhook`, `payment_webhook_too_large` |
| 2328 Pay | `2328pay_not_configured`, `2328pay_configuration_error`, `invalid_payment_timeout`; общие ошибки платежей — как для Moxin |
| cisPay | `cispay_not_configured`, `cispay_configuration_error`, `invalid_cispay_api_key`; общие ошибки платежей — как для Moxin |
| Anore | `anore_not_configured`, `anore_configuration_error`, `invalid_anore_api_key`, `invalid_anore_webhook_secret`, `anore_uses_shop_id`, `invalid_payment_provider_field`; общие ошибки платежей — как для Moxin |
| RollyPay | `rollypay_not_configured`, `rollypay_configuration_error`, `invalid_rollypay_api_key`, `invalid_rollypay_webhook_secret`, `rollypay_uses_api_key`; общие ошибки платежей — как для Moxin |
| Кампании | `campaign_not_found`, `campaign_label_conflict`, `campaign_label_immutable`, `campaign_none_bonus_must_be_exclusive`, `duplicate_campaign_bonus_type`, `invalid_campaign_bonus_amount`, `invalid_campaign_cashback_value`, `invalid_campaign_cashback_minimum`, `campaign_plan_not_found_or_inactive`, `campaign_period_not_found`, `campaign_privilege_not_found`, `invalid_range`, `invalid_time_zone`, `date_bounds_only_allowed_for_custom_range`, `start_date_required`, `end_date_required`, `invalid_start_date`, `invalid_end_date`, `invalid_date_range`, `start_date_before_campaign`, `end_date_after_today`, `invalid_page`, `invalid_page_size` |
| Предложение сообщества | `community_benefit_required`, `community_discount_plan_required`, `community_free_plan_not_found_or_inactive` |
| Контент | `information_section_disabled`, `subscription_page_not_found`, `item_not_found` |
| Рассылки | `broadcast_not_found`, `broadcast_not_editable`, `broadcast_field_locked`, `broadcast_media_presence_locked`, `broadcast_body_required`, `broadcast_body_too_long` (`max_length`), `broadcast_target_ref_required`, `media_asset_not_found`, `scheduled_at_timezone_required`, `scheduled_at_in_past`, `<field>_required` ([правила](../broadcasts.md#редактирование)) |
| Админка | `admin_permission_required`, `campaign_access_denied`, `owner_access_immutable`, `employee_not_found`, `employee_user_not_found`, `employee_already_exists`, `invalid_admin_permission`, `campaign_scope_not_applicable`, `campaign_scope_invalid`, `invalid_admin_role`, `cannot_ban_owner`, `target_user_not_found`, `user_id_required`, `unknown_rate_limit_rule`, `unknown_notification_event`, `unknown_ticket_category`, `balance_adjustment_amount_invalid`, `balance_adjustment_would_be_negative`, `balance_adjustment_amount_out_of_range`, `duplicate_rate_limit_rule`, `duplicate_update_service`, `duplicate_plan_name`, `invalid_plan_name`, `ends_at_timezone_required`, `invalid_chat_target`, `invalid_timezone`, `invalid_remnawave_url`, `invalid_s3_url` |
| Бренд проекта | `invalid_brand_name`, `invalid_logo_url`, `unsupported_logo_image`, `logo_file_too_large`, `logo_source_unavailable`, `brand_logo_not_found`, `invalid_brand_theme`, `invalid_brand_background`, `invalid_brand_accent`, `invalid_brand_font`, `invalid_brand_support_url`, `invalid_brand_news_url`, `custom_font_missing`, `unsupported_font_format`, `font_file_too_large`, `brand_font_not_found` |
| Миграции | `session_not_found`, `session_not_running`, `session_not_stopped`, `session_not_ready`, `session_not_finished`, `another_session_already_active`, `nothing_to_resume`, `config_immutable_once_running`, `conflict_code_mismatch`, `file_too_large`, `invalid_provider_category`, `invalid_user_scope`, `item_not_conflict`, `item_not_failed`, `session_not_in_a_repairable_state`, `unsupported_conflict_action`, `user_id_not_a_candidate` |
| Система | `unsupported_update_service`, `unsupported_service_version_report`, `error_report_too_large`, `service_busy`, `maintenance_active`, `rate_limit_exceeded` |
| Резервные копии | `backup_settings_unavailable`, `backup_storage_not_found`, `pitr_switch_requires_operator`, `backup_storage_incomplete`, `backup_storage_name_exists`, `backup_storage_location_exists`, `pitr_storage_in_use`, `backup_storage_connection_failed`, `backup_password_required`, `backup_job_not_found`, `backup_storage_request_failed`, `backup_file_not_found`, `invalid_cursor` |

Существующий код переиспользуется, если смысл совпадает; новый код
добавляется в эту таблицу и в карту переводов потребителя в рамках одного
изменения контракта. `provider_unavailable` (`E2006`) используется и для
внешних провайдеров входа: отключённый провайдер отвечает тем же `503`.

## Пагинация и списки

Постраничные списки используют пагинацию по номеру страницы с одной формой
ответа:

```json
{ "items": [], "total": 0, "page": 1, "page_size": 20 }
```

- Параметры: `page` (`ge=1`, по умолчанию `1`) и `page_size`.
- `page_size` либо ограничен диапазоном (`ge=1, le=100`), либо привязан к
  набору допустимых значений; неподдерживаемое значение заменяется значением по
  умолчанию, а не вызывает ошибку:

| Список | Допустимый `page_size` | По умолчанию |
|---|---|---|
| Реферальные списки и история баланса кабинета (`me_common._PAGE_SIZES`) | `10, 20, 50` | `20` |
| Пользователи в админке (`admin_users._PAGE_SIZES`) | `30, 50, 100` | `30` |
| История баланса пользователя в админке | `1–100` | `20` |
| Тикеты поддержки и новости в админке | `1–100` | `20` |

- Порядок детерминирован (уникальная колонка — последний ключ сортировки),
  поэтому страницы не пересекаются.
- Короткие естественно ограниченные коллекции (тарифы, способы оплаты,
  провайдеры, FAQ) возвращаются обычным JSON-массивом без обёртки страницы.
- Внутренняя пакетная работа (рассылки, сверка) использует keyset-страницы
  (`id > last_id ORDER BY id LIMIT n`); как шаблон API это не публикуется.

## Словарь статусов

Статусы — строки `snake_case` в нижнем регистре из фиксированного набора,
хранятся в колонках `String(16..32)` и объявляются константами модуля
(кортежи `*_STATUSES`) или `Literal[...]`. В API статусы не локализуются.

| Область | Значения |
|---|---|
| Подписка (`users.subscription_status`) | `inactive`, `active`, `expired`; замороженная подписка — `inactive` с заполненным `subscription_frozen_at` ([заморозка](../payment-disputes.md#заморозка-подписки)) |
| Платёж | `pending`, `processing` (только в API), `completed`, `failed`, `cancelled`, `refunded`, `wrong_amount`; chargeback — `refunded` с отрицательной суммой в истории баланса |
| Тикет поддержки | `open`, `closed` |
| Рассылка | `draft`, `scheduled`, `sending`, `sent`, `failed` |
| Фоновые задачи (синхронизация тарифов, массовые действия) | `pending`, `running`, `completed`, `completed_with_errors`, `failed` |
| Сессия миграции | `analyzing`, `ready`, `running`, `stop_requested`, `stopped`, `reconciling`, `completed`, `completed_with_errors`, `failed` |
| Элемент миграции | `pending`, `running`, `successful`, `merged`, `skipped`, `excluded`, `conflict`, `failed` |
| `type` уведомления в кабинете | `ticket_reply`, `privilege_changed`, `broadcast`, `community_discount` |
| `mode` / `scope` Turnstile | `disabled`, `on_rate_limit`, `always` / `user_interface`, `global` |
| Готовность административных настроек | `disabled`, `incomplete`, `ready` |
| `mode` отслеживания обновлений | `off`, `manual`, `automatic` |

Frontend окрашивает статусы единообразно (`green-500` — успех/активно,
`amber-500` — ожидание/предупреждение, `accent-bright` — сбой), поэтому новый
статус должен быть отнесён в контракте к одному из этих трёх смыслов.

## Время, деньги и идентификаторы

### Время

- Хранение: каждая колонка времени — `DateTime(timezone=True)`, UTC.
- API: ISO 8601 / RFC 3339 с часовым поясом в сериализации Pydantic
  (`2026-09-18T00:00:00Z`). API никогда не возвращает локальное время.
- Текст для людей (Telegram, строки логов): `HH:MM:SS DD.MM.YYYY`, даты
  `DD.MM.YYYY`, в часовом поясе `NOTIFY_TIMEZONE` (иначе UTC).
- Длительности в API — целые числа с единицей в имени (`duration_days`,
  `retry_after` в секундах, `cooldown_minutes`).

### Деньги

- Хранение и расчёты: `Decimal`; базовая валюта — RUB.
- API: поля `Decimal` сериализуются как JSON-строки (`"499.00"`); клиенты
  разбирают их как десятичные числа, а не float.
- Текст Telegram: два знака после запятой и знак рубля через пробел —
  `499.00 ₽`; изменения со знаком — `+120.00 ₽`.
- Суммы в криптовалюте — информационная оценка и могут быть `null`.
- Коды валют — в верхнем регистре; ключи опций с сетью — `COIN:NETWORK`
  (`USDT:TRC20`), `currency` счёта — только монета.
- Ответы счетов Moxin и 2328 Pay используют десятичные строки; существующий ответ
  shortfall сохраняет числовые денежные поля.

### Идентификаторы

- Внутренние ID — целые числа. Telegram ID — целые числа (64 бита).
- Telegram ID в сообщениях оборачиваются в `<code>` для копирования одним
  касанием.

## Секреты в API

- Секретные поля **только на запись**. Модели чтения показывают только
  `<name>_configured: bool`.
- В моделях изменения: поле пропущено → без изменений; пустая строка →
  очистка; другое значение → замена и повторное шифрование.
- Сохранённый секрет, который нельзя расшифровать, отображается как безопасный
  статус/ошибка конфигурации, никогда как `500` и никогда с шифротекстом.
- `GET /api/system/pitr-config` — единственный маршрут, возвращающий секретные
  данные; он доступен только pgBackRest sidecar по `PitrConfigAuth`
  (`X-PITR-Config-Key`), а `X-Internal-Key` для него не подходит.
- Moxin использует открытый nullable integer `shop_id` (`null` очищает) и
  write-only `public_key`, `api_key`, `cash_key`, `webhook_secret`.
  `method_key` фиксирует первоначальный выбор в кабинете; страница оплаты
  Moxin позволяет плательщику выбрать итоговый способ. Подробности —
  [Moxin](../moxin-integration.md).

2328 Pay сохраняет UUID проекта как write-only `merchant_id` и ключ как
write-only `api_key`; оба имеют только флаги `*_configured`. Внешний
`provider_uuid` отличается от локального `payment_uuid`. Подробности:
[2328 Pay](../2328pay-integration.md).

Anore использует открытый `shop_id` и write-only `api_key`/`webhook_secret`.
`merchant_id` для него отклоняется. Внешний UUID счёта хранится в
`transaction_id`/`external_id` и отличается от локального `payment_uuid`.
Подробности: [Anore](../anore-integration.md).

RollyPay использует write-only `api_key` (префикс `rpk_` необязателен) и `webhook_secret`
(signing secret); `merchant_id` отклоняется. Внешний `payment_id` хранится в
`transaction_id`/`external_id` и отличается от локального `payment_uuid`.
Подробности: [RollyPay](../rollypay-integration.md).

## Server-Sent Events

Источник: `services/backend/app/services/sse.py`.

| Маршрут | Авторизация | События |
|---|---|---|
| `GET /api/me/notifications/stream` | `CabinetAuthSSE` | `connected`, `notification`, `ticket_message` |
| `GET /api/admin/support/stream` | `AdminAuthSSE` | `connected`, `ticket_message` |
| `GET /api/admin/migrations/bedolaga/{session_id}/stream` | `AdminAuthSSE` | `status`, `progress`, `completed` |

Формат кадра (`sse.format_event`):

```text
event: notification
data: {"id": 1, "type": "ticket_reply", "ticket_id": 7, "message": null, "read": false, "created_at": "...", "unread_count": 3}

```

Правила:

- Имена событий — `snake_case`; `data` всегда JSON-объект.
- Первый кадр — `event: connected` с `{}`.
- Кадр-комментарий `: keep-alive` отправляется после 15 с тишины.
- Заголовки: `Content-Type: text/event-stream`, `Cache-Control: no-cache`,
  `X-Accel-Buffering: no`.
- Payload содержит идентификаторы и небольшие счётчики; полные данные клиенты
  перечитывают через REST. Доставка между worker'ами использует PostgreSQL
  `NOTIFY` с лимитом 8000 байт — более крупные события отбрасываются с записью
  ошибки в лог.
- Поток никогда не удерживает сессию БД: пользователь определяется в короткой
  сессии, которая закрывается до начала потока.
- Каждый поток использует `sse.event_stream`. При остановке
  (`SIGTERM`/`SIGINT` → `readiness.begin_drain` → `sse.close_streams`) открытые
  потоки сразу завершаются обычным концом ответа; события в очереди
  отбрасываются, событие остановки не отправляется. Клиенты переподключаются и
  перечитывают состояние через REST.

## Загрузки и медиа

| Загрузка | Лимит (настройка) | Принимается |
|---|---|---|
| Логотип бренда проекта | 5 MiB, ≤ 4096×4096 px | PNG, JPEG, WEBP; проверяется и сохраняется как PNG |
| Шрифт бренда проекта | 2 MiB | WOFF2; проверяется сигнатура `wOF2`, байты сохраняются без перекодирования |
| Изображение тикета поддержки | `TICKET_IMAGE_MAX_MB` (10 MB), ≤ 40 Мп | JPEG, PNG, WEBP; перекодируется `ticket_image.py`, метаданные удаляются |
| Медиа рассылки | `BROADCAST_GIF_MAX_MB` (15 MB), `BROADCAST_VIDEO_MAX_MB` (50 MB) | `image` (очищается как изображения тикетов), `gif`, `video` |
| Дамп миграции Bedolaga | `MIGRATION_UPLOAD_MAX_MB` (100 MB) | Архив миграции |
| Отчёт об ошибках frontend/бота | Тело 2 MB | JSON |

- Слишком большое тело возвращает `413`; некорректное содержимое — `422`.
- `GET /api/branding/logo?revision=...` отдаёт только совпадающую ревизию,
  отвечает PNG без кеширования и запрещает MIME-sniffing; исходные URL не
  доступны через публичный API.
- `GET /api/branding/font?revision=...` отдаёт точные WOFF2-байты только при
  совпадении ревизии, без кеширования и с запретом MIME-sniffing.
- `GET /api/flags` — публичный каталог ISO-кодов и названий;
  `GET /api/flags/{code}.svg` отдаёт локальный SVG с
  `image/svg+xml`, годовым публичным кешем и `X-Content-Type-Options: nosniff`.
  Приложение не загружает флаги из внешних URL; Telegram использует
  производный `flag_emoji`.
- Админский порядок сквадов и локаций задаётся
  `PUT /api/admin/squads/order` и `PUT /api/admin/locations/order` с полным
  `expected_*`/новым списком; несовпадение ожидаемого порядка даёт `409`
  (`stale_squad_order`/`stale_location_order`), дубликаты — `422`
  (`invalid_squad_order`/`invalid_location_order`). Публичные тарифы получают
  `location_groups` в глобальном порядке, пустые сквады не показываются.
- QR-коды генерируются на сервере как монохромный PNG в стиле Soft Square:
  `qr.py` объединяет смежные модули в бесшовные скруглённые блоки, очищает
  центральную зону под логотип и использует только чёрный/белый цвет темы; без
  логотипа рисуется геометрический знак с первой буквой названия. Платёжные
  ответы содержат base64 PNG, публичный `GET /api/branding/qr` отдаёт сырой PNG
  с необязательным `theme=light|dark|auto`:
  без параметра или при `auto` запрос с действительным `X-Internal-Key` (бот)
  получает `light`, публичный — тему проекта (тема `auto` даёт `light`); явный
  `light`/`dark` переопределяет. Ответ с `Cache-Control: no-store` и
  `X-Content-Type-Options: nosniff`; полезная нагрузка не меняется. Для QR рекомендуется прозрачный монохромный логотип;
  непрозрачная плашка может отрисоваться силуэтом. В версиях 7–13 центральная
  зона может перекрывать выравнивающий узор; это принятое отступление, типовые
  ссылки проверены декодером.
- `client_max_body_size` host nginx должен оставаться выше этих лимитов (см.
  [пример nginx](../examples/nginx-backend.conf.example) и
  [деплой](../deployment-network.md#nginx-на-backend-сервере)).
