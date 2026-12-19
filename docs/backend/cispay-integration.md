# Интеграция cisPay

cisPay принимает разовые платежи через хостинговую форму: СБП, банковские
карты и криптовалюту USDT. Backend создаёт счёт с заранее заданным способом
оплаты и перенаправляет покупателя на `payment_url`. Автоматические списания и
прямой сбор данных карты не используются.

## Настройка магазина

В админ-панели откройте `Коммерция → Платёжные системы` и настройте
`/api/admin/payment-providers/cispay`:

- `merchant_id` — UUID магазина из cisPay;
- `api_key` — секрет `cis_sec_...`;
- `webhook_path` — путь webhook, по умолчанию `/api/cispay`;
- `enabled` — разрешает создание новых платежей.

Секреты сохраняются в `application_secrets` с категорией `PAYMENTS` и никогда
не возвращаются из API. Ответ содержит только `merchant_id_configured`,
`api_key_configured` и `ready`. `ready` проверяет локальные credentials; он не
проверяет доступность cisPay API и регистрацию callback в кабинете провайдера.

Создайте в `Коммерция → Способы оплаты` нужные методы cisPay:

- `provider=cispay`, `method_key=sbp`;
- `provider=cispay`, `method_key=card_mir` — карты МИР;
- `provider=cispay`, `method_key=crypto` — USDT.

Для каждого укажите наценку и область действия (`site`, `bot` или `both`).
Backend не устанавливает минимальную сумму; устаревшее поле `min_amount_rub`
сохраняется для совместимости и возвращается как 0. Если cisPay явно сообщает,
что сумма ниже его минимума, backend возвращает `400 payment_amount_below_minimum`
и включает ошибку в отчёт для чата ошибок. Если ответ получен после отправки
запроса, резерв может остаться в состоянии создания: предоставленная схема API
не гарантирует, что каждый HTTP 400 исключает создание счёта. Его нужно сверить
по заказу; повторное создание до выяснения результата блокируется.

В кабинете cisPay укажите webhook URL из настроек backend: `webhook_base_url`
плюс `webhook_path`. По умолчанию путь — `/api/cispay`. Backend применяет
изменённый путь без перезапуска. cisPay подписывает исходные байты JSON-тела
HMAC-SHA256 с тем же API Key и передаёт hex-подпись в `X-Signature`.

## Выбор способа и платёжная форма

Локальные ключи метода и значения cisPay:

| Метод в backend | cisPay `payment_method` | Отображение | Результат |
|---|---|---|---|
| `sbp` | `SBP` | `SBP` | Открывается форма СБП |
| `card_mir` | `CARD` | `CARD MIR` | Открывается форма оплаты картой МИР |
| `crypto` | `CRYPTO` | `CRYPTO` | Открывается форма оплаты USDT |

Backend всегда передаёт `payment_method` в `POST https://api.cispay.app/payments`.
Если его опустить, cisPay покажет покупателю экран выбора метода. Явный метод
привязан к счёту и не меняется после создания. Для СБП backend также передаёт
`customer_id` — внутренний числовой ID пользователя.

**Только карты МИР:** API cisPay принимает только общий метод `CARD` и не
содержит отдельного параметра для платёжной системы карты. Backend отправляет
`CARD`, а в каталоге показывает `CARD MIR`. Чтобы это соответствовало
действительности, в магазине cisPay должен быть включён приём только карт МИР:
backend не может ограничить бренд на стороне провайдера. Если в магазине
разрешены Visa/Mastercard, отключите их до включения метода в production.

**Криптовалюта:** поддерживается только USDT. Backend создаёт счёт в RUB и
передаёт `payment_method=CRYPTO`; cisPay пересчитывает сумму в USD по курсу ЦБ
РФ на момент создания и показывает покупателю выбор сети (TRON, BNB Smart
Chain, TON и другие доступные магазину). Backend не передаёт сеть и не
ограничивает её: выбор остаётся на странице оплаты cisPay. API cisPay не
содержит отдельного параметра «только USDT»; ассортимент монет и сетей
определяется настройками магазина.

Рекуррентные подписки и возвраты для `CRYPTO` недоступны. Backend использует
только разовые счёта, в том числе для оплаты тарифа; автоматических списаний
cisPay нет.

## API приложения

Пользователь кабинета создаёт счёт:

- `POST /api/me/subscription/purchase/cispay` — покупка тарифа;
- `POST /api/me/balance/topup/cispay` — пополнение баланса;
- `POST /api/me/subscription/purchase/topup-shortfall` — доплата недостающего
  баланса с `payment_provider=cispay` и
  `payment_method=sbp|card_mir|crypto`. Старые `mir_card` и `card` временно
  принимаются и нормализуются в `card_mir`.

Запросы используют Bearer JWT кабинета. Для обычной покупки тарифа поля —
`plan_id`, `period_id`, `payment_method` и необязательный
`device_addon_quantity`. Для пополнения — `amount` и `payment_method`.

Внутренние методы для бота требуют `X-Internal-Key`:

- `POST /api/payments/cispay/create`: `telegram_id`, `plan_id`,
  `period_id`, `payment_method`;
- `POST /api/payments/cispay/topup`: `telegram_id`, `amount_rub`,
  `payment_method`.

Ответ содержит локальный `payment_id`/`payment_uuid`, `transaction_id`,
`payment_url`, `order_id`, `method_key`, `rub_amount`, фактический
`display_amount`, `display_currency`, `markup_percent` и
`recreate_after_seconds`. Для СБП и карты `display_currency=RUB`; для
криптовалюты `display_amount` и `display_currency=USD` показывают сумму,
рассчитанную cisPay. Денежные значения сериализуются десятичными строками.
Внутренняя сумма платежа и зачисление на баланс остаются в RUB.

## Подтверждение и webhooks

Webhook проверяется по исходным байтам до JSON-разбора. Backend сверяет подпись,
UUID магазина, UUID транзакции, `order_id`, выбранный метод и явный boolean
`is_sandbox`. Для СБП и карты webhook дополнительно сверяет валюту и сумму в
копейках; для криптовалюты — исходную пару `source_currency=RUB` /
`source_amount` (а при `currency=USD` — и сумму в USD), финальная сверка суммы
криптоплатежа выполняется запросом `GET /payments/status`. Уведомление с
`is_sandbox=true` подтверждается без постановки платежа в очередь. Если флаг
отсутствует или имеет неверный тип, webhook отклоняется; status API без явного
boolean `is_sandbox` считается непригодным для подтверждения оплаты. При
`is_sandbox=true` платёж не зачисляется. Принятый production-webhook только
ставит платёж в очередь на проверку; окончательный статус и сумма
подтверждаются запросом `GET /payments/status` с cisPay.

Для СБП и карты сумма webhook и `GET /payments/status` сверяется в копейках с
`provider_amount`. Для криптовалюты status API возвращает `amount` в центах USD
и исходные `source_currency=RUB` / `source_amount` в копейках; backend сверяет
`source_amount` с сохранённой суммой счёта и `amount` с сохранённой суммой в
USD. Webhook принимает как исходные поля `source_currency`/`source_amount`, так
и `currency=USD` с суммой в центах; вариант с `currency=RUB` также сверяется с
исходной суммой. Несовпадение любого идентификатора отклоняется.

Повторные статусы обрабатываются идемпотентно. События подписок cisPay
подписываются и подтверждаются ответом `{"ok": true}`, но игнорируются: backend
не создаёт рекуррентные cisPay-подписки. Для полностью возвращённого уже
зачисленного платежа статус `REFUNDED` запускает проверку cisPay, после которой
сумма исходного платежа списывается с баланса; подписка замораживается, если
баланс стал отрицательным. Backend не создаёт и не сверяет частичные возвраты;
не запускайте их через кабинет cisPay, пока эта поддержка не добавлена.
Криптовалютные возвраты cisPay не поддерживает.

Основные ошибки API приложения:

- `503 cispay_not_configured` или `cispay_configuration_error` — настройте
  credentials;
- `503 payment_provider_disabled` или `payment_method_disabled` — включите
  провайдера и нужный метод;
- `400 payment_amount_below_minimum` / `payment_amount_above_maximum` — явный
  отказ провайдера по минимальной сумме или превышение разрешённого максимума;
- `502 payment_provider_error` — backend не получил пригодный ответ; исход
  отправленного запроса может требовать сверки у провайдера;
- `429 cooldown:<seconds>` — повторите запрос после указанной паузы.

Неверная подпись webhook получает `400 invalid_payment_webhook_signature`;
тело больше 64 KiB — `413 payment_webhook_too_large`.
