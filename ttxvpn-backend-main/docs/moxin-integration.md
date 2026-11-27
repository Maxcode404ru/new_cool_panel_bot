# Moxin: интеграция и контракт фронтенда

Платёжный провайдер Moxin: поведение, настройка ключей и срока оплаты,
способы оплаты, контракт кабинета и бота, ошибки, подтверждение платежей и
эксплуатация.

Технический идентификатор провайдера — `moxin`. Он используется в значениях
`provider`, в путях API и webhook, в ключах зашифрованных настроек `moxin_*`
и в платежах. До миграции `101` идентификатором был `datagio`: миграция
переименовала существующие строки платежей, способов оплаты, настроек и
секретов, а путь webhook по умолчанию сменился с `/api/datagio` на
`/api/moxin`; откат миграции возвращает прежний идентификатор. Клиенты
(frontend и бот) используют только значения и пути `moxin`.

Backend обращается к API host `https://api.moxin.io`. Прежний host
`https://api.datagio.finance` отвечает `308 Permanent Redirect` на
`api.moxin.io`; backend не следует редиректам, потому что заголовки с ключами
не должны уходить на адрес из ответа, поэтому старый host приводит к
`payment_provider_error`. Ссылка оплаты (`checkout_url`) принимается только с
HTTPS-доменов `moxin.io` и `datagio.finance`: прежний домен провайдера
перенаправляет на `moxin.io/pay/{id}` и по-прежнему встречается в примерах
официальной документации провайдера.

## Оглавление

- [Поведение](#поведение)
- [Настройка через административный API](#настройка-через-административный-api)
- [Способы оплаты](#способы-оплаты)
- [Создание и проверка счёта в кабинете](#создание-и-проверка-счёта-в-кабинете)
- [Ошибки](#ошибки)
- [Контракт бота](#контракт-бота)
- [Подтверждение и эксплуатация](#подтверждение-и-эксплуатация)

## Поведение

Backend поддерживает Moxin для пополнения баланса, прямой покупки подписки
и пополнения недостающей суммы с последующей покупкой тарифа. Методы:
`sbp` и `crypto`. Пользователь выбирает способ оплаты; провайдер берётся из
административной настройки выбранной строки, без отдельного выбора платёжной
системы пользователем.

Каждый запрос создаёт отдельную платёжную ссылку. Moxin принимает сумму в
RUB. СБП или криптовалюту, монету и сеть покупатель окончательно выбирает на
странице Moxin. Документированный API не ограничивает метод ссылки: backend
не отправляет недокументированный параметр выбора метода. `method_key` в
ответе и истории означает первоначальный выбор в кабинете, а не подтверждение
фактического способа расчёта на стороне Moxin. QR код открывает страницу
оплаты Moxin; это не банковский QR СБП и не адрес криптокошелька.

API провайдера: [авторизация](https://wiki.moxin.io/api/auth),
[создание ссылки](https://wiki.moxin.io/api/payments-create),
[статусы](https://wiki.moxin.io/api/payments-status),
[вебхуки](https://wiki.moxin.io/api/webhooks). Примеры в документации
Moxin пока используют прежние адреса `api.datagio.finance` и
`datagio.finance/pay/...`; рабочими считаются адреса, на которые эти хосты
перенаправляют.

## Настройка через административный API

Все административные запросы используют Bearer JWT с правами администратора.
Frontend передаёт их через собственный server-side proxy; API ключи Moxin
не используются в браузере для обращения к провайдеру.

`GET /api/admin/payment-providers` содержит запись `provider=moxin`.
`GET /api/admin/payment-providers/moxin` возвращает её отдельно.
`PATCH /api/admin/payment-providers/moxin` принимает:

| Поле | Формат и назначение |
|---|---|
| `shop_id` | Положительный integer до 2147483647; ID магазина в Moxin; `null` очищает |
| `public_key` | Write-only строка: аккаунтный публичный API ключ `pk_live_...`, до 4096 символов |
| `api_key` | Write-only строка: аккаунтный секретный API ключ `sk_live_...`, до 4096 символов |
| `cash_key` | Write-only строка: кассовый ключ магазина `dg_live_...`, до 4096 символов |
| `webhook_secret` | Write-only строка: секрет подписи вебхуков магазина `whsec_...`, до 4096 символов |
| `payment_timeout_minutes` | Integer 5–10080: срок жизни платёжной ссылки в минутах; `null` возвращает значение по умолчанию 60 |
| `webhook_path` | Путь под `/api/`, по умолчанию `/api/moxin` |
| `description_subscription_ru/en` | Шаблоны описания подписки, до 1000 символов |
| `description_topup_ru/en` | Шаблоны описания пополнения, до 1000 символов |

Секрет пропущен — сохраняется; `""` или `null` — очищается. Значения секретов
никогда не возвращаются. Секреты не могут содержать пробелы и не-ASCII символы
(`invalid_moxin_secret`); `webhook_secret` должен начинаться с `whsec_`
(`invalid_moxin_webhook_secret`), `cash_key` — с `dg_live_`
(`invalid_moxin_cash_key`). GET/PATCH содержат `api_key_configured`,
`public_key_configured`, `cash_key_configured`, `webhook_secret_configured`,
открытый `shop_id`, `payment_timeout_minutes` (для Moxin всегда число, по
умолчанию 60), `auth_mode`, `ready`, путь, шаблоны, `updated_at`;
`merchant_id_configured=false`, `stars_to_rub_rate=null`. Новые флаги и
nullable поля есть также в ответах других провайдеров для единого формата:
у Heleket, Platega и Telegram Stars `payment_timeout_minutes`, `auth_mode` и
`ready` равны `null`; у 2328 Pay `payment_timeout_minutes` — число (по
умолчанию 60), `ready` — boolean, `auth_mode` — `null`.

Для Moxin нельзя отправлять `merchant_id`: используйте `shop_id`.

### Режимы авторизации

- `auth_mode=account` — заданы оба аккаунтных ключа `pk_live_`/`sk_live_`.
  Создание: `POST /merchant/v1/payment-links` с `X-API-Key`/`X-API-Secret` и
  `shop_id`; статус: `GET /merchant/v1/payment-links/{id}`. Режим имеет
  приоритет, даже если кассовый ключ тоже сохранён.
- `auth_mode=cash` — аккаунтных ключей нет (или задан только один из них),
  сохранён `dg_live_`. Создание: `POST /api/v1/merchant/payments` с
  `Authorization: Bearer dg_live_...` без `shop_id` (магазин берётся из ключа);
  статус: `GET /api/v1/payment-links/{id}` с тем же Bearer.
- `auth_mode=null` — ключей нет.

`ready=true`, когда заданы `shop_id`, `webhook_secret` и есть `auth_mode`.
`shop_id` обязателен и в кассовом режиме: им сверяются ответы Moxin и
вебхуки, ссылка другого магазина отклоняется. Настройки можно сохранять по
частям. До полной настройки создание счёта возвращает
`503 moxin_not_configured`. Переход с кассового ключа на аккаунтные ключи
не требует удалять `dg_live_`: после сохранения обоих аккаунтных ключей
новые и незавершённые платежи обслуживаются аккаунтным API.

### Срок оплаты

Каждая ссылка создаётся с `expires_in_minutes=payment_timeout_minutes`
(по умолчанию 60). `expires_at` из ответа Moxin сохраняется в
`payments.provider_expires_at` и возвращается в ответах создания. Локальный
таймаут незавершённого платежа (`check_max_hours`) отсчитывается от
`expires_at`, а не от создания, поэтому длинный срок оплаты не приводит к
преждевременной отмене. Изменение срока действует на новые ссылки.

Значения хранятся в БД; секреты зашифрованы существующим
`APP_ENCRYPTION_KEY_PAYMENTS` под именами `moxin_public_key`,
`moxin_api_key`, `moxin_webhook_secret` и `moxin_cash_key`. Новых переменных
`.env` нет. Настройки читаются при операции, поэтому после сохранения не
нужен перезапуск worker'ов.

В Moxin магазин должен быть одобрен. В его настройках вручную задайте:

- Webhook URL: административный `webhook_base_url` + `webhook_path`;
- Webhook secret: тот же секрет, что сохранён через backend;
- разрешённые способы оплаты и плательщика комиссии (`merchant/client/split`).

Настройки комиссии магазина применяются Moxin дополнительно к наценке
метода backend. Их нельзя изменять через этот backend API.

## Способы оплаты

Добавьте Moxin в каталог допустимых провайдеров для `sbp` и `crypto`.
Остальные методы для Moxin недоступны. Используются существующие
`GET/POST/PATCH /api/admin/payment-methods` и
`PATCH /api/admin/payment-methods/order`.

Пример создания СБП:

```json
{
  "provider": "moxin",
  "method_key": "sbp",
  "display_name_ru": "SBP",
  "display_name_en": "SBP",
  "enabled": true,
  "scope": "site",
  "min_amount_rub": 100,
  "markup_percent": "2.50"
}
```

Для криптовалюты используйте `method_key=crypto`. `options` Moxin пусты:
монета и сеть выбираются у провайдера. `rate_to_rub` не задаётся. Методы не
создаются и не включаются автоматически при миграции. Пары уникальны;
существующую строку СБП или crypto можно переключить на Moxin через PATCH.

Кабинет читает `GET /api/me/balance/payment-methods`, сохраняет оба поля
`provider` и `method_key` выбранной строки и маршрутизирует запрос по ним.
Названия и порядок методов задаются администратором. Не объединяйте строки
разных провайдеров по одному `method_key`.

## Создание и проверка счёта в кабинете

Bearer JWT обязателен; `telegram_id` и `user_id` не передаются.

| Endpoint | JSON вход |
|---|---|
| `POST /api/me/balance/topup/moxin` | `amount`: положительная decimal строка, до двух знаков; `method_key`: `sbp/crypto` (default `sbp`) |
| `POST /api/me/subscription/purchase/moxin` | `plan_id`, `period_id`: положительные integer; `method_key`; `device_addon_quantity`: integer ≥ 0, default 0 |
| `POST /api/me/subscription/purchase/topup-shortfall` | Существующий контракт: `plan_id`, `period_id`, `payment_provider=moxin`, `payment_method=sbp/crypto`, необязательные `promo_code`, `device_addon_quantity`; `payment_currency` игнорируется |
| `POST /api/me/subscription/payment/moxin/{payment_id}/check` | Без тела; проверяет только платёж текущего пользователя |

Обычное создание возвращает `200 MoxinInvoiceResponse`:

```json
{
  "payment_id": 42,
  "payment_uuid": "48eeba56-3747-4b20-9028-4d6adda784eb",
  "payment_url": "https://moxin.io/pay/9c0526fe-0e45-423d-91ca-368e98b8ea96",
  "payment_link_id": "9c0526fe-0e45-423d-91ca-368e98b8ea96",
  "qr_data": null,
  "provider": "moxin",
  "method_key": "sbp",
  "rub_amount": "100.00",
  "display_amount": "105.00",
  "display_currency": "RUB",
  "markup_percent": "2.50",
  "recreate_after_seconds": 60,
  "expires_at": "2026-09-17T18:50:00+03:00"
}
```

Деньги в новом ответе — decimal строки. `rub_amount` — сумма зачисления на
баланс или стоимость подписки без наценки; `display_amount` — `payer_amount`
из Moxin на момент создания, либо сумма с наценкой. Платёжная страница
показывает актуальную сумму после выбора метода и пересчёта комиссии магазина.
`qr_data` — base64 PNG или `null`. `expires_at` — nullable RFC3339 срок
оплаты от Moxin; `null`, если провайдер его не вернул. Shortfall для Moxin
возвращает то же nullable поле `expires_at`.

Shortfall сохраняет существующий формат `CabinetShortfallTopupResponse`,
включая числовые денежные поля, `provider=moxin`, `currency=RUB`,
`shortfall_rub`, `topup_amount_rub`. По завершении оплаты backend использует
существующий поток автоматической покупки; при невозможности покупки деньги
сохраняются на балансе.

Проверка возвращает существующий `PaymentCheckResponse`: `status`, nullable
`retry_after` и `payment_type`. Значения: `pending`, `processing`, `completed`,
`failed`, `wrong_amount`, `error`, `cooldown`. При `cooldown` повторяйте не раньше
`retry_after` секунд; `processing` означает, что оплата подтверждена и
зачисляется ([проверка и повторное создание](payments.md#проверка-и-повторное-создание)). При `completed` перечитайте баланс, подписку и историю.
Возврат со страницы провайдера сам по себе не подтверждает оплату.

Frontend добавляет server-side proxy маршруты создания, пропускает Moxin
в существующем proxy проверки и обновляет типы провайдеров, историю и переводы
RU/EN. UI представляет способы оплаты без отдельного выбора провайдера.
Запрос создания не повторяется автоматически при timeout.

## Ошибки

| HTTP | `detail` |
|---|---|
| 400 | `payment_amount_below_minimum`, `payment_amount_above_maximum` |
| 401/403 | Существующие ошибки авторизации, `user_banned` |
| 404 | Существующий `Payment not found` для чужой/неизвестной оплаты |
| 409 | `duplicate_payment_method`, `duplicate_payment_webhook_path`, `stale_payment_method_order` |
| 422 | Pydantic validation (в том числе `payment_timeout_minutes` вне 5–10080); `moxin_fields_only`, `moxin_uses_shop_id`, `invalid_moxin_secret`, `invalid_moxin_webhook_secret`, `invalid_moxin_cash_key`, `invalid_payment_provider_secret`; существующие ошибки метода/шаблона |
| 429 | Существующий cooldown и rate-limit контракт |
| 502 | `payment_provider_error` |
| 503 | `payment_method_disabled`, `moxin_not_configured`, `moxin_configuration_error`, `remnawave_unavailable`, существующие maintenance/Turnstile ошибки |

Ошибки провайдера и некорректные ответы не создают Payment и не попадают в
историю. Конкретный внешний HTTP ответ, ключи и payload клиенту не выдаются.

Диагностика пишется в WARNING-лог:

```text
Moxin invoice creation failed for user <id>: <code> (<detail>)
```

| `code` | `detail` | Что проверить |
|---|---|---|
| `moxin_provider_error` | `http=308 location=...` | API host изменился; сверить `BASE_URL` с адресом из `location` |
| `moxin_provider_error` | `http=401 code=common.err.unauthorized ...` | Ключи магазина или кассовый ключ |
| `moxin_provider_error` | `http=422 ...` | Магазин не в статусе `approved` |
| `moxin_provider_error` | `transport=<тип>` | Сеть или DNS до `api.moxin.io` |
| `moxin_invalid_invoice` | `fields=checkout_url checkout_host=<host>` | Moxin вернул ссылку с нового домена; домен добавляется в `CHECKOUT_HOSTS` только после проверки |
| `moxin_invalid_invoice` | `fields=shop_id,order_id,amount,currency,status` | Ответ не совпал с запросом; счёт не сохраняется |

`detail` содержит HTTP-статус, код и описание провайдера до 200 символов и
никогда не содержит ключи. Та же расшифровка добавляется к строке
`Payment status check failed for payment ...` фоновой проверки.

## Контракт бота

`X-Internal-Key` обязателен:

- `POST /api/payments/moxin/create`: `telegram_id`, `plan_id`, nullable
  `period_id`, `method_key=sbp/crypto`;
- `POST /api/payments/moxin/topup`: `telegram_id`, `amount_rub` (decimal,
  положительная сумма, до двух знаков), `method_key`;
- `POST /api/payments/moxin/check/{payment_id}`: без тела.

Создание возвращает тот же `MoxinInvoiceResponse`. В бот-каталоге используйте
только методы со `scope=bot/both`; backend контролирует scope самостоятельно.

## Подтверждение и эксплуатация

`POST /api/moxin` и настроенный динамический путь принимают подписанные
уведомления. HMAC-SHA256 считается по исходным байтам тела с секретом магазина;
подпись передаётся в заголовке `X-Webhook-Signature` (значение дублируется
провайдером в его служебных заголовках). Неподписанное уведомление не
принимается. Максимальное тело — 64 KiB.

В режиме `account` вебхук только ставит проверку в очередь. Backend запрашивает
`GET /merchant/v1/payment-links/{id}`, сверяет UUID, исходные `shop_id`,
`order_id`, сумму с наценкой и `currency=RUB`, затем завершает Payment под
блокировкой строки.

В режиме `cash` Moxin документирует кассовый ключ только для создания ссылки,
поэтому чтение статуса может быть отклонено. Подписанный `payment.succeeded`
подтверждает оплату сам, если `payment_link_id`/`id`, `shop_id`, `order_id`,
`amount` (сумма с наценкой) и `status=paid` точно совпадают с сохранённым
платежом; иначе ответ `400 invalid_payment_webhook` без изменений. Подтверждение
сохраняется до зачисления и обрабатывается как `processing`. Опрос
`GET /api/v1/payment-links/{id}` продолжает работать, если Moxin его
разрешает; при отказе платёж остаётся pending до вебхука или таймаута.
Moxin не присылает вебхуки об истечении или отмене, поэтому без чтения
статуса такие ссылки завершаются локальным таймаутом. Несовпадение или ошибка API не зачисляет деньги: платёж
остаётся pending для следующей проверки. `paid` → `completed`;
`expired/canceled/failed` → `failed`; `pending` сохраняется.

Работают немедленная проверка после вебхука, периодический опрос и ручная
проверка. Повторное подтверждение завершённого платежа не начисляет баланс и
реферальные выплаты повторно. Moxin включён в существующую статистику и
партнёрскую программу; базой начисления остаётся локальная сумма без наценки.

Миграция `101` переименовывает технический ID провайдера с `datagio` на
`moxin`: строки `payment_provider_settings` (вместе с путём webhook по
умолчанию `/api/datagio` → `/api/moxin`), `payment_methods`, `payments` и
секреты `datagio_*` → `moxin_*` получают новый ID; значения, включая
зашифрованные ключи, сохраняются. После обновления проверьте Webhook URL в
панели магазина Moxin: путь по умолчанию теперь `/api/moxin`, кастомный путь
остаётся прежним. Откат `alembic downgrade 100` переименовывает всё обратно.

Исторические миграции `071` (поля конфигурации/сверки и запись настроек),
`073` (срок оплаты `payment_timeout_minutes`, `payments.provider_expires_at`
и кассовый ключ) и `083` (подписи способов оплаты) остаются в цепочке для
обновления со старых версий и выполняются до `101`. Откаты на версии,
которые не знают Moxin, описаны в [справочнике обновлений](releases-upgrades.md).

Перед включением способов оплаты проверьте настройку магазина, публичный
HTTPS webhook URL, контрольную оплату выбранного способа, одно зачисление и
обновление истории/подписки. Контрольная оплата требует реальных ключей и
выполняется после реализации фронтенда; автоматические тесты используют
изолированные БД и ответы провайдера без реальных платежей.
