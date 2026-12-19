# Платежи через API

Платёжные вызовы backend из бота: способы оплаты, счета провайдеров, резервы
Telegram Stars, подарочные подписки и статусы ручной проверки. Пользовательские
и служебные маршруты — в [каталоге API](api.md).

## Оглавление

- [Платежи](#платежи)
- [Платежи Moxin](#платежи-moxin)
- [Платежи 2328 Pay](#платежи-2328-pay)
- [Платежи cisPay](#платежи-cispay)
- [Платежи Anore](#платежи-anore)
- [Платежи RollyPay](#платежи-rollypay)
- [Telegram Stars: резерв, pre-checkout и зачисление](#telegram-stars-резерв-pre-checkout-и-зачисление)
- [Подарочные подписки](#подарочные-подписки)
- [Статусы проверки платежа](#статусы-проверки-платежа)

## Платежи

- `POST /api/payments/subscription/quote` — квота подписки с `total`,
  скидочной ценой тарифа `plan_price` и победившим кодом скидки `promo_code`.
  Ответ также содержит `discount_percent`, `discount_amount` и
  `explicit_addon_price`; для подарка добавляются `is_gift`,
  `device_addon_quantity` и `mode="gift"` (см.
  [подарочные подписки](#подарочные-подписки)). При продлении бот передаёт
  текущий `plan_id` и выбранный `period_id`, показывает и списывает `total`,
  включая `auto_renew_addon_price` и `switch_addon_surcharge`.
- `POST /api/payments/stars/reserve`, `/stars/pre-checkout`, `/stars/settle` —
  новый протокол Telegram Stars (см.
  [резерв, pre-checkout и зачисление](#telegram-stars-резерв-pre-checkout-и-зачисление)).
- `POST /api/payments/stars/topup` и `/api/payments/stars/activate` — прежние
  маршруты Stars; бот использует их только для доставки уже списанных счетов,
  созданных старой версией.
- `POST /api/payments/heleket/create` и `/api/payments/platega/create` — счета.
- `POST /api/payments/heleket/topup` и `/api/payments/platega/topup` — пополнение.
- `POST /api/payments/moxin/create` — счёт Moxin на подписку: `telegram_id`,
  `plan_id`, nullable `period_id`, `method_key=sbp|crypto` (backend с
  переименованием `datagio`→`moxin`, миграция `101`).
- `POST /api/payments/moxin/topup` — пополнение через Moxin: `telegram_id`,
  `amount_rub` (decimal-строка с двумя знаками), `method_key=sbp|crypto`.
- `POST /api/payments/2328pay/create` — счёт 2328 Pay на подписку:
  `telegram_id`, `plan_id`, необязательный `period_id`.
- `POST /api/payments/2328pay/topup` — пополнение через 2328 Pay:
  `telegram_id`, `amount_rub` (decimal-строка с двумя знаками).
- `POST /api/payments/cispay/create` — счёт cisPay на подписку: `telegram_id`,
  `plan_id`, необязательный `period_id` и
  `payment_method=sbp|card_mir|crypto`.
- `POST /api/payments/cispay/topup` — пополнение через cisPay: `telegram_id`,
  `amount_rub` (decimal-строка с двумя знаками) и
  `payment_method=sbp|card_mir|crypto`.
- `POST /api/payments/rollypay/create` — счёт RollyPay на подписку:
  `telegram_id`, `plan_id`, необязательный `period_id`,
  `payment_method=sbp|card_mir|crypto`, `is_gift`/`device_addon_quantity` для
  подарка.
- `POST /api/payments/rollypay/topup` — пополнение через RollyPay: `telegram_id`,
  `amount_rub` (decimal-строка с двумя знаками) и `payment_method`.
- `POST /api/payments/balance/purchase` — списание с баланса.
- `POST /api/payments/device-addon/quote` — квота доплаты за устройства.
- `POST /api/payments/device-addon/purchase` — покупка дополнительных устройств.
- `POST /api/payments/device-addon/decrease` — планирование уменьшения лимита.
- `POST /api/payments/{provider}/check/{payment_id}?telegram_id=<id>` — проверка
  платежа (`heleket`, `platega`, `moxin`, `2328pay`, `cispay`, `anore`,
  `rollypay`) с внутренним ключом бота. Бот
  привязывает кнопку к владельцу платежа, проверяет блокировку пользователя и
  передаёт его Telegram ID. Backend (`v1.10.0`+) требует `telegram_id`,
  отвечает `404` на чужой платёж и запрещает проверку для заблокированного
  аккаунта до обращения к провайдеру или зачисления.

### Способы оплаты и подписи

Бот показывает способы оплаты плоским списком в порядке backend `priority`,
без промежуточного выбора провайдера. Пара `provider` + `method_key` входит в
callback и сохраняется до создания счёта. Новые кнопки используют канонические
ключи backend: `sbp`, `card_mir`, `yoomoney`, `crypto` и `stars`. Старые
callback-кнопки cisPay с `mir_card` или `card`, а также alias-значения Anore
нормализуются в `card_mir`; Platega `ru_card` использовал тот же numeric id
`11`, поэтому уже отправленные кнопки продолжают работать как `card_mir`. Callback-кнопки Platega с удалёнными id
`3` (`erip`) и `12` (`world_card`) отклоняются без создания счёта.

| Провайдер | Ключи и id | Подпись кнопки |
|---|---|---|
| Platega | `sbp`→2, `card_mir`→11, `crypto`→13 | `display_name_ru/en` по языку |
| Moxin | `sbp`, `crypto` | `display_name_ru/en` по языку |
| 2328 Pay | `crypto` | `display_name_ru/en` по языку |
| Heleket | `crypto` | `display_name_ru/en` по языку |
| cisPay | `sbp`, `card_mir`, `crypto` | `display_name_ru/en` по языку |
| Anore | `sbp`, `card_mir`, `yoomoney`, `crypto` | `display_name_ru/en` по языку |
| RollyPay | `sbp`, `card_mir`, `crypto` | `display_name_ru/en` по языку |
| Telegram Stars | `stars` | `display_name_ru/en` по языку |

Правила выбора подписи, порядка методов и скрытия удалённых способов описаны в
[дизайн-системе](design-system/telegram-payments.md#каталог-способов-оплаты).
Карточные способы принимают только карты MIR. Старые `card`/`mir_card`
RollyPay, Anore и cisPay нормализуются в `card_mir`; новые callback-кнопки
всегда содержат канонический ключ.

Минимальную сумму задаёт backend. Устаревшее `min_amount_rub=0` означает
отсутствие минимума: бот не подставляет собственный порог, показывает «от N ₽»
только при положительном значении и принимает любую положительную сумму.
Явный отказ провайдера `400 payment_amount_below_minimum` показывается
локализованной ошибкой с советом увеличить сумму или выбрать другой способ;
неоднозначный сбой (таймаут, 5xx) не считается отказом по минимуму и счёт
повторно не создаётся.

## Платежи Moxin

Moxin — пользовательское имя провайдера; технический идентификатор — `moxin`
(backend с миграцией `101`, прежде `datagio`). Он используется в каталоге,
путях API, callback-данных (`pay:moxin:m:…`, `topup:method:moxin:…`,
`pay:check:moxin:…`) и истории платежей. Кнопки из уже отправленных сообщений
с прежним ID `datagio` бот нормализует в `moxin`, поэтому они продолжают
работать. В сообщениях счёта бот пишет «Moxin (SBP)» или «Moxin (CRYPTO)»;
названия кнопок приходят из настроенных `display_name_ru`/`display_name_en`
каталога для языка интерфейса.

Строка каталога `GET /api/internal/payment-methods` с `provider=moxin`
выводится отдельной кнопкой; пара `provider` + `method_key` сохраняется до
создания счёта и не объединяется со строками других провайдеров. Каждое
нажатие создаёт отдельную ссылку, при ошибке или таймауте бот не повторяет
запрос и не переключается на другого провайдера.

Ответ создания `MoxinInvoiceResponse` содержит денежные значения в виде
decimal-строк в RUB: бот показывает `display_amount` и `markup_percent`,
ссылку `payment_url`, QR из `qr_data`, если он есть, и кнопку проверки.
Nullable `expires_at` не отображается. Монету, сеть или способ СБП
плательщик выбирает на странице Moxin.

| Ответ backend | Сообщение бота |
|---|---|
| `503 payment_method_disabled`, `payment_provider_disabled` | Способ оплаты недоступен, выберите другой |
| `503 moxin_not_configured`, `moxin_configuration_error`, `502` | Платёжный сервис временно недоступен |
| `400 payment_amount_below_minimum` / `payment_amount_above_maximum` | Сумма вне допустимого диапазона |
| `429 cooldown:<секунды>` | Время ожидания до создания нового платежа |

## Платежи 2328 Pay

Технический ID провайдера — `2328pay` (backend `v1.15.0`+, миграция `085`).
Строка каталога с `provider=2328pay` и `method_key=crypto` выводится
отдельной кнопкой только тогда, когда backend вернул её в
`GET /api/internal/payment-methods` (метод включён, `scope=bot` или `both`).
Callback-данные: `pay:2328pay:m:crypto:{plan_id}`,
`topup:method:2328pay:crypto` и `pay:check:2328pay:…`; минимальная сумма
пополнения берётся из этой строки. Кнопки в уже отправленных сообщениях с
прежним ID `pay2328` бот принимает и обращается к маршрутам `2328pay`. Как и
для Moxin, бот не повторяет создание счёта и не переключается на другого
провайдера.

Из ответа `Payment2328InvoiceResponse` бот использует `payment_id` для кнопки
проверки, `payment_url`, необязательный `qr_data` и строку суммы:
`rub_amount` в RUB с `markup_percent`, а при выбранном направлении — ещё
`display_amount` и `display_currency`. Пока оба поля `null`, оценка в
криптовалюте не показывается и не вычисляется локально. `payment_uuid`,
`provider_uuid`, `expires_at` и `recreate_after_seconds` бот не использует.
Монету и сеть плательщик выбирает на странице 2328 Pay; зачисление и
активацию выполняет только backend после проверки у провайдера.

| Ответ backend | Сообщение бота |
|---|---|
| `503 payment_method_disabled`, `payment_provider_disabled` | Способ оплаты недоступен, выберите другой |
| `503 2328pay_not_configured`, `2328pay_configuration_error`, `502` | Платёжный сервис временно недоступен |
| `400 payment_amount_below_minimum` / `payment_amount_above_maximum` | Сумма вне допустимого диапазона |
| `429 cooldown:<секунды>` | Время ожидания до создания нового платежа |

## Платежи cisPay

Технический ID провайдера — `cispay`; способы — `sbp`, `card_mir` (карты MIR)
и `crypto` (USDT). Маршруты cisPay появились в backend `v2.1.0`; минимальный
backend для трёх способов, canonical `card_mir` и MIR-only правил — commit
`b485c89` (схема `097`). Backend возвращает методы
в `GET /api/internal/payment-methods` только если они включены для `bot` или
`both`. Бот показывает настроенное в каталоге имя для языка интерфейса,
сохраняет выбранный `method_key` и передаёт его как `payment_method` при
создании счёта и пополнении. cisPay открывает сразу выбранную форму; сеть и
монета USDT выбираются на странице провайдера, бот их не запрашивает и не
пересчитывает.
Ключи `mir_card` и `card` из старых кнопок нормализуются в `card_mir` и не
появляются в новых callback-кнопках.

Ответ содержит локальный `payment_id`, `payment_uuid`, `payment_url`,
`transaction_id`, `order_id`, `method_key`, денежные поля и
`recreate_after_seconds`. Бот использует ссылку и строку суммы из
`display_amount` + `display_currency`: для СБП и карты это `RUB` и `₽`, для
криптовалюты — рассчитанная cisPay сумма в `USD`, без добавления `₽`.
`markup_percent` показывается отдельной пометкой. Создание счёта не
повторяется и не переключается на другой метод. Минимальную сумму для ввода
бот берёт из строки выбранного метода.

Ошибки `cispay_not_configured` и `cispay_configuration_error` отображаются как
временная недоступность платёжного сервиса; отключённый провайдер или метод,
минимальная и максимальная сумма используют общие сообщения оплаты.
Ручная проверка использует общий маршрут `/api/payments/cispay/check/{id}` и
показывает завершённый, неуспешный и возвращённый платёж. Зачисление, возврат
и изменение подписки выполняет только backend; криптовалютные возвраты cisPay
не поддерживаются.

## Платежи Anore

Технический ID провайдера — `anore`; способы — `sbp`, `card_mir` (карты MIR),
`yoomoney` и `crypto` (монета и сеть выбираются на странице Anore). Backend
показывает методы в `GET /api/internal/payment-methods` только после включения
провайдера и строк методов для `bot` или `both`; бот сохраняет выбранный
`payment_method` до создания счёта и не переключает провайдера после ошибки.
Старые значения `card` и `mir_card` из внешних запросов нормализуются backend и
ботом в `card_mir`, но новые callback-кнопки используют только канонический
ключ. Callback-данные: `pay:anore:m:<method>:<plan_id>`,
`topup:method:anore:<method>`, `gift:pay:anore:m:<method>:<plan_id>` и
`pay:check:anore:<payment_id>:<telegram_id>`.

- `POST /api/payments/anore/create` — счёт на подписку: `telegram_id`,
  `plan_id`, необязательный `period_id`, обязательный `payment_method`, а также
  `is_gift`/`device_addon_quantity` для подарка.
- `POST /api/payments/anore/topup` — пополнение: `telegram_id`,
  `amount_rub` (decimal-строка с двумя знаками) и `payment_method`.
- `POST /api/payments/anore/check/{payment_id}?telegram_id=<id>` — ручная
  проверка с внутренним ключом; backend проверяет владельца и блокировку.

Ответ создания содержит `payment_id`, `payment_uuid`, `payment_url`,
`transaction_id`, `order_id`, `method_key`, `rub_amount`, `display_amount`,
`display_currency=RUB`, `markup_percent`, `recreate_after_seconds` и nullable
`expires_at`. Бот использует `payment_url`, `payment_id` и строку
`display_amount` с наценкой; остальные поля оставляет backend. Заголовок счёта
подписывается как `Anore (SBP)`, `Anore (CARD MIR)`, `Anore (YOOMONEY)` или
`Anore (CRYPTO)`. Ручная проверка показывает общие статусы; возврат или
истечение счёта Anore backend передаёт как `failed`, отдельного сообщения о
возврате для Anore нет.

| Ответ backend | Сообщение бота |
|---|---|
| `503 payment_method_disabled`, `payment_provider_disabled` | Способ оплаты недоступен, выберите другой |
| `503 anore_not_configured`, `anore_configuration_error`, `502 payment_provider_error` | Платёжный сервис временно недоступен |
| `400 payment_amount_below_minimum` / `payment_amount_above_maximum` | Сумма вне допустимого диапазона |
| `429 cooldown:<секунды>` | Время ожидания до создания нового платежа |

Минимальный backend для Anore — commit `2a9a43fd249c20bb116c41a768f894c4902d1d87`
(`feat(payments): add Anore provider integration`, схема `108`). Реальная
приёмка счёта и ручной проверки требует ключей Anore и включённых методов
на стороне backend; без них строки Anore не появляются, а остальные способы
оплаты продолжают работать.

## Платежи RollyPay

RollyPay (технический ID `rollypay`) принимает разовые RUB-платежи через
hosted checkout: СБП, карты МИР и криптовалюту. Список способов приходит из
общего каталога `GET /api/internal/payment-methods`, бот его не задаёт жёстко.
Callback-данные: `pay:rollypay:m:<method_key>:<plan_id>`,
`topup:method:rollypay:<method_key>`,
`gift:pay:rollypay:m:<method_key>:<plan_id>` и общий
`pay:check:rollypay:<payment_id>:<telegram_id>`.

- `POST /api/payments/rollypay/create` — счёт на подписку: `telegram_id`,
  `plan_id`, необязательный `period_id`, `payment_method`, а также
  `is_gift`/`device_addon_quantity` для подарка.
- `POST /api/payments/rollypay/topup` — пополнение: `telegram_id`,
  `amount_rub` (decimal-строка с двумя знаками) и `payment_method`.
- `POST /api/payments/rollypay/check/{payment_id}?telegram_id=<id>` — ручная
  проверка; backend проверяет владельца и блокировку.

Ответ содержит `payment_id`, `payment_uuid`, `payment_url`, `transaction_id`,
`order_id`, `method_key`, decimal-строки `rub_amount`, `display_amount`,
`display_currency=RUB`, `markup_percent`, `recreate_after_seconds` и nullable
`expires_at`. Бот использует `payment_url`, `payment_id` и строку
`display_amount` с наценкой; заголовок счёта подписывается как
`RollyPay (SBP)`, `RollyPay (CARD MIR)` или `RollyPay (CRYPTO)`. Старые
`card`/`mir_card` из уже отправленных кнопок нормализуются в `card_mir`.
Webhook принимает только backend; бот его не создаёт.

| Ответ backend | Сообщение бота |
|---|---|
| `503 payment_method_disabled`, `payment_provider_disabled` | Способ оплаты недоступен, выберите другой |
| `503 rollypay_not_configured`, `rollypay_configuration_error`, `502 payment_provider_error` | Платёжный сервис временно недоступен |
| `400 payment_amount_below_minimum` / `payment_amount_above_maximum` | Сумма вне допустимого диапазона |
| `429 cooldown:<секунды>` | Время ожидания до создания нового платежа |

## Telegram Stars: резерв, pre-checkout и зачисление

Новый счёт Stars создаётся только после резерва backend, потому что backend
владеет суммой списания, покупателем и условиями покупки:

1. `POST /api/payments/stars/reserve` с `request_id` (UUID, генерирует бот),
   `telegram_id`, `payment_type` (`subscription`|`gift`|`balance`) и
   `plan_id`/`period_id` для тарифа или `amount_rub` для пополнения,
   необязательным `device_addon_quantity`. Ответ: `reservation_id`,
   `stars_amount` (XTR), `amount_rub`, `expires_at`, `status`. Одинаковые
   `request_id` и payload идемпотентны; другой payload или владелец даёт
   `409 stars_request_conflict`. ID запроса хранится в FSM для того же
   намерения в пределах текущего экрана: повтор после таймаута использует его
   же, а не создаёт второй резерв. Повторное нажатие также не отправляет второй
   счёт для того же резерва; новый вход в меню оплаты очищает FSM и начинает
   новое намерение. Автоматического повтора с другим ID нет.
2. Payload счёта `s3:<kind>:<reservation_id>:<stars>:<telegram_id>` содержит
   только резерв и контекст отображения, без цены тарифа и скидки. Повторный
   счёт на уже обработанный резерв не отправляется.
3. `POST /api/payments/stars/pre-checkout` с `reservation_id`, `telegram_id`,
   `stars_amount` и `pre_checkout_id`; ответ `{"status":"approved"}` или
   `409 stars_reservation_mismatch`/`stars_reservation_expired`. Любая ошибка
   или таймаут отклоняют pre-checkout: до подтверждения backend Telegram
   ничего не списывает.
4. После списания `POST /api/payments/stars/settle` с `reservation_id`,
   `telegram_id`, `stars_amount` и `telegram_charge_id`; ответ
   `{"status":"completed"|"balance_refunded","user":UserRead}`.

Legacy-счета без резерва (`s1`, `s2`, JSON) отклоняются на pre-checkout с
просьбой создать новый платёж. Уже списанные legacy-квитанции всё равно
доставляются: пополнение через `POST /api/payments/stars/topup`, подписка и
подарок через `POST /api/payments/stars/activate`. Новый backend возвращает
для них `409 gift_refunded_to_balance` или `payment_refunded_to_balance`:
бот показывает сообщение о возврате на баланс и никогда не объявляет подарок
или подписку выданными. Новый бот требует backend с маршрутами резерва: при
старом backend счёт Stars не выставляется (fail closed), а остальные способы
оплаты продолжают работать. Порядок обновления — backend, затем бот.

Квитанция списания сначала сохраняется в файловый spool
`state/stars_receipts.json`, затем вызывается backend; при сбое backend
квитанция повторяется фоновым циклом и удаляется только после
определённого ответа (`completed`, `balance_refunded` или подтверждённый
возврат). За один фоновый проход выполняется не более 20 попыток доставки
готовых квитанций (включая повторные). Квитанции с активным backoff лимит не
расходуют и повторяются после истечения задержки; записи `needs_support`
автоматически не повторяются, требуют ручной сверки и лимит также не
расходуют. Успех пользователю показывается только после ответа backend.
`balance_refunded` означает возврат суммы на баланс, а не выдачу покупки.
Файл переживает перезапуск процесса и пересоздание контейнера: `/app/state`
смонтирован из named volume `ttxvpn_bot_state`, доступного
непривилегированному UID/GID 1000 контейнера `bot`. Backend дополнительно
сохраняет наблюдённые квитанции для ручной сверки. Существующий spool старого
контейнера переносится в volume по плану cutover
([эксплуатация](operations.md)); при переключении Stage 07 spool отсутствовал. При
ошибке spool-файла бот всё равно пытается выполнить авторитетный `settle`, а
неопределённый повтор не выдаёт себя за сохранённую durable-запись.

## Подарочные подписки

Подарок оформляется на тех же экранах тарифа и периода, что и обычная
покупка, с отдельной кнопкой «Подарить». В каталог подарков попадают только
периодические публичные тарифы с хотя бы одним периодом. Публичность
определяется полем `is_public`: значение `false` скрывает подарок, а отсутствие
поля считается публичным для совместимости со старым backend. Тариф с
`is_public=false` остаётся доступен участникам привилегии для обычной покупки,
но не предлагается и не оформляется как подарок. Бот не показывает отдельный
выбор устройств, потому что его нет и в обычной покупке, и передаёт
`device_addon_quantity=0`. Подарок не меняет тариф покупателя.

- `POST /api/payments/subscription/quote` принимает `is_gift` и
  `device_addon_quantity`. Для подарка backend возвращает `mode="gift"`,
  `total` как цену периода со скидкой покупателя, `discount_percent`,
  `discount_amount` и `explicit_addon_price`; `auto_renew_addon_price` и
  `switch_addon_surcharge` равны `0`. Бот не использует для подарка цены
  продления или смены тарифа покупателя и не считает `total` локально.
  Если ответ не содержит `mode="gift"`, бот показывает недоступность подарков
  и не создаёт счёт — так старый backend не превращает подарок в обычную
  покупку. Backend без периода отвечает `400 gift_period_required`, а для
  непубличного тарифа возвращает `400 gift_plan_not_public`; бот показывает
  локализованное сообщение о недоступности подарка, не общее сообщение об
  ошибке.
- Покупка передаёт `is_gift: true` и `device_addon_quantity` в
  `POST /api/payments/balance/purchase`, `/heleket/create`,
  `/platega/create`, `/moxin/create`, `/2328pay/create`, `/cispay/create`,
  `/anore/create` и `/rollypay/create`. Ответы и маршруты не меняются. Покупка с баланса возвращает обычный
  `UserRead`; код подарка backend отправляет пользователю отдельным сообщением,
  поэтому бот показывает успех и просит передать код получателю, но не ждёт
  `gift_code` в ответе и не дублирует уведомление.
- Telegram Stars: подарок резервируется через
  `POST /api/payments/stars/reserve` с `payment_type="gift"`, `plan_id`,
  `period_id` и `device_addon_quantity`; сумма и итоговые условия берутся из
  резерва, а payload содержит только `reservation_id`. Legacy-счета,
  созданные прежней версией, при списании передают `is_gift`,
  `device_addon_quantity`, `quoted_total_rub` и `promo_code` в
  `POST /api/payments/stars/activate`, чтобы backend вернул сохранённую стоимость
  подарка на баланс.
- `POST /api/promo/apply` принимает `confirm: false|true`. Бот всегда передаёт
  `confirm=false` при первом вводе и `confirm=true` по кнопке подтверждения.
  Для `confirmation_required` с `promo_type="gift"` показываются текущий и
  новый тариф, сроки, `converted_days`, `duration_days` и устройства; подарок
  не активируется до подтверждения. `success` показывает тариф и дату, а
  `ineligible` с `already_used`, `activation_in_progress` или `revoked` —
  отдельное сообщение. `change.mode`: `fresh`, `renewal`, `switch`,
  `already_activated`.
- Срок и устройства подарка бот берёт из `gift.duration_days`,
  `gift.device_addon_quantity`, `change.duration_days` и
  `change.device_addon_quantity` с fallback между ними. `gift.period_id=null`
  (период каталога заменён или удалён) не требует поиска активного периода:
  показывается сохранённый срок подарка и текущие характеристики тарифа.
  Отключение тарифа не считается автоматическим возвратом подарка.
- `503 gift_review_required` показывает сообщение о проверке поддержкой:
  подарок не активирован и не отменён. `409 account_changed_retry` просит
  повторить попытку. Оба ответа не выдаются за успех.
- Уведомления `gift_purchased` и `gift_activated` отправляет backend основным
  ботом и сохраняет на сайте. Бот не отправляет свои копии; если основной бот
  не настроен, остаётся только уведомление на сайте.

Ошибки подарка: `gift_period_required`, `gift_plan_not_public`,
`device_addon_unavailable`, `device_limit_max_exceeded`,
`invalid_quoted_plan_price`, `insufficient_balance`, `gift_plan_missing`,
`gift_activation_failed`, `plan_unavailable`. Бот показывает недоступность
подарка или общее сообщение об ошибке, не повторяет создание счёта и не
переключается на другого провайдера. `gift_plan_not_public` относится только
к подарку: обычная покупка такого тарифа участником привилегии не меняется.

Callback-кнопки подарка отделены от обычной покупки: `gift:plan:<id>`,
`gift:period:<plan_id>:<period_id>`,
`gift:confirm:<plan_id>:<period_id>`, `gift:balance:<plan_id>`,
`gift:pay:<provider>:m:<method>:<plan_id>`, `gift:pay:stars:<plan_id>`,
`gift:catalog:<page>`. Поэтому кнопка из старого экрана подарка не может
создать обычный счёт на тариф покупателя. Подтверждение привязано к тарифу и
периоду; несовпадение с текущим меню отклоняется. Проверка платежа остаётся
общей (`pay:check:...`) и определяет подарок по `payment_type="gift"` в ответе.

Минимальный backend для подарков — commit `2cef7a7`
(`feat(gifts): add gift subscription checkout and activation`, схема `107`).
Правило публичных подарков и ответ `gift_plan_not_public` требуют backend с
commit `32690a9`; при более старом backend бот скрывает тарифы с
`is_public=false`, но полный запрет прямых устаревших запросов обеспечивает
только backend с этим commit. На DEV backend `3.0.0` проверены публичная
gift-квота и неразрушающий пользовательский сценарий бота; тарифов с
ограничением привилегии на DEV нет, поэтому live-проверка private-тарифа
остаётся операторской приёмкой. Реальная оплата и выдача кода также остаются
операторской приёмкой. Production-развёртывание выполняет оператор.

## Статусы проверки платежа

`PaymentCheckResponse.status`: `pending`, `processing`, `completed`,
`failed`, `wrong_amount`, `refunded`, `error`, `cooldown`. При `processing` (backend
`v1.8.0`+) оплата подтверждена провайдером и зачисляется: бот просит не
создавать новый платёж и проверить позже. При `completed` бот заново читает
профиль и показывает баланс или срок подписки, а для приостановленной
подписки — [состояние приостановки](api.md#профиль-пользователя). Статус `refunded`
показывается отдельным сообщением для cisPay и RollyPay: возврат уже изменил
баланс и, при необходимости, заморозил подписку на стороне backend.

Ответ ручной проверки может содержать аддитивное nullable-поле `reason`; оно
непустое только при `status="error"`. Бот не показывает машинный код:
`*_payment_amount_mismatch` и `*_payment_identity_mismatch` объясняют, что
данные полученной оплаты не совпали со счётом, зачисление приостановлено и
нужна поддержка, а `provider_check_failed` и `*_unknown_payment_status`
сообщают о сбое проверки у платёжной системы и повторной попытке. Отсутствующий,
`null` или неизвестный `reason` сохраняет прежнее сообщение об ожидании. Поле и
схема `109` добавлены backend commit `141f3bd`; commit `1f4b36b` закрепил в нём
стабильные машинные коды и очистку `reason` для терминальных ответов. Backend до
`141f3bd` поле не возвращает, а сборка на `141f3bd` без `1f4b36b` может вернуть
сырой текст, который бот считает неизвестным; проверка продолжает работать.

Для 2328 Pay статусы провайдера `cancel` и `aml_lock` оставляют платёж в
ожидании (`pending`): возможна поздняя оплата в сети или ручная проверка.
Бот не утверждает, что средства уже зачислены, и не объявляет поздний платёж
невозможным; окончательное зачисление или отказ выполняет backend.

Создание счёта Stars больше не использует отдельную квоту: резерв backend
фиксирует сумму, скидку и условия до выставления счёта, поэтому изменение
подписки на сообщество после резерва не меняет оплаченные условия.

