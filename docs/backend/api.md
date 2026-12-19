# API

Каталог HTTP API backend: маршруты, авторизация и основные контракты.
Правила API и сообщений — в [дизайн-системе](design-system/README.md).

## Оглавление

- [Группы маршрутов](#группы-маршрутов)
- [Регистрация с кампанией](#регистрация-с-кампанией)
- [Онбординг и настройки бота](#онбординг-и-настройки-бота)
- [Публичный бренд проекта](#публичный-бренд-проекта)
- [Кабинет и тарифы](#кабинет-и-тарифы)
- [Статус скидки в quote оформления](#статус-скидки-в-quote-оформления)
- [Поддержка](#поддержка)
- [Изображения в обращениях](#изображения-в-обращениях)
- [Cloudflare Turnstile](#cloudflare-turnstile)
- [Пользователи в админ-панели](#пользователи-в-админ-панели)
- [Сотрудники и роли](#сотрудники-и-роли)
- [Абьюз подписок](#абьюз-подписок)
- [Скидка за подписку на сообщество Telegram](#скидка-за-подписку-на-сообщество-telegram)
- [Кампании](#кампании)
- [Подробные контракты](#подробные-контракты)

## Группы маршрутов

API начинается с `/api`; префикс `/api/v1` не используется. OpenAPI, Swagger и
ReDoc отключены. Контракт: `services/backend/tests/route_contract.json`; проверка: `services/backend/tests/test_route_contract.py`.

| Префикс | Потребитель | Авторизация |
|---|---|---|
| `/api/auth/*` | Кабинет, Mini App | Публичный (Telegram и внешняя авторизация) |
| `/api/me/*` | Кабинет пользователя | Bearer JWT сессии |
| `/api/plans` | Кабинет, бот | `X-Internal-Key` или сессия кабинета; `locations` и `location_groups` входят в обычный ответ, иконки тарифа — только сессия |
| `/api/information/*` | Кабинет | Публичный: документы, FAQ, новости, медиа, видимость разделов |
| `/api/branding*` | Кабинет, бот | Публичное чтение названия, оформления, ссылок поддержки и новостей, HTTPS-origin frontend, PNG-логотипа и WOFF2-шрифта |
| `/api/flags`, `/api/flags/{code}.svg` | Кабинет, бот, публичный сайт | Публичный SVG-каталог флагов по ISO-коду |
| `/api/payment-methods` | Публичный сайт, кабинет | Публичный список включённых способов оплаты для сайта |
| `/api/exchange-rate` | Кабинет, бот | `X-Internal-Key` или сессия кабинета |
| `/api/admin/*` | Админ-панель: [статистика](admin-statistics.md), [резервирование](admin-settings.md#резервное-копирование), [сотрудники и роли](staff-roles.md) | Bearer JWT владельца или сотрудника с правом на действие |
| `/api/users/*`, `/api/payments/*`, `/api/referral/*`, `/api/promo/*` | Бот | `X-Internal-Key` |
| `/api/internal/*` | Бот | `X-Internal-Key`: подтверждение кода входа, способы оплаты, проверки сообщества, [настройки и онбординг бота](#онбординг-и-настройки-бота) |
| `/api/system/*` | Бот, frontend, sidecar | `X-Internal-Key` (heartbeat, version, errors, status); `X-PITR-Config-Key` для `pitr-config` |
| `/api/security/turnstile/*` | Кабинет | Публичная конфигурация, challenge и проверка Turnstile |
| `/api/maintenance`, `/api/version` | Клиенты | Публичный статус обслуживания и версия |
| `/api/health/live`, `/api/health/ready` | Docker, балансировщик | Публичный; readiness до первого heartbeat бота отвечает `503 bot_heartbeat_pending` |
| `/api/health/dependencies` | Мониторинг | Публичный probe Remnawave и внешних зависимостей |
| Webhook-пути (`/api/heleket`, `/api/platega`, `/api/moxin`, `/api/2328pay`, `/api/cispay`, `/api/anore`, `/api/rollypay` по умолчанию) | Платёжные провайдеры | Подпись или заголовки провайдера |

## Регистрация с кампанией

В запросах регистрации можно передавать необязательную `campaign_label`:
в query `GET /api/auth/telegram/login`, `GET /api/auth/{provider}/login` и
`POST /api/auth/telegram/login-code`, в JSON `POST /api/auth/telegram/webapp`
и `POST /api/users`. Backend применяет её только при создании нового аккаунта;
подробности и схема бонусов описаны в [документации кампаний](campaigns.md).

## Онбординг и настройки бота

Внутренние endpoints под `/api/internal/bot` требуют `X-Internal-Key` и
обслуживают строгий контракт бота: бот не создаёт пользователя до согласия с
условиями и читает настройки времени выполнения только из backend.

`GET /api/internal/bot/settings` возвращает ровно два поля:
`stars_min_amount` (1–10000) и `heartbeat_interval_seconds` (5–300). Значения
хранятся в админ-панели (`GET/PATCH /api/admin/settings/bot`,
[административные настройки](admin-settings.md#бот)); интервал heartbeat
совпадает с окном контроля «бот недоступен после трёх пропущенных
интервалов». Отсутствующая строка настроек даёт значения по умолчанию: `1` и
интервал из переменной окружения. Бот обновляет настройки каждые 60 секунд и
сохраняет последнее валидное значение при сбое refresh.

`GET /api/internal/bot/terms/{telegram_id}` возвращает
`{"user_exists": bool, "terms_accepted": bool, "language_code": string | null}`
и никогда не создаёт пользователя — бот показывает экран согласия до
регистрации, включая случай пустого каталога документов.

`POST /api/internal/bot/terms/accept` принимает `telegram_id`, необязательные
`username`, `first_name`, `last_name`, `language_code`, `referral_code_used`
и `campaign_label`. За один запрос backend находит или создаёт пользователя
по правилам `get_or_create_user` (генерация реферального кода, обновление
бана, атрибуция кампании для новых аккаунтов), привязывает реферала через
`try_bind_referral`, записывает `terms_accepted_at` и язык с флагом выбора и
возвращает обычное представление `UserRead`. Для нового аккаунта
`terms_accepted_at` фиксируется в той же транзакции создания, поэтому строка
пользователя не может появиться без принятых условий. Повторный вызов
идемпотентен; заблокированный пользователь возвращается с `is_banned=true`, а
не отклоняется. Существующие `POST /api/users` и
`POST /api/users/{telegram_id}/accept-terms` сохраняют прежнюю семантику.

`GET /api/version` дополнительно возвращает массив `contracts`; маркер
`bot-runtime-v1` идентифицирует минимальный release backend с этим контрактом
(настройки бота, атомарное принятие условий, всегда читаемые документы
`terms`/`privacy` — независимо от видимости раздела `documents`, включая
пустые тела; `GET /api/branding` отдаёт `public_origin` для абсолютных ссылок).

## Публичный бренд проекта

`GET /api/branding` без авторизации возвращает `name`, `logo_url`,
`logo_revision`, `public_origin`, nullable `support_url`/`news_channel_url` и
аддитивные поля оформления: `theme` (`auto`, `light`, `dark`), `background`
(`off`, `starfield`, `constellation`), `accent_color`, `accent_mid_color`,
`accent_bright_color` (строчные `#rrggbb`), `font` (`geist-sans`, `geist-mono`,
`geist-pixel`, `custom`), `custom_font_url` и `custom_font_revision`. Без
пользовательского логотипа `logo_url` и `logo_revision` равны `null` (frontend
использует прежний CDN-логотип), а если логотип задан — `/api/branding/logo?revision=<номер>`.
`custom_font_url` равен `/api/branding/font?revision=<номер>` только при
`font=custom` и сохранённом шрифте; иначе поле `null`. `custom_font_revision`
положителен, пока сохранены байты шрифта. Значения по умолчанию: `auto`,
`off`, `#7f1d1d`, `#670000`, `#dc2626`, `geist-sans`; название по умолчанию —
`VPN PROJECT`. `support_url` и `news_channel_url` — необязательные ссылки на
Telegram-поддержку и новостной канал: только абсолютный `https://` URL с хостом
`t.me` или `telegram.me`, без credentials, порта и fragment, с непустым путём.
`PATCH` отклоняет неверное значение с `422 invalid_brand_support_url` или
`invalid_brand_news_url`; публичное чтение возвращает `null`, пока ссылка не
задана. `public_origin` — первый корректный HTTPS-origin из
`ALLOWED_ORIGINS` без credentials, path, query или fragment; если такого
origin нет, поле равно `null`. Поле нужно bot для ссылок на кабинет; старый
bot продолжает использовать `WEB_APP_URL`.

`GET /api/branding/logo?revision=<номер>` отдаёт PNG только при совпадении с
текущей ревизией; отсутствующий логотип и устаревший номер возвращают `404`
`brand_logo_not_found`. Ответ PNG имеет `Cache-Control: no-store` и
`X-Content-Type-Options: nosniff`. Логотипы загружаются администратором и
хранятся в PostgreSQL; публичный запрос никогда не обращается к исходному URL.
Поля админ-панели, ограничения и ошибки описаны в
[административных настройках](admin-settings.md#бренд-проекта).

`GET /api/branding/font?revision=<номер>` отдаёт точные байты сохранённого
WOFF2 с `Content-Type: font/woff2`, `Cache-Control: no-store` и
`X-Content-Type-Options: nosniff`; несовпавшая ревизия возвращает `404`
`brand_font_not_found`. Шрифт загружается администратором отдельным
multipart-запросом и хранится в PostgreSQL.

`GET /api/branding/qr?data=<текст>&theme=light|dark|auto` без авторизации отдаёт
PNG с монохромным QR в стиле Soft Square: бесшовные блоки и зоны поиска,
`light` — чёрные на белом, `dark` — белые на чёрном. `theme` необязателен:
бот с ключом получает светлый, публичный — тему проекта; `auto` равносилен
отсутствию, `light`/`dark` переопределяют, тема проекта `auto` даёт светлый.
Центральная зона под логотип очищена от модулей и не пересекает зоны поиска и
синхронизации; логотип монохромный. `data` обязателен, 1–2048 символов; пустое
значение, превышение и неизвестная тема — `422`; ответ `no-store`, `nosniff`; данные платёжных QR не меняются.

## Кабинет и тарифы

Каталог `GET /api/plans`: локализованные названия (`display_name`), процент
применённой скидки (`discount_percent`), иконки и локации по сквадам — в
[каталоге тарифов](plan-catalog.md). Внутренний запрос бота может передать
`telegram_id`, чтобы получить персональные цены; запрос без него сохраняет
базовые цены. Название текущего тарифа `current_plan_display_name` в `/api/me`,
`/api/me/subscription` и `/api/users/*` описано там же.

Frontend-запросы `GET /api/plans` и чтение иконок тарифов/локаций учитываются в
`cabinet_read` по пользователю; bot `GET /api/plans` остаётся в `public` по IP.

`GET /api/me/balance/payment-methods` остаётся публичным; его стабильный
alias `GET /api/payment-methods` отдаёт идентичный список включённых
`site`/`both` методов в порядке `priority` без сессии (rate limit `public`);
пустой список допустим, отключённые и bot-only методы не возвращаются.

Чтения страницы баланса `GET /api/me/balance/history` и
`GET /api/me/balance/payment-methods`, а также
`GET /api/me/payments/{payment_uuid}` и
`POST /api/me/payments/{payment_uuid}/check` учитываются в `cabinet_read`
(только канонический UUID; другие значения попадают в `payments`).
Проверка платежа дополнительно ограничена cooldown для конкретного платежа.
`GET /api/me/promo/telegram-community` загружается страницами баланса и
подписки, поэтому тоже учитывается в `cabinet_read`; активация промокодов и
другие запросы `/api/me/promo/*` остаются в `promotions`. Группа
`payments` (10 запросов в час и запас 3 на пользователя) ограничивает только
создание платежей и покупки: `POST /api/me/balance/topup/*` и `/api/payments/*`.

### Фотография профиля Telegram

`GET /api/me` возвращает необязательное nullable `photo_url` — публичную
ссылку на фотографию профиля Telegram вида `https://t.me/i/userpic/...`, либо
`null`, если фото нет или у аккаунта нет Telegram-идентичности. Источники —
claim `picture` Telegram OIDC и поле `photo_url` объекта `user` из MiniApp
`initData`; каждые успешные вход через OIDC и MiniApp-аутентификация
перезаписывают значение, включая установку `null`, когда Telegram сообщает об
отсутствии фото. Другие способы входа (код входа, внутренние вызовы бота) фото
не меняют, как и привязка через `mode=link`. Значение хранится в
`users.photo_url` ([база данных](database.md#текущая-head)); URL длиннее 512
символов не сохраняется и читается как `null`. Frontend отрисовывает только
`https://`-ссылки с fallback на заглавную букву имени. Ссылка
`https://t.me/i/userpic/...` отвечает `302` на `https://cdnN.telesco.pe/...`;
потребитель, ограничивающий загрузку изображений через CSP, должен разрешать
оба хоста (`https://t.me` и `https://*.telesco.pe`), иначе браузер блокирует
конечный адрес и показывает fallback.

### Сброс трафика по дате оформления

`GET /api/me`, `GET /api/me/subscription`, карточка пользователя в админ-панели
и ответы бота со схемой `UserRead` содержат необязательные
`traffic_reset_mode` и `traffic_reset_at`:

- `global_monthly` — трафик сбрасывается по календарному месяцу Remnawave
  (`MONTH`); `traffic_reset_at` — начало следующего месяца UTC;
- `billing_cycle_monthly` — трафик сбрасывается в тот же день месяца, что и
  первое успешное оформление тарифа. Дата хранится в
  `users.traffic_reset_anchor_at`; для 29–31 числа используется последний день
  короткого месяца (31 января → 28/29 февраля). Панель получает стратегию
  `NO_RESET`, а сброс выполняет scheduler раз в час; `traffic_reset_at` —
  ближайшая дата сброса по UTC;
- `null` — у пользователя нет тарифа или для тарифа не задан режим сброса.

Якорь устанавливается при первой покупке, смене тарифа и продлении после
истечения подписки. Обычное продление активной подписки сохраняет прежнюю дату.
Поле `traffic_reset_at` показывает плановую дату, а не подтверждение того, что
сброс уже выполнен; фактическое время может сдвинуться на время ближайшего
часового запуска scheduler. Поля аддитивные: старые клиенты могут их не читать.

### Приостановленные подарки и заморозка

`GET /api/me`, `GET /api/me/subscription` и `UserRead` бота содержат nullable
`gift_hold_status`: `null` — удерживаемых подарков нет, `personal_period` —
сначала идёт собственный оплаченный период получателя, а подарочный
приостановлен из-за отрицательного баланса покупателя, `gift_paused` —
доступный срок закончился и подарочные дни ждут выхода баланса покупателя в
`>= 0`. Поле не раскрывает покупателя и его баланс. Одновременно доступны
`subscription_frozen_at` и `subscription_frozen_seconds` для собственной
заморозки из-за отрицательного баланса самого пользователя. Подробности
переходов — в [спорах и возвратах](payment-disputes.md#заморозка-подписки).

### Сверка платежей и доставки подписки

Администратор проверяет неопределённые операции через
`GET /api/admin/invoice-reconciliations` (счета в `creating`/`reconciliation`,
споры и подписанные уведомления), `/callbacks`, `/gifts`, `/stars-receipts`.
`POST /api/admin/invoice-reconciliations/{payment_id}/resolve` принимает
`{"action":"mark_failed"|"requeue","confirmed_remote_state":true}` только для
счёта в `creating`: `mark_failed` освобождает подтверждённый оператором
резерв, `requeue` заново ставит проверку. Для Platega, Moxin и Anore без
сохранённого `external_id` `requeue` отвечает `409
payment_requeue_requires_external_id`; для Heleket/cisPay/2328 используется
поиск по `order_id`.

Неопределённая доставка подписки в Remnawave видна через
`GET /api/admin/invoice-reconciliations/subscription-deliveries`; ответ
содержит исходный снимок, ожидающее последнее состояние и отметки отправки.
`POST /api/admin/invoice-reconciliations/subscription-deliveries/{id}/resolve`
принимает `{"action":"complete"|"retry"|"fail","confirmed_remote_state":true}`
и для `complete` при наличии ожидающего снимка дополнительно требует
`confirmed_pending_state: true`: `complete` закрывает сверку без отправки,
`retry` отправляет последний ожидающий снимок (или исходный, если ожидающего
нет) с его baseline фоновым checker'ом, `fail` откатывает baseline и
закрывает намерение, только если ожидающего снимка нет и локальное состояние
не изменилось после отказа. При push-снимке `retry`/`complete` всегда ищет удалённый профиль по
детерминированному имени `ttx<user_id>` (даже если локальный
`remnawave_numeric_id` уже задан и мог устареть) и сохраняет подтверждённые
идентификаторы перед продолжением; `complete` без найденного профиля отвечает
`409 remnawave_profile_missing`. Конфликт
локального состояния с baseline возвращает `409
subscription_delivery_baseline_conflict`. Все действия требуют явного
подтверждения проверки удалённого состояния.

### История баланса

`GET /api/me/balance/history` объединяет платежи пользователя и зачисления на
баланс: реферальный кешбэк, бонусы (в том числе бонус приглашённого) и
положительные ручные корректировки администратора. Сортировка — по `created_at`
от новых к старым с детерминированным порядком при равном времени; `total` и
страницы считаются по общему списку. Каждая строка содержит постоянный `uuid`.
Комментарий администратора не возвращается. Chargeback — `refunded` с
отрицательной `amount` ([возвраты](payment-disputes.md)).

`history_source`: `balance` (оплата с баланса), `promo` (промокод на пополнение),
`cashback`, `bonus`, `support` (начисление администратором), `referral_reward`
(старые строки, где кешбэк и бонус записаны вместе) или `null` для оплаты
через платёжную систему. Для строк подписки добавляются `plan_id` и
`plan_icon_revision`.

`payment_id` заполняется только для платежей через платёжную систему (Heleket,
Platega, Moxin, 2328 Pay, cisPay, Anore, RollyPay, Telegram Stars); у внутренних операций `payment_id` и
`payment_url` равны `null`. То же правило действует для `payment_id` и
`provider_payment_url` в административной истории; подробности фильтров и
корректировок — в [документации платежей](payments.md#баланс-пользователя-в-админ-панели).
Для строк с `payment_id` поле `uuid` совпадает с UUID страницы статуса платежа.

### Период продления

`GET /api/me/subscription` считает `renewal_price`, `renewal_plan_price`,
`renewal_device_addon_price` и `renewal_duration_days` по периоду продления
текущего тарифа. Тот же период списывает автоплатёж. Период выбирается так:

1. сохранённый `current_plan_period_id`, если он принадлежит текущему тарифу;
2. период последней завершённой оплаты подписки на текущий тариф;
3. самый короткий период тарифа, не меньше оставшихся дней подписки; если
   остаток больше всех периодов — самый длинный. Например, при остатке 300 дней
   и периодах 30/180/360 выбирается 360, при остатке 100 — 180, при остатке
   меньше 30 — 30.

Для тарифа не типа `periodic` или без периодов поля равны `null`. Оплата
подписки сохраняет свой период в `current_plan_period_id`; выдача
администратором (`subscription/create`) сохраняет выбранный период; смена
тарифа (`subscription/change-plan` и массовое действие) оставляет текущий
период, если он принадлежит новому тарифу, иначе выбирает его по правилу 3.
Для тарифов, выданных без периода (промокод, кампания, сообщество, миграция),
тик автоплатежа сохраняет период по правилу 3 в течение интервала проверки
(по умолчанию 15 минут), поэтому остаток дней берётся на момент выдачи, а не
перед списанием. `current_plan_period_id` в ответе — сохранённое значение.

### Статус скидки в quote оформления

Авторизованный `POST /api/me/subscription/quote` возвращает `discount_percent`
и `discount_amount` вместе с разбивкой стоимости. Процент — наибольшая
эффективная скидка среди промокода, привилегии, подписки на Telegram-сообщество
и кампании для выбранного тарифа и периода; скидки не складываются.
`discount_amount` равен разнице между полной ценой периода и `plan_price` и
относится только к тарифу. Дополнительные устройства, автопродление устройств
и доплата при смене тарифа в экономию не входят. Если скидки нет, ответ содержит
`discount_percent: null` и `discount_amount: "0.00"`. Значения рассчитаны
backend даже для тарифов, скрытых из публичного каталога.

Поля доступны в quote кабинета и бота; подарки добавляют `is_gift` и
`device_addon_quantity` — см. [подарки](gifts.md).

### Снятие тарифа администратором

`POST /api/admin/users/{user_id}/subscription/disable` убирает у профиля
Remnawave все сквады и ставит срок окончания через 1 минуту. Настройки сквадов
тарифа не меняются. Пользователь сразу видит отсутствие тарифа
(`subscription_status=inactive`, без срока и дополнительных устройств), а
следующая покупка начинается с момента оплаты. Ответ — `AdminUserCard`. Если
панель недоступна, возвращается `502`, локальное состояние не меняется. Так же
работает массовое действие `remove_plan`. Удаление самого тарифа
`DELETE /api/admin/plans/{plan_id}` отключено и возвращает
`409 plan_deletion_disabled`: тариф можно редактировать и выключать, сохраняя
подписчиков и купленные подарки.

### Снятие тарифа после 30 дней без подписки

Планировщик раз в час проверяет пользователей с заполненным
`current_plan_name`, а также ранее очищенные профили без тарифа; у профиля
Remnawave `expireAt` должен закончиться 30 и более дней назад. Для профилей без панели и заблокированных миграцией
используется синхронизированная локальная дата. В Remnawave профиль
переводится в `DISABLED` без сквадов: `ACTIVE` — PATCH, `EXPIRED`/`LIMITED` —
disable-action; при ограниченном праве ключа — переход `ACTIVE -> DISABLED`.
Локально очищаются `current_plan_name`, `current_plan_period_id`, дополнительные
устройства и якорь сброса трафика; `subscription_status=expired`, дата окончания
сохраняется. Для уже очищенных профилей без тарифа статус — `inactive`, дата сбрасывается.
`GET /api/me/subscription` после этого возвращает `current_plan_name=null`,
поэтому следующая оплата — покупка нового тарифа. Архивный тариф можно
продлить только 30 дней после окончания; в этом окне он дополнительно
возвращается владельцу в авторизованном `GET /api/plans`, а ровно через 30
дней исчезает из каталога, quote, оплаты и autopay. Затем доступны
общедоступные и привилегированные тарифы. Если панель недоступна, срок не читается или
профиля нет, тариф остаётся (без профиля очищается только локальное
состояние после 30 дней). Пользователи с приостановленными подарочными сегментами и с незавершённой
доставкой в панель не очищаются. После продления тариф и сквады восстанавливаются; при сбое
задача повторяет попытку в следующем запуске. Изменения в панели выполняются
под сериализацией с общей доставкой подписки, поэтому поздний ответ не
перезаписывает новое состояние.

### Блокировка в Remnawave

Блокировка пользователя (`POST /api/admin/users/{id}/ban` и внутренние
`/users/{telegram_id}/ban`) ставит профилю Remnawave `DISABLED` и убирает все
сквады. Тариф при этом остаётся действующим до `subscription_expires_at`,
но напоминания и другие пользовательские уведомления не отправляются.
Основная синхронизация Remnawave повторно снимает статус и сквады, если они
появились; через 30 дней после окончания тарифа задача неактивности снимает
его; пользователь остаётся `DISABLED` до разблокировки (`ACTIVE` и сквады текущего тарифа возвращаются, без тарифа не меняются).

### Публичные документы

`GET /api/information/documents?lang=ru|en` возвращает `slug`, локализованное
`name` и обязательный абсолютный `url` для каждого документа. Ссылку нужно
использовать как есть: она ведёт на каноническую публичную страницу frontend
`/information?tab=documents&document=<slug>` и уже содержит необходимые query
параметры. Origin берётся из первой корректной HTTP(S)-записи
`ALLOWED_ORIGINS`; внутренний адрес backend в ответ не подставляется.

Для запросов bot/frontend используется `X-Internal-Key` или пользовательская
JWT-сессия в зависимости от endpoint. Секреты в ответах отсутствуют.

В production frontend может вызывать backend server-to-server. В этом случае
frontend proxy обязан передавать исходный адрес пользователя в
`X-Forwarded-For`/`X-Real-IP`, а backend принимает эти значения только от
сетей, перечисленных в `TRUSTED_PROXY_NETWORKS`.
Если запрос frontend проходит через Cloudflare, backend дополнительно проверяет
`CF-Connecting-IP` только при `CLOUDFLARE_PROXY_ENABLED=true`; этот заголовок
идентифицирует frontend peer, а не конечного пользователя.

## Поддержка

`GET /api/admin/support/pending-count` (администратор) возвращает
`{"pending_count": n}` — число открытых тикетов, последнее сообщение в которых
отправил пользователь. Endpoint используется для отметки на кнопке «Тикеты»
в админ-панели и не загружает сообщения и изображения.

Открытый тикет автоматически закрывается через 72 часа после последнего
сообщения сотрудника, если пользователь после него не ответил. Закрытие
выполняет часовая задача `ticket_autoclose`; в `closed_by` записывается `auto`,
в `closed_at` — время закрытия. Тикеты, где последнее сообщение оставил
пользователь, этим правилом не закрываются.

## Изображения в обращениях

`POST /api/me/support/tickets/{id}/messages` и
`POST /api/admin/support/tickets/{id}/messages` принимают multipart: `text`,
прежнее поле `image` и повторяемое поле `images`. Всего в одном сообщении не
больше 10 изображений, иначе HTTP 400 `too_many_images` до чтения файлов.
Каждое изображение ограничено `TICKET_IMAGE_MAX_MB` и перекодируется; лимитов
на обращение и на число обращений нет.

Сообщение в списке, деталях и SSE `ticket_message` содержит `has_image` и
`image_ids` в порядке загрузки. Байты отдаёт
`.../messages/{message_id}/images/{image_id}`; прежний
`.../messages/{message_id}/image` отдаёт первое изображение. Списки и детали
байты не загружают.

Общий размер запроса ограничивает proxy (`client_max_body_size`): десять
изображений по 10 МБ проходят, только если лимит proxy это допускает.
[Эталонный nginx](examples/nginx-backend.conf.example) задаёт маршрутам
сообщений поддержки `110m`; frontend проксирует их с тем же лимитом.

## Cloudflare Turnstile

Публичный `GET /api/security/turnstile/config` возвращает только `enabled`,
`mode`, `scope`, `site_key` и `telegram_mini_app_enabled`. При неполной или
выключенной конфигурации `enabled=false`, а Secret Key не раскрывается.

`telegram_mini_app_enabled=false` оставляет Telegram Mini App доступным без
предварительного `403` challenge при режиме `always`. Если запрос Mini App
упирается в обычный rate-limit, ответ `429` всё равно содержит captcha challenge.
При значении `true` к Mini App применяются обычные правила `mode` и `scope`.

`POST /api/auth/telegram/webapp` сначала проверяет явное согласие
`terms_accepted: true`, затем подписанный Telegram `init_data`, а после этого
возвращает обычный `SessionResponse`. В JWT этой сессии
добавляется подписанный claim `client_context=telegram_mini_app`; остальные
способы авторизации этот claim не получают. Поэтому endpoint не блокируется
предварительным `always` challenge, но сохраняет свой обычный rate-limit и
контракт ошибок.

После авторизации frontend proxy передаёт backend заголовок
`X-Twentur-Client-Context: telegram_mini_app` только для сессии с этим
подписанным claim. Backend принимает такой контекст только от доверенного
frontend/proxy источника; отсутствие заголовка, другое значение или обычный
браузерный JWT считаются браузерным контекстом.

`POST /api/security/turnstile/challenge` выдаёт подписанный challenge для
frontend UI. `POST /api/security/turnstile/verify` принимает:

```json
{
  "token": "cloudflare-token",
  "challenge": "signed-challenge"
}
```

Backend самостоятельно вызывает Cloudflare Siteverify, проверяет action
`ttxvpn` и hostname из `ALLOWED_ORIGINS`. При режиме `on_rate_limit` успешная
проверка очищает только buckets запроса, который получил `429`. При режиме
`always` дополнительно возвращается короткоживущий `clearance`, срок которого
равен `cooldown_minutes`.

Если rate-limit требует капчу, ответ `429` сохраняет `Retry-After` и содержит
`captcha_required=true` и `captcha_challenge`. При отсутствии clearance режим
`always` возвращает `403` с теми же полями.

Endpoints challenge и verify имеют отдельные технические ограничения по IP и
не блокируются уже сработавшим основным rate-limit. Внутренние bot-запросы не
проходят Turnstile.

## Пользователи в админ-панели

`GET /api/admin/users` возвращает пагинированный список пользователей с
`items`, `total`, `page` и `page_size`. Поле `telegram_id` может быть `null` у
профиля, созданного только через OpenID-провайдера. Каждый элемент списка также
содержит `openid_display_name` и `openid_email`; оба поля могут быть `null`.
Они показывают выбранные backend имя и email связанного OpenID-профиля без
раскрытия OAuth-токенов. Те же поля возвращаются в `GET /api/admin/users/{id}`
и во всех ответах изменения пользователя, использующих карточку пользователя.
Поиск по списку учитывает также отображаемое имя OpenID-профиля.
Без `telegram_id` список и карточка возвращают `bot_blocked=false`, счётчик `GET /api/admin/users/summary` такие профили не учитывает.

## Абьюз подписок

Задача `subscription_abuse` запускается каждый час. Она обновляет снимок
активных IP-адресов из Remnawave (если включено
`ABUSE_REFRESH_IP_CACHE`) и считает уникальные IP каждого активного
пользователя за последние `ABUSE_IP_WINDOW_MINUTES` минут. Если число
уникальных IP строго больше действующего лимита устройств пользователя,
создаётся одно открытое оповещение; повторные проверки обновляют в нём
`ip_count`, но не отправляют повторное уведомление. Когда число IP возвращается
в лимит, открытое оповещение переходит в `resolved`.

Уведомление `subscription_abuse` уходит в основной чат уведомлений
(`notification_chat`) техническим ботом; личный чат владельца не используется.
Действия «Заблокировать», «Бан на 7 дней», «Бан на 30 дней», «Перевыпустить
подписку» и «Игнорировать» выполняются в админ-панели: «Безопасность» →
«Антишеринг». Текст и маршрутизация — в [Telegram-ботах](telegram-bots.md) и
[дизайн-системе сообщений](design-system/telegram-messages.md).

`GET /api/admin/subscription-abuse` возвращает `items`, `total`, `page` и
`page_size` с фильтром `status_filter` (`open`, `blocked`, `blocked_until`,
`reissued`, `dismissed`, `resolved`) и сортировкой от новых к старым.
Элемент содержит `id`, `user_id`, `telegram_id`, `username`, `display_name`,
`current_plan_name`, `ip_count`, `device_limit`, `status`, `detected_at`,
`notified_at`, `action` и `resolved_at`.

`POST /api/admin/subscription-abuse/{alert_id}/action` принимает `action`
(`ban`, `ban_period`, `reissue`, `dismiss`) и необязательный `duration_days`
(1–3650, только для `ban_period`). Действия:

- `ban` — полная блокировка аккаунта и профиля Remnawave;
- `ban_period` — блокировка до указанной даты; по истечении срока аккаунт
  разблокируется штатной проверкой бана;
- `reissue` — перевыпуск ссылки подписки в Remnawave и очистка локального
  IP-снимка пользователя;
- `dismiss` — закрыть оповещение без изменения аккаунта.

Повторное действие по уже закрытому оповещению возвращает `409`
`abuse_alert_not_open`; неизвестное оповещение — `404`
`abuse_alert_not_found`; недопустимый срок — `422` `invalid_ban_duration`.
Бот вызывает тот же сценарий через
`POST /api/users/abuse/{alert_id}/action` с `X-Internal-Key`; запрос обязан
содержать `actor_telegram_id` администратора и отклоняется с `403`, если ID не
входит в `OWNER_ID`.

## Скидка за подписку на сообщество Telegram

Административная настройка, пользовательская проверка, внутренние endpoints
бота и связанные изменения quote/Stars описаны в
[контракте скидки сообщества](community-discounts.md).

## Кампании

Кампании настраиваются через `/api/admin/campaigns`; capabilities, типы бонусов,
правила атрибуции и статистика описаны в [документации кампаний](campaigns.md).
Постраничные пользователи кампании используют `{ items, page, page_size, total,
total_pages }`. Ссылка кампании для бота — `https://t.me/<bot>?start=<label>`
без префикса `c_`; метка не может совпадать с реферальным кодом (без учёта
регистра), иначе `POST /api/admin/campaigns` отвечает `409
campaign_label_conflict`.

`GET /api/me/notifications` и SSE `GET /api/me/notifications/stream` включают
nullable `message`. `gift_purchased`, `gift_activated` и `community_discount`
выводятся как обычный текст без интерпретации HTML.

## Сотрудники и роли

Раздел «Сотрудники» (`/admin/administration/access-roles`, бывшие «Доступы и
роли») управляет доступом сотрудников к `/api/admin/*`. Владелец из `OWNER_ID`
всегда имеет `permissions: ["*"]` и не может быть изменён. Сотрудники хранятся
в `admin_employees` и получают одну из ролей `admin`, `analyst`, `developer`,
`support`, `partner` либо пользовательский список прав. Полная матрица прав,
пресеты и правила сопровождения — в [сотрудниках и ролях](staff-roles.md).

- `GET /api/admin/employees` — владелец и список сотрудников с `user_id`,
  `telegram_id`, `username`, `first_name`, `last_name`, `role`,
  `permissions`, `campaign_ids`, `is_owner`, `created_at`, `updated_at`;
- `GET /api/admin/employees/roles` — пресеты ролей
  `{roles: [{key, permissions, campaign_scoped}], permissions: [...]}`;
- `POST /api/admin/employees` — `{user_id | telegram_id, role, permissions?,
  campaign_ids?}` (ровно один идентификатор пользователя), ответ `201`;
- `PATCH /api/admin/employees/{user_id}` — частичное изменение `role`,
  `permissions` (явный `null` возвращает пресет), `campaign_ids`;
- `DELETE /api/admin/employees/{user_id}` — `{"ok": true}`.

Права проверяются на backend по текущей записи сотрудника при каждом запросе;
JWT содержит `is_admin: true` и массив `permissions` для отображения UI, но
изменение роли/удаление сотрудника действует немедленно. Ошибки:
`403 admin_permission_required`, `403 campaign_access_denied`,
`403 owner_access_immutable`, `404 employee_not_found`,
`404 employee_user_not_found`, `409 employee_already_exists`,
`422 invalid_admin_permission`, `422 campaign_scope_not_applicable`,
`422 campaign_scope_invalid`, `422 invalid_admin_role`. Партнёр видит только
разрешённые ему кампании (`campaign_ids: null` — все, `[]` — ни одной), чужие
кампании отвечают `403 campaign_access_denied`.

## Профили Remnawave

Пользователь регистрируется в Remnawave сразу после появления в БД: создаётся
отключённый профиль без сквадов и лимитов устройств/трафика; после покупки
тарифа тот же профиль активируется. Путь подписки и credentials протоколов
сохраняются в `remnawave_profile_snapshot`, синхронизируются перед бэкапом БД и
используются для восстановления отсутствующих профилей в порядке возрастания
`id`. Подробности — в [профилях Remnawave](remnawave-profiles.md).

## Подробные контракты

- Вход, согласие с условиями, Telegram OIDC и привязка профилей —
  [OpenID и внешняя авторизация](openid.md).
- Профили Remnawave, снимок, регистрация и восстановление —
  [профили Remnawave](remnawave-profiles.md).
- Сотрудники, роли и права админ-панели — [сотрудники и роли](staff-roles.md).
- Статусы платежей, проверка счетов, история баланса и корректировки —
  [платежи](payments.md).
- Настройки способов оплаты, провайдеров, Remnawave и партнёрской программы —
  [административные настройки](admin-settings.md).
- Полный порядок подтверждения `pitr-config` —
  [резервное копирование и PITR](backup-and-pitr.md).
- Лента новостей, медиа и API рассылок — [рассылки и новости](broadcasts.md).
- Схемы и ошибки Moxin, 2328 Pay, cisPay, Anore и RollyPay — в документации
  [Moxin](moxin-integration.md), [2328 Pay](2328pay-integration.md),
  [cisPay](cispay-integration.md), [Anore](anore-integration.md) и
  [RollyPay](rollypay-integration.md).
