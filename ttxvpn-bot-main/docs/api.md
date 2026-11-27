# API

Каталог вызовов backend API, которые выполняет бот. Все запросы выполняются через `services/api.py`. Защищённые запросы содержат
`X-Internal-Key`; публичные запросы состояния backend доступны без отдельной
авторизации согласно контракту backend.

## Оглавление

- [Номера ошибок backend](#номера-ошибок-backend)
- [Пользователь и интерфейс](#пользователь-и-интерфейс)
- [Профиль пользователя](#профиль-пользователя)
- [Промопредложение сообщества Telegram](#промопредложение-сообщества-telegram)
- [Состояние и служебный обмен](#состояние-и-служебный-обмен)
- [Платежи](#платежи)
- [Платежи Moxin](#платежи-moxin)
- [Платежи 2328 Pay](#платежи-2328-pay)
- [Платежи cisPay](#платежи-cispay)
- [Статусы проверки платежа](#статусы-проверки-платежа)
- [Контракт отчёта об ошибках и предупреждениях](#контракт-отчёта-об-ошибках-и-предупреждениях)

## Номера ошибок backend

Каждый ответ backend с ошибкой содержит заголовок `X-Error-Number` (`E####`).
`services/api.py` проверяет формат, сохраняет номер в объекте ошибки и включает
его в безопасное техническое представление для логов. Пользовательские тексты
остаются локализованными и не зависят от номера; поддержка может сопоставить
номер со справочником backend `docs/error-codes.md`.

## Пользователь и интерфейс

- `POST /api/users` — регистрация или актуализация пользователя Telegram;
  при переходе по ссылке `/start c_<label>` бот передаёт необязательное поле
  `campaign_label`. Backend применяет атрибуцию только при создании аккаунта.
- `GET /api/users/{telegram_id}` — профиль и состояние подписки.
  Подпись текущего тарифа и приостановленная подписка — в
  [профиле пользователя](#профиль-пользователя).
- `GET /api/users/{telegram_id}/devices` — подключённые устройства.
- `GET /api/branding` — публичное название проекта из backend-настройки
  `name`. Бот использует его в новом приветствии и заголовках Telegram Stars;
  успешное значение кешируется в памяти процесса на 60 секунд, при ошибке
  используется последнее успешное значение. Если его ещё нет, бот показывает
  стандартное сообщение о недоступности backend и не подставляет локальный бренд.
  Бот `v1.9.0` требует backend-релиз с этим маршрутом и миграцией `089`,
  добавленными в commit `02aa0261aa6a0d4abaae816e9236b87e858eec1c`; backend
  обновляется первым. Bot `v1.10.0` также использует опциональный
  `public_origin` из ответа — первый допустимый HTTPS-origin backend-настройки
  `ALLOWED_ORIGINS`. Значение должно быть origin без path, query и
  credentials; пока backend не отдаёт поле, Bot использует `WEB_APP_URL`.
- `GET /api/branding/qr?data=<urlencoded>` — публичный PNG с брендированным
  QR-кодом ссылки подписки. Экран «Мой тариф» запрашивает изображение только
  по кнопке «Показать QR-код» и заменяет им меню без перерисовки, логотипов и
  изменения цветов; кнопка «Назад» возвращает экран тарифа. При сетевой ошибке
  или некорректном ответе меню остаётся, а пользователь получает уведомление;
  ошибка QR не блокирует экран. `data` ограничен 2048 символами.
- `PATCH /api/users/{telegram_id}/language` — язык интерфейса.
- `PATCH /api/users/{telegram_id}/settings` — режим «Не беспокоить».
- `POST /api/users/{telegram_id}/accept-terms` — принятие условий.
- `POST /api/users/{telegram_id}/bot-unblocked` — сброс признака блокировки.
- `POST /api/users/abuse/{alert_id}/action` — действие владельца по оповещению
  об абьюзе подписки. Бот передаёт `actor_telegram_id`, `action`
  (`ban`, `ban_period`, `reissue`, `dismiss`) и `duration_days` только для
  `ban_period`. Callback-кнопки backend-карточки `abuse:block:<id>`,
  `abuse:block7:<id>`, `abuse:block30:<id>`, `abuse:reissue:<id>` и
  `abuse:dismiss:<id>` преобразуются в эти действия; права и владельца
  проверяет backend. После успеха бот дописывает в исходную карточку действие
  и статус из ответа и убирает кнопки.
- `GET /api/plans?lang=ru|en&telegram_id=<id>` — каталог на языке интерфейса.
  Бот отправляет `telegram_id` во внутреннем запросе с `X-Internal-Key`;
  backend заполняет цену и скидку тарифа и периодов для этого пользователя.
  Параметр необязательный: без него сохраняется общий каталог. Он должен
  принадлежать существующему пользователю; запрос с cabinet-сессией
  одновременно с этим параметром запрещён. Бот использует поля
  `device_limit`, `device_limit_max`, `traffic_limit_bytes`,
  `location_categories` и `traffic_reset_mode`. Для совместимости со старым
  backend бот игнорирует `white_lists_enabled`, если поле ещё присутствует в
  ответе.
  Backend без поддержки параметра может вернуть общие цены. Формат Rich Message
  и правила выбора тарифа описаны в
  [дизайн-системе каталога](design-system/telegram-catalog.md).
- `POST /api/promo/apply` — промокод или реферальный код.

## Профиль пользователя

Ответы со схемой пользователя (`GET`/`POST`/`PATCH /api/users/...`,
`POST /api/payments/stars/*`, `POST /api/payments/balance/purchase`) содержат
nullable-поля, которые бот читает без требования к версии backend:

- `current_plan_display_name` — подпись текущего тарифа на языке аккаунта.
  Профиль показывает `current_plan_display_name`, затем `current_plan_name`,
  затем «отсутствует»; `current_plan_name` остаётся ключом тарифа.
- `subscription_frozen_at`, `subscription_frozen_seconds` — подписка
  приостановлена из-за отрицательного баланса (`subscription_status=inactive`,
  `subscription_expires_at=null`). Отсутствие поля или `null` означает, что
  подписка не приостановлена.
- `traffic_limit_bytes`, `traffic_reset_mode`, `traffic_reset_at` — лимит и
  плановая дата следующего сброса трафика. Экран «Мой тариф» показывает
  `global_monthly` как сброс 1-го числа месяца, `billing_cycle_monthly` — в
  дату оформления, и скрывает дату при `null` или неизвестном режиме. Дата
  означает ближайший запуск scheduler, а не подтверждение уже выполненного
  сброса.

Для приостановленной подписки профиль, экран «Мой тариф», список тарифов и
сообщения об успешной оплате показывают «Подписка приостановлена», число
сохранённых дней (`subscription_frozen_seconds / 86400` с округлением вверх) и
сумму, на которую нужно пополнить баланс до нуля. Если баланс уже не
отрицательный, бот сообщает, что подписка возобновится автоматически в течение
минуты. Возобновление и уведомления о заморозке выполняет backend.

## Промопредложение сообщества Telegram

Защищённые внутренние запросы используют `X-Internal-Key`:

- `GET /api/internal/promo/telegram-community?telegram_id=<id>` — настройки
  предложения и сохранённый статус подписки пользователя.
- `POST /api/internal/promo/telegram-community/check` с `telegram_id` —
  проверить подписку при `/start` или по кнопке.
- `POST /api/internal/promo/telegram-community/member-update` с `telegram_id`,
  настроенным строковым `chat_id`, `is_member` и Telegram `update_id` —
  передать изменение статуса участника.

Бот запрашивает `chat_member` у Telegram и пересылает только события из
сообщества, чей `chat_id` совпадает с настройкой из внутреннего API. Состояние
подписки и право на бесплатный тариф принадлежат backend. Ответы содержат
`benefits` с независимыми флагом скидки и настройкой бесплатной подписки
(`plan_id`, `duration_days`), а также `free_subscription_claim_status`:
`available`, `claimed`, `not_eligible` или `null`. Бот показывает результат
прямо в `/start` и после ручной проверки; backend не отправляет отдельные
сообщения об изменении статуса. Ответ без `benefits` совместим со старым
backend и отображается как скидочное предложение.

## Состояние и служебный обмен

- `GET /api/maintenance?lang=ru|en` — публичный maintenance mode.
- `GET /api/information/visibility` — видимость разделов информации.
- `GET /api/information/documents?lang=ru|en` — документы; бот выводит ссылку
  только из абсолютного HTTP(S) `url` ответа (backend `v1.5.1`+).
- `GET /api/system/status` — состояние Remnawave.
- `POST /api/system/heartbeat` — heartbeat процесса бота.
- `POST /api/system/version` — версия бота для update tracker.
- `POST /api/system/errors` — отчёт об ошибках бота.
- `POST /api/internal/auth/telegram/login-code/confirm` — fallback-вход.
- `GET /api/internal/payment-methods` — способы оплаты для бота. Кнопки
  используют настроенное имя для языка интерфейса: `display_name_ru` или
  `display_name_en`. Если оно пустое, бот берёт имя другого языка, затем
  канонический `display_name`, затем ключ метода. Порядок строк — backend
  `priority`.

## Платежи

- `POST /api/payments/subscription/quote` — квота подписки с `total`,
  скидочной ценой тарифа `plan_price` и победившим кодом скидки `promo_code`.
- `POST /api/payments/stars/topup` — пополнение через Telegram Stars.
- `POST /api/payments/stars/activate` — активация подписки через Stars с
  переданными из квоты `quoted_plan_price_rub` и `promo_code`.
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
- `POST /api/payments/balance/purchase` — списание с баланса.
- `POST /api/payments/device-addon/quote` — квота доплаты за устройства.
- `POST /api/payments/device-addon/purchase` — покупка дополнительных устройств.
- `POST /api/payments/device-addon/decrease` — планирование уменьшения лимита.
- `POST /api/payments/{provider}/check/{payment_id}?telegram_id=<id>` — проверка
  платежа (`heleket`, `platega`, `moxin`, `2328pay`, `cispay`) с внутренним
  ключом бота. Бот
  привязывает кнопку к владельцу платежа, проверяет блокировку пользователя и
  передаёт его Telegram ID. Backend (`v1.10.0`+) требует `telegram_id`,
  отвечает `404` на чужой платёж и запрещает проверку для заблокированного
  аккаунта до обращения к провайдеру или зачисления.

### Способы оплаты и подписи

Бот показывает способы оплаты плоским списком в порядке backend `priority`,
без промежуточного выбора провайдера. Пара `provider` + `method_key` входит в
callback и сохраняется до создания счёта. Новые кнопки используют канонические
ключи backend: `sbp`, `card_mir`, `crypto` и `stars`. Старые callback-кнопки
cisPay с `mir_card` или `card` нормализуются в `card_mir`; Platega
`ru_card` использовал тот же numeric id `11`, поэтому уже отправленные кнопки
продолжают работать как `card_mir`. Callback-кнопки Platega с удалёнными id
`3` (`erip`) и `12` (`world_card`) отклоняются без создания счёта.

| Провайдер | Ключи и id | Подпись кнопки |
|---|---|---|
| Platega | `sbp`→2, `card_mir`→11, `crypto`→13 | `display_name_ru/en` по языку |
| Moxin | `sbp`, `crypto` | `display_name_ru/en` по языку |
| 2328 Pay | `crypto` | `display_name_ru/en` по языку |
| Heleket | `crypto` | `display_name_ru/en` по языку |
| cisPay | `sbp`, `card_mir`, `crypto` | `display_name_ru/en` по языку |
| Telegram Stars | `stars` | `display_name_ru/en` по языку |

Если локализованное поле пустое, используются имя другого языка, затем
канонический `display_name`, затем ключ. Карточные способы принимают только
карты MIR. Зарезервированные подписи
`GOOGLE PAY`, `APPLE PAY`, `PAYPAL` и `ALIPAY` не выводятся, пока backend не
вернёт для них поддерживаемый способ оплаты.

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

## Статусы проверки платежа

`PaymentCheckResponse.status`: `pending`, `processing`, `completed`,
`failed`, `wrong_amount`, `refunded`, `error`, `cooldown`. При `processing` (backend
`v1.8.0`+) оплата подтверждена провайдером и зачисляется: бот просит не
создавать новый платёж и проверить позже. При `completed` бот заново читает
профиль и показывает баланс или срок подписки, а для приостановленной
подписки — [состояние приостановки](#профиль-пользователя).

Перед созданием Stars-инвойса бот запрашивает свежую квоту. Цена тарифа и
`promo_code` сохраняются в payload инвойса и передаются при активации, поэтому
изменение подписки на сообщество после выставления счёта не меняет его условия.

## Контракт отчёта об ошибках и предупреждениях

`POST /api/system/errors` принимает `service="bot"`, необязательные ISO-8601
`window_started_at` и `window_ended_at`, `counts`/`warning_counts` не более чем
с 200 ключами, `lines`/`warnings` до 5000 строк длиной до 8000 символов и
неотрицательный `dropped_lines`. Нужен хотя бы один из массивов
`lines`/`warnings`; прежний error-only payload остаётся совместимым. Тело
ограничено 2 MiB. Успешный ответ — `202 {"accepted": true}`. Бот отправляет
ошибки и предупреждения отдельными payload из независимых буферов.
