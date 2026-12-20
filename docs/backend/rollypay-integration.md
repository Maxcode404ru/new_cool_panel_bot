# Интеграция RollyPay

RollyPay принимает разовые рублёвые платежи через API и хостинговую страницу
оплаты: СБП, банковские карты и криптовалюту. Backend создаёт счёт с выбранным
способом оплаты и возвращает покупателю `payment_url`. Рекуррентные подписки,
выплаты и массовые выплаты RollyPay не используются.

## Оглавление

- [Настройка](#настройка)
- [Способы оплаты](#способы-оплаты)
- [Создание счёта](#создание-счёта)
- [API backend](#api-backend)
- [Webhook и подтверждение оплаты](#webhook-и-подтверждение-оплаты)
- [Возвраты и chargeback](#возвраты-и-chargeback)
- [Ошибки](#ошибки)
- [Ограничения](#ограничения)

## Настройка

В админ-панели откройте `Коммерция → Платёжные системы` и настройте
`/api/admin/payment-providers/rollypay`:

```json
{
  "enabled": true,
  "api_key": "rpk_live_...",
  "webhook_secret": "<signing_secret кассы>",
  "webhook_path": "/api/rollypay"
}
```

- `api_key` — API-ключ кассы с префиксом `rpk_` или без него, только на запись. Backend
  принимает от 5 до 4096 печатных ASCII-символов без пробелов. Ключ привязан к одной кассе,
  поэтому `terminal_id` в запросах не передаётся.
- `webhook_secret` — `signing_secret` кассы, только на запись. Им проверяется
  `X-Signature` входящих webhook-ов.
- `webhook_path` — путь webhook, по умолчанию `/api/rollypay`. Изменение
  применяется без перезапуска.
- `enabled` — разрешает создание новых платежей.

Секреты сохраняются в `application_secrets` с категорией `PAYMENTS` как
`rollypay_api_key` и `rollypay_webhook_secret` и никогда не возвращаются из
API. Ответ содержит `api_key_configured`, `webhook_secret_configured`, `ready`,
`enabled`, `webhook_path` и шаблоны описаний. `ready` проверяет только
локальную конфигурацию; доступность API RollyPay он не проверяет.

`callback_url` задаётся в кабинете RollyPay и должен указывать на
`webhook_base_url` + `webhook_path` (по умолчанию `/api/rollypay`). Одного
`api_key` и `signing_secret` достаточно для работы API без личного кабинета.

Шаблоны описаний `description_subscription_ru/en` и
`description_topup_ru/en` передаются в поле `description`; допустимы поля
`{db_number}`, `{telegram_id}`, `{telegram_username}` и `{email}`.

## Способы оплаты

Создайте в `Коммерция → Способы оплаты` нужные методы с
`provider=rollypay`:

```json
{
  "provider": "rollypay",
  "method_key": "sbp",
  "markup_percent": "2.50",
  "scope": "both",
  "enabled": true
}
```

| Метод в backend | Значение RollyPay `payment_method` | Отображение |
|---|---|---|
| `sbp` | `sbp` | `SBP` |
| `card_mir` | `card` | `CARD MIR` |
| `crypto` | `crypto` | `CRYPTO` |

RollyPay принимает общий метод `card`; отдельного параметра бренда карты в API
нет. Backend отправляет `card` и показывает `CARD MIR`, потому что все
карточные методы проекта ограничены картами МИР. В кассе RollyPay должен быть
включён приём только карт МИР; международный `intl_card` не используется.
Старые запросы с `payment_method=card` или `mir_card` принимаются и
нормализуются в `card_mir`; в БД и ответах используется только `card_mir`.

Все счета создаются в `RUB` с выбранным `payment_method`. Для криптовалюты
страница RollyPay сама показывает доступные монеты и сети; backend передаёт
общий метод `crypto` и не выбирает монету или сеть. Сумма счёта и зачисление на
баланс остаются в RUB, `display_amount` и `display_currency` равны сумме счёта
с наценкой и `RUB`.

## Создание счёта

Backend отправляет `POST https://rollypay.io/api/v1/payments` с заголовками
`X-API-Key: <api_key>` и новым `X-Nonce: <UUID>` на каждый запрос и телом:

```json
{
  "amount": "102.50",
  "payment_currency": "RUB",
  "payment_method": "sbp",
  "order_id": "ttx_...",
  "description": "Account balance top-up: 42"
}
```

`amount` — десятичная строка с двумя знаками после точки с уже применённой
наценкой метода. `order_id` — уникальная ссылка заказа `ttx_...`; она же
используется как естественный ключ идемпотентности RollyPay. `description`
необязателен.

Перед сохранением backend проверяет `payment_id`, совпадение `order_id`, сумму
с допуском 0.01 ₽, валюту `RUB`, начальный статус `created`, ссылку `pay_url`
по HTTPS на `rollypay.io` или его поддомен и корректный ISO 8601 `expires_at`
(если поле присутствует). `payment_id` RollyPay сохраняется в
`external_id`/`transaction_id`, `order_id` — в `provider_order_id`, сумма с
наценкой — в `provider_amount`, срок — в `provider_expires_at`. Локальная
сумма `payments.amount` и зачисление остаются без наценки.

Перед обращением к провайдеру резерв счёта сохраняется в состоянии `creating`.
Явный HTTP 4xx (кроме 408/425/429) считается подтверждённым отказом и
освобождает резерв. Сетевой тайм-аут и 5xx не доказывают отсутствие счёта:
запись остаётся на сверке, повторно счёт вслепую не создаётся. Ранний
подписанный webhook сохраняет `payment_id` для последующей сверки.

## API backend

Маршруты кабинета используют Bearer JWT:

- `POST /api/me/subscription/purchase/rollypay` — покупка тарифа;
- `POST /api/me/balance/topup/rollypay` — пополнение баланса;
- `POST /api/me/subscription/purchase/topup-shortfall` с
  `payment_provider=rollypay` — доплата недостающего баланса.

Для покупки тарифа передаются `plan_id`, `period_id`, `payment_method` и
необязательные `device_addon_quantity` и `is_gift`. Для пополнения — `amount` и
`payment_method`.

Внутренние методы бота требуют `X-Internal-Key`:

- `POST /api/payments/rollypay/create` — `telegram_id`, `plan_id`, `period_id`,
  `payment_method`, необязательные `device_addon_quantity` и `is_gift`;
- `POST /api/payments/rollypay/topup` — `telegram_id`, `amount_rub`,
  `payment_method`;
- `POST /api/payments/rollypay/check/{payment_id}?telegram_id=<id>` — ручная
  проверка платежа. Backend сверяет владельца и бан; чужой платёж получает
  `404`.

Ответ создания счёта:

```json
{
  "payment_id": 812,
  "payment_uuid": "fbc4dbb0-7c2a-4c19-8b4a-b3aca2fbc67e",
  "payment_url": "https://pay.rollypay.io/pay/tok_...",
  "transaction_id": "pay_a1b2c3d4-e5f6-7890-abcd-ef1234567890",
  "order_id": "ttx_...",
  "method_key": "sbp",
  "rub_amount": "100.00",
  "display_amount": "102.50",
  "display_currency": "RUB",
  "markup_percent": "2.50",
  "recreate_after_seconds": 60,
  "expires_at": "2026-12-16T12:30:00Z"
}
```

`payment_uuid` — локальный UUID для страницы статуса
`GET /api/me/payments/{payment_uuid}`; `transaction_id` — `payment_id`
RollyPay. Денежные значения сериализуются десятичными строками. Ответы
используют общий контракт cooldown: `recreate_after_seconds`,
`429 cooldown:<seconds>` и `Retry-After`.

## Webhook и подтверждение оплаты

Путь по умолчанию — `POST /api/rollypay`; `GET /api/rollypay` отвечает
проверкой доступности. Администратор может изменить путь без перезапуска.

RollyPay подписывает строку `X-Timestamp + "." + raw_body` HMAC-SHA256 со
значением `signing_secret` и передаёт hex-подпись в `X-Signature`. Backend
проверяет подпись по исходным байтам до разбора JSON. Тестовые уведомления
(`"test": true` или заголовок `X-Test-Mode: true`) подтверждаются `200` и не
ставятся в очередь: backend не создаёт тестовые счета.

Обрабатываемые события:

| Событие | `status` | Обработка |
|---|---|---|
| `payment.created` | `created` | Подтверждается и игнорируется. |
| `payment.underpaid` | `processing` | Подтверждается и игнорируется; товар не выдаётся до `payment.paid`. |
| `payment.paid` | `paid` | Ставит авторитетную проверку в очередь. |
| `payment.canceled` | `canceled` | Ставит проверку в очередь; провайдер подтверждает отмену. |
| `payment.expired` | `expired` | Ставит проверку в очередь; провайдер подтверждает истечение. |
| `payment.refunded`, `refund_request.completed` | `refunded` | Для завершённого платежа ставит проверку возврата. |
| `payment.chargeback` | `chargeback` | Для завершённого платежа ставит проверку chargeback. |
| `payout.*`, неизвестные | — | Подтверждаются и игнорируются. |

Backend сверяет `event_type` с `status`, `payment_id` и `order_id`; для
известного платежа проверяет сумму и валюту `RUB`. Расхождение суммы или
валюты не отклоняет подписанное уведомление: backend пишет WARNING-лог,
ставит авторитетную проверку в очередь и отвечает `200`, чтобы провайдер не
повторял доставку бесконечно. `400 invalid_payment_webhook_signature`
возвращается для неверной подписи, `400 invalid_payment_webhook` — для битого
JSON, неизвестного или несовпадающего события и некорректных идентификаторов;
тело больше 64 KiB — `413 payment_webhook_too_large`.

Webhook только ставит проверку в очередь; окончательный статус и сумма
подтверждаются запросом `GET https://rollypay.io/api/v1/payments/{payment_id}`
с новым `X-Nonce`. Проверяются `payment_id`, `order_id`, сумма с допуском
0.01 ₽, валюта `RUB` и известный статус. Зачисление выполняется один раз по
локальной сумме `payments.amount`.

Поздняя оплата после истечения или отмены поддерживается: подписанный
`payment.paid` по платежу в статусе `failed`/`cancelled`/`wrong_amount`
возвращает его в `pending` и ставит проверку; после подтверждения `paid`
выдача выполняется один раз. Повторные доставки и ручные проверки
идемпотентны, терминальный статус повторно не зачисляется.

## Возвраты и chargeback

После успешного платежа RollyPay может прислать `payment.refunded` (вместе с
`refund_request.completed`) или `payment.chargeback` по тому же `payment_id`.
Для завершённого платежа backend ставит проверку `GET` и применяет возврат
только после подтверждения статуса `refunded` или `chargeback`: сумма
исходного платежа списывается с баланса пользователя, подписка замораживается
при отрицательном балансе, а подарки отзываются по общим правилам
[споров и возвратов](payment-disputes.md). Частичные возвраты и создание
возвратов через API не поддерживаются. Платёж получает конечный статус
`refunded` с `provider_dispute_status`, равным `refunded` или `chargeback`.

## Ошибки

| Ошибка | Значение |
|---|---|
| `503 rollypay_not_configured` | Не заданы API-ключ или signing secret. |
| `503 rollypay_configuration_error` | Секрет не расшифровывается или шаблон описания некорректен. |
| `503 payment_provider_disabled` / `payment_method_disabled` | Провайдер или метод выключен. |
| `400 payment_amount_below_minimum` / `payment_amount_above_maximum` | Явный отказ провайдера по минимальной сумме или превышение общего максимума пополнения. |
| `502 payment_provider_error` | RollyPay не создал пригодный счёт; подробность пишется в WARNING-лог без секретов. |
| `400 invalid_payment_webhook_signature` | Неверная подпись webhook. |
| `400 invalid_payment_webhook` | Неверное событие, статус или идентификаторы платежа. |
| `413 payment_webhook_too_large` | Тело больше 64 KiB. |

## Ограничения

Интеграция использует только разовые счета `POST /api/v1/payments` и проверку
`GET /api/v1/payments/{payment_id}`. Регулярные подписки RollyPay (flexible и
fixed), выплаты, массовые выплаты, баланс и курсы не используются. Валюты,
кроме `RUB`, и метод `intl_card` не поддерживаются. Потеря ответа на создание
счёта без раннего webhook требует сверки: `requeue` в административной
сверке доступен только при сохранённом `external_id` (`payment_id`), поскольку
RollyPay не документирует поиск счёта по `order_id`.

Официальная документация: [RollyPay Docs](https://docs.rollypay.io/).
