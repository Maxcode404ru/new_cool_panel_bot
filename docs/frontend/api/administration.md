# API администрирования

Маршруты, данные и ограничения административных proxy.

## Оглавление

- [Брендинг](#брендинг)
- [Идентичность пользователя в админ-панели](#идентичность-пользователя-в-админ-панели)
- [Статистика админ-панели](#статистика-админ-панели)
- [Антишеринг](#антишеринг)
- [Административные интеграции](#административные-интеграции)
- [Резервное копирование](#резервное-копирование)
- [Рекламные кампании](#рекламные-кампании)

## Брендинг

`GET/PATCH /api/cabinet/admin/settings/branding` читают и сохраняют бренд и
оформление; `POST .../branding/logo` принимает изображение, а
`POST .../branding/font` — WOFF2 до 2 МБ. Эти маршруты требуют админскую
сессию. PATCH принимает `name`, `logo_source_url`, `theme`, `background`,
`accent_color`, `accent_mid_color`, `accent_bright_color`, `font`; bytes
шрифта передаются только отдельным multipart-запросом. Неизвестные и
write-only поля не возвращаются.

Публичные маршруты: `GET /api/branding/logo?revision=...` (PNG),
`GET /api/branding/font?revision=...` (`font/woff2`) и
`GET /api/branding/favicon` (SVG-монограмма без логотипа). Логотип и шрифт
проверяют ревизию и тип содержимого; успешные ответы кэшируются как
`public, max-age=31536000, immutable`, потому что ревизия входит в URL.
`GET /api/branding/favicon` и `GET /api/branding/qr?data=...` отдают
`Cache-Control: no-store`; QR-ограничения и использование в кабинете описаны в
[API](../api.md#брендовый-qr).

Frontend читает бренд и оформление server-side; бот использует `name` в
приветствии и заголовках Stars, обновляя имя из API не реже раза в 60 секунд.
Аддитивные поля оформления и custom font требуют backend из
`BACKEND_SYNC.md`; со старым backend frontend использует значения по
умолчанию и не отправляет appearance PATCH. Требуемая версия backend — в
[матрице совместимости](../backend-compatibility.md#минимальные-версии-frontend).

При `429` с `captcha_required=true` или `403` с `detail=turnstile_required`
frontend сохраняет исходный ответ, показывает Turnstile и после успеха
повторяет исходный запрос не более одного раза. При отказе статус, JSON и
`Retry-After` остаются без изменений.

SSE-прокси уведомлений и административных потоков также преобразуют challenge
в обычный JSON-ответ с исходным статусом, поэтому отказ проверки не приводит к
необработанной ошибке Next.js и не ломает открытую страницу. После установки
clearance клиентское SSE-подключение повторяется с ограниченной задержкой и
подключается снова штатно.

Все SSE-прокси передают поток backend через общий relay. Если backend обрывает
поток посреди ответа (рестарт, сброс соединения), браузер получает штатное
завершение потока и EventSource переподключается; ошибка `failed to pipe
response` в логе Next.js не возникает. Закрытие вкладки прерывает upstream-
запрос к backend, а при остановке контейнера (SIGTERM) открытые потоки
завершаются сразу, поэтому остановка frontend не ждёт SIGKILL.

Страница проверки ждёт событие фактической загрузки Cloudflare `api.js`; это
исключает вызов Turnstile API через pre-load stub и не переводит приложение в
общий error boundary.

Окно проверки нельзя закрыть вручную. После успешной проверки frontend кратко
показывает зелёное «Проверка пройдена» и выполняет redirect/reload: для
страничного гейта используется исходный `return`-путь, для модального challenge
перезагружается текущий маршрут.

Отдельная страница `/turnstile` и модальный challenge используют общий
`AccessPerimeter` из экранов 403: базовую рамку и равномерно движущиеся
красные сегменты. Для карточек проверки используется его режим по внешней
границе без дублирующей CSS-рамки, а для полноэкранного 403 сохраняется
внутренний отступ. После успешной проверки показывается только зелёное
подтверждение без дополнительного статуса перед redirect/reload.

Настройка `telegram_mini_app_enabled` управляет только режимом `always` для
Telegram MiniApp. Вход через подписанный `init_data` получает контекст
`telegram_mini_app` в сессии; frontend передаёт его backend только через
server-side proxy. При выключенной настройке backend не выдаёт MiniApp
challenge для `always`, но challenge для сброса рейт-лимита остаётся обязательным
во всех включённых режимах.

## Идентичность пользователя в админ-панели

`GET /api/admin/users` и `GET /api/admin/users/{id}` возвращают nullable
`telegram_id`, а также `openid_display_name` и `openid_email`. Последние два
поля берутся из привязанного OpenID-профиля и могут быть `null`. Backend не
возвращает OAuth credentials или токены.

Оба ответа сохраняют `bot_blocked` как boolean; список и карточка показывают
метку только при `telegram_id != null && bot_blocked`, игнорируя устаревшее
`true` без ID. Бан имеет приоритет отображения. `GET /api/admin/users/summary`
возвращает backend-счётчик `bot_blocked`, не учитывающий пользователей с
`telegram_id=null`.

Frontend отображает данные в следующем порядке:

1. имя и фамилия Telegram-профиля, затем имя OpenID для заголовка пользователя;
2. в строке идентификатора отображается только `telegram_id`, если он есть;
3. если Telegram ID отсутствует — только подтверждённый email OpenID;
4. если нет значения для строки идентификатора — `—`.

После привязки Telegram тот же пользователь сохраняет ссылку по базе `id`, а
его Telegram ID автоматически становится приоритетным идентификатором.

## Статистика админ-панели

Заработок и недельный доход загружаются server-side из `/api/admin/stats/earnings`
и `/api/admin/stats/revenue/weekly`; правила — [статистика админ-панели](../admin-statistics.md).
Сводка нагрузки использует `/api/admin/stats/system`. Для диска frontend
ожидает необязательные `disk_used_bytes` и `disk_free_bytes` (занято и свободно
в байтах); старый backend их не возвращает, и интерфейс показывает `—`.
Поля и измерение диска сервера ожидают реализации в backend.

## Антишеринг

`GET /api/cabinet/admin/subscription-abuse?status_filter=&page=&page_size=`
требует админскую сессию и проксирует backend
`GET /api/admin/subscription-abuse`. Допустимые фильтры: `open`, `blocked`,
`blocked_until`, `reissued`, `dismissed`, `resolved`; без параметра backend
возвращает открытые оповещения от новых к старым. Frontend проверяет фильтр
(`422 invalid_abuse_status`), приводит `page` к значению не меньше `1`, а
`page_size` — к диапазону `1..100` (по умолчанию `20`). Ответ содержит
`items[]`, `total`, `page`, `page_size`; элемент — `id`, `user_id`,
`telegram_id`, `username`, `display_name`, `current_plan_name`, `ip_count`,
`device_limit`, `status`, `detected_at`, `notified_at`, `action`,
`resolved_at`.

Страница `/admin/security?section=anti-sharing` открывается с фильтром `open`
и показывает карточки-строки: пользователя, тариф, превышение `ip_count` над
`device_limit`, время обнаружения и уведомления, действие и дату закрытия.
Фильтр и страница хранятся в query (`status`, `page`); пагинация сохраняет
выбранный статус. Старые адреса `/admin/security/anti-sharing` и
`/admin/database/subscription-abuse` перенаправляют на новый маршрут с
сохранением этих параметров.

Действия выполняет `POST /api/cabinet/admin/subscription-abuse/{alert_id}/action`
с телом `{"action":"ban"|"ban_period"|"reissue"|"dismiss"}`;
`duration_days` обязателен только для `ban_period` и ограничен `1..3650`.
После успеха панель показывает возвращённые `status` и `action`, обновляет
список и сохраняет прежние фильтр и страницу. `ban`, `ban_period` и `reissue`
требуют подтверждения в браузере, `dismiss` выполняется сразу. Ошибки backend
сохраняют статус: `404 abuse_alert_not_found`, `409 abuse_alert_not_open`,
`422 invalid_ban_duration`, а также коды Remnawave и запрета блокировки
владельца. Локализованный текст дополняется номером `X-Error-Number`, если
backend его передал. Для этих маршрутов нужен backend `v2.4.0` или новее и
schema head `092`; см. [матрицу совместимости](../backend-compatibility.md).

## Административные интеграции

| Frontend proxy | Backend contract | Назначение |
|---|---|---|
| `GET/PATCH /api/cabinet/admin/settings/telegram` | `GET/PATCH /api/admin/settings/telegram` | Технический Telegram-бот |
| `GET/PATCH /api/cabinet/admin/settings/updates` | `GET/PATCH /api/admin/settings/updates` | Репозитории и GitHub token |
| `GET/PATCH /api/cabinet/admin/settings/payments` | `GET/PATCH /api/admin/settings/payments` | Базовый webhook URL и параметры проверки платежей |
| `GET/PATCH /api/cabinet/admin/settings/referral` | `GET/PATCH /api/admin/settings/referral` | Глобальные параметры партнёрской программы |
| `GET /api/cabinet/admin/payment-providers` | `GET /api/admin/payment-providers` | Heleket, Platega, Moxin, 2328pay, cisPay, Anore, RollyPay, Stars |
| `GET/PATCH /api/cabinet/admin/payment-providers/{provider}` | `GET/PATCH /api/admin/payment-providers/{provider}` | Настройки одного провайдера; `enabled` ожидается после backend-обновления |
| `PATCH /api/cabinet/admin/payment-methods/{id}` | `PATCH /api/admin/payment-methods/{id}` | Настройка способа оплаты |
| `DELETE /api/cabinet/admin/payment-methods/{id}` | `DELETE /api/admin/payment-methods/{method_id}` | Полное удаление метода и его опций; UI показывает действие при `delete_supported=true` |
| `POST /api/cabinet/admin/payment-methods` | `POST /api/admin/payment-methods` | Создание способа оплаты |
| `PATCH /api/cabinet/admin/payment-methods/order` | `PATCH /api/admin/payment-methods/order` | Атомарное сохранение полного порядка, включая выключенные методы |
| `GET/PATCH /api/cabinet/admin/remnawave/settings` | `GET/PATCH /api/admin/remnawave/settings` | URL, API key и Subscription Page |
| `GET /api/cabinet/admin/remnawave/subscription-pages` | `GET /api/admin/remnawave/subscription-pages` | Доступные страницы |
| `GET/PATCH /api/cabinet/admin/promo-offers/telegram-community` | `GET/PATCH /api/admin/promo-offers/telegram-community` | Настройка скидки Telegram-сообщества |
| `GET /api/cabinet/admin/auth-providers` | `GET /api/admin/auth-providers` | OpenID-провайдеры |
| `PATCH /api/cabinet/admin/auth-providers/{provider}` | `PATCH /api/admin/auth-providers/{provider}` | OpenID credentials и enabled |
| `GET/PATCH /api/cabinet/admin/users/{id}/referral-settings` | `GET/PATCH /api/admin/users/{user_id}/referral-settings` | Персональные referral overrides и effective-значения |

Провайдеры OAuth (`telegram`, `google`, `yandex`, `discord`, `github`)
настраиваются только в `auth_provider_settings`. `GET` возвращает `source`
`database` или `unconfigured`, write-only флаг secret и статус; `PATCH`
принимает `enabled`, `client_id`, `client_secret` и `confirm`. Frontend
показывает Telegram первым, даже если backend вернул другой порядок, и не
создаёт карточку провайдера, которого нет в ответе: на backend без поддержки
Telegram раздел остаётся прежним. Env-fallback и env-locked режим больше не
используются; требуется контракт `BACKEND-20261205-002`.

Приоритет метода задаётся позицией от `1` до числа всех настроенных методов,
включая выключенные. Числовое поле и стрелки перемещают строку с автоматическим
сдвигом соседних. Фронтенд отправляет полный `method_ids` в
`PATCH /api/admin/payment-methods/order`; backend атомарно перенумеровывает
приоритеты.

Фронтенд показывает полное удаление только для методов, чей ответ содержит
`delete_supported=true`. Старый backend без этого поля оставляет действие
скрытым до обновления. `DELETE /api/admin/payment-methods/{method_id}` удаляет
метод и его опции, но не историю завершённых платежей. Ответ
`404 payment_method_not_found` означает, что метод уже удалён: панель убирает
его из списка и показывает сообщение.

Поддерживаемые payment providers: `heleket`, `platega`, `moxin`, `2328pay`, `cispay`, `stars`. Создание и
редактирование поддерживают только канонические пары: `platega` —
`sbp`/`card_mir`/`crypto`, `moxin` — `sbp`/`crypto`, `2328pay` — `crypto`,
`cispay` — `sbp`/`card_mir`/`crypto`, `heleket` — `crypto`, `stars` — `stars`.
Подробное описание payload и write-only правил — в
[`admin-settings.md`](../admin-settings.md).

Значение `2328pay` передаётся backend без преобразования; прежний `pay2328`
backend с миграцией `085` не принимает
([контракт провайдера](../payment-providers.md#2328pay)).

Настройки провайдеров сгруппированы в frontend-боковом меню. Переключатель
провайдера зависит от boolean-поля `enabled` в ответе Admin API и отправляет
`PATCH /api/admin/payment-providers/{provider}` с `{ "enabled": boolean }`.
Backend в одной транзакции включает или выключает все методы провайдера; уже
выставленные счета, webhook-и и проверки завершаются обычным образом. Без поля
`enabled` (backend до `v1.10.0`) переключатель недоступен, остальные настройки
провайдера работают как прежде.

Для Heleket ключи `method.options` могут содержать сеть после двоеточия
(`USDT:TRC20`). Frontend группирует такие ключи по монете, показывает выбор
только между разными монетами и передаёт backend монету; сеть пользователь
выбирает на странице Heleket. `crypto_amount` в ответе Heleket может быть
`null`.

Настройки платежей и партнёрской программы возвращают актуальный snapshot
после PATCH. Для пользовательских referral overrides отсутствие поля сохраняет
текущее значение, а явный `null` возвращает наследование глобальной настройки.

## Резервное копирование

| Frontend proxy | Backend contract | Назначение |
|---|---|---|
| `GET/PATCH /api/cabinet/admin/backups/settings` | `GET/PATCH /api/admin/backups/settings` | Политика, Telegram target, PITR target и write-only пароль |
| `GET/POST /api/cabinet/admin/backups/storages` | `GET/POST /api/admin/backups/storages` | Список и создание S3-назначений |
| `PATCH/DELETE /api/cabinet/admin/backups/storages/{id}` | `PATCH/DELETE /api/admin/backups/storages/{storage_id}` | Изменение и удаление назначения |
| `POST /api/cabinet/admin/backups/storages/{id}/test` | `POST /api/admin/backups/storages/{storage_id}/test` | List-проверка чтения |
| `GET/POST /api/cabinet/admin/backups/jobs` | `GET/POST /api/admin/backups/jobs` | Список и ручной запуск задания |
| `GET /api/cabinet/admin/backups/jobs/{id}` | `GET /api/admin/backups/jobs/{job_id}` | Опрос статуса и доставок |
| `GET /api/cabinet/admin/backups/files` | `GET /api/admin/backups/files` | Локальные/S3-архивы и курсор |
| `GET/DELETE /api/cabinet/admin/backups/files/{filename}` | `GET/DELETE /api/admin/backups/files/{filename}` | Скачивание и удаление только из выбранного места |

Все маршруты требуют admin-сессию, фильтруют тело PATCH по разрешённым полям и
возвращают только allowlist ошибок. `storage_id` и `cursor` передаются из
query; имя файла проверяется до backend-запроса. Скачивание сохраняет
`Content-Disposition`, `application/octet-stream`, `Cache-Control: no-store` и
`X-Content-Type-Options: nosniff`. Полный UI-контракт, write-only правила,
PITR-ограничения и семантика `delivery_results` — в
[резервном копировании](../backups.md). Требуется backend `00595bc` (schema
`114`).

## Рекламные кампании

| Frontend proxy | Backend contract | Назначение |
|---|---|---|
| `GET/POST /api/cabinet/admin/campaigns` | `GET/POST /api/admin/campaigns` | Список, создание кампании с неизменяемой меткой и типизированными бонусами |
| `GET /api/cabinet/admin/campaigns/capabilities` | `GET /api/admin/campaigns/capabilities` | Feature gate `{ feature_version: 1 }` для новых операций |
| `PATCH/DELETE /api/cabinet/admin/campaigns/{id}` | `PATCH/DELETE /api/admin/campaigns/{campaign_id}` | Изменение названия/бонусов и удаление кампании |
| `GET /api/cabinet/admin/campaigns/{id}/statistics` | `GET /api/admin/campaigns/{campaign_id}/statistics` | Сводные метрики, разбивки и временной ряд |
| `GET /api/cabinet/admin/campaigns/{id}/users` | `GET /api/admin/campaigns/{campaign_id}/users` | Постраничный список привлечённых пользователей |

Создание принимает `name`, `label` и `bonuses[]`. Бонусы могут сочетаться,
кроме взаимоисключающего `none`: `balance`, `plan` (дни или период),
`privilege`, `discount` и `cashback` (процент или фиксированная сумма и
минимум первого пополнения). Изменение принимает только `name` и `bonuses`;
метка не редактируется. Фронтенд скрывает create/edit/statistics до появления
capability версии 1, но оставляет доступным удаление старых кампаний.

Маршрут сайта `/c/{label}` сохраняет валидную метку в HttpOnly-cookie на сутки
и отправляет посетителя на вход. Cookie передаётся в backend как
`campaign_label`: query-параметром при старте Telegram/OpenID-входа и создании
login-code, в JSON-теле для Telegram Mini App. После выдачи сессии cookie
очищается. Кампания привязывается только при создании нового
пользователя; бот принимает метку через `?start=<label>` и передаёт её в
`POST /api/internal/bot/terms/accept`.

Статистика показывает пожизненные регистрации, внешний доход, покупателей
тарифа, конверсию и среднюю успешную внешнюю оплату. Выбор периода влияет
только на график: регистрации и успешные пополнения баланса; диапазон `today`
означает последние 24 часа. Ответ статистики содержит поля метрик на верхнем
уровне, `campaign: { id, name, label, bonus_types }`, массив
`registration_methods` с `registration_count`, массив `top_payment_methods` с
`payment_provider`, nullable `payment_method`, канонический
`payment_method_display`, `payment_count` и `revenue_rub`, а также объект
`chart`. Список пользователей по умолчанию выдаёт 10 записей.
