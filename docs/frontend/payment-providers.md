# Платёжные провайдеры
Контракты hosted checkout-провайдеров Anore, Moxin, 2328pay, cisPay и RollyPay: маршруты frontend proxy,
поля ответа, отображение суммы и ошибки. Общие группы маршрутов и страница
статуса платежа описаны в [API](api.md), настройки провайдеров в админке — в
[интеграционных настройках](admin-settings.md#платёжные-провайдеры).

## Оглавление

- [Валидация каталога и fail-closed dispatch](#валидация-каталога-и-fail-closed-dispatch)
- [Anore](#anore)
- [Moxin](#moxin)
- [2328pay](#2328pay)
- [cisPay](#cispay)
- [RollyPay](#rollypay)
- [Состояние hosted-счёта во frontend](#состояние-hosted-счёта-во-frontend)

## Валидация каталога и fail-closed dispatch

Каталог способов оплаты — внешний JSON, поэтому frontend валидирует его во
время выполнения, а не доверяет TypeScript-union. `fetchPublicPaymentMethods`
и `fetchBalancePaymentMethods` пропускают ответ через
`src/lib/payment-dispatch.ts`: не-массив, `null`, повреждённый JSON и
некорректные записи дают пустой список; неизвестные провайдеры, пары
provider/method вне backend-матрицы, legacy-ключи Platega и RollyPay-алиасы в
витрине отбрасываются. Публичная строка (`PaymentMethodsRow`) дополнительно
фильтрует методы сценарием `public`. Heleket показывается только при паре
`heleket/crypto` и наличии явной опции `USDT` в каталоге. Административные
списки исторических и отключённых методов не меняются.

Единое правило `planTopupDispatch` / `planPurchaseDispatch` /
`planShortfallDispatch` используется обоими экранами checkout с текущим
каталогом:

| Сценарий | Поддерживаемые пары | Stars |
|---|---|---|
| Обычное пополнение (`topup`) | `heleket/crypto`, `platega/sbp/card_mir/crypto`, `moxin/sbp/crypto`, `2328pay/crypto`, `cispay/sbp/card_mir/crypto`, `anore/sbp/card_mir/yoomoney/crypto`, `rollypay/sbp/card_mir/crypto` | Только без запроса счёта, deep link при наличии `BOT_USERNAME` |
| Покупка тарифа (`purchase`) | те же пары | Только без дополнительных устройств и carried-устройств |
| Подарок (`gift`) | те же пары, кроме Stars | Не предлагается и отклоняется планировщиком |
| Доплата (`shortfall`) | те же пары, кроме Stars | Не предлагается и отклоняется парсером BFF |
| Публичная витрина (`public`) | валидные пары backend-каталога | Отображается как поддерживаемый валидный метод |

Выбранный метод и выбранная опция Heleket должны присутствовать в актуальном
`paymentMethods`; устаревший выбор не создаёт запрос. Для Platega нет ветки
fallback: ключ проверяется как собственное свойство `PLATEGA_METHOD_IDS`
(`sbp`→`2`, `card_mir`→`11`, `crypto`→`13`), inherited/неизвестные/legacy-ключи
дают штатное локализованное сообщение/пустое состояние и **ноль** запросов
создания счёта. Heleket передаёт только явно выбранную USDT-опцию, без
подстановки `USDT` по умолчанию. RollyPay сохраняет собственные маршруты и
канонические ключи `sbp`/`card_mir`/`crypto`; BFF shortfall по-прежнему
канонизирует временные алиасы `card`/`mir_card`, но UI-каталог принимает только
канонические ключи. Неподдерживаемый RollyPay method никогда не уходит в
Platega или другой обработчик.

BFF-маршруты `platega` требуют явный `method_id` из `{2,11,13}` (отсутствие
больше не достигает backend-дефолта `2`), `heleket` — явную USDT-валюту;
невалидный JSON/поля отклоняются с `400 invalid_body` до upstream. Ответ
создания счёта с несовпадающим полем `provider` отклоняется интерфейсом;
shortfall-ответ обязан содержать ожидаемый `provider`. Backend остаётся
авторитетной границей и сам отклоняет отключённый между запросами метод;
клиентская проверка не обещает защиту от гонки с изменением backend-настроек.
Сессия, Turnstile, cooldown, quote/amount, gift hold, allowlist ошибок,
локализация RU/EN и проверка/история платежей сохранены.

## Anore

Anore — hosted checkout для разовых платежей в RUB: СБП, карты МИР, YooMoney
и криптовалюта. Технический ID провайдера — `anore`; frontend передаёт его в
путях, значениях `provider` и настройках без преобразования. Backend сам
создаёт счёт, ограничивает его выбранным способом и проверяет подписанные
webhook-события; браузер не вызывает webhook Anore.

| Метод | Значение `payment_method` | Отображение |
|---|---|---|
| СБП | `sbp` | SBP |
| Карты МИР | `card_mir` | CARD MIR |
| YooMoney | `yoomoney` | YOOMONEY |
| Криптовалюта | `crypto` | CRYPTO |

`card` и `mir_card` — временные серверные алиасы для `card_mir`; новый frontend
отправляет только канонический ключ. Anore принимает общий тип `card`, поэтому
магазин должен быть настроен на приём только карт МИР. Монету и сеть для
`crypto` плательщик выбирает на странице Anore; локальная сумма остаётся в RUB.

| Frontend proxy | Backend contract | Вход |
|---|---|---|
| `POST /api/cabinet/balance/topup/anore` | `POST /api/me/balance/topup/anore` | `amount` — положительная decimal строка с максимум двумя знаками, `payment_method=sbp/card_mir/yoomoney/crypto` |
| `POST /api/cabinet/subscription/purchase/anore` | `POST /api/me/subscription/purchase/anore` | `plan_id`, `period_id`, `payment_method`, необязательные `device_addon_quantity` и `is_gift` |
| `POST /api/cabinet/subscription/purchase/topup-shortfall` | `POST /api/me/subscription/purchase/topup-shortfall` | `payment_provider=anore`, выбранный `payment_method`; `payment_currency` не передаётся |
| `GET/PATCH /api/cabinet/admin/payment-providers/anore` | `GET/PATCH /api/admin/payment-providers/anore` | Режим, `shop_id`, write-only `api_key`/`webhook_secret`, webhook path и RU/EN шаблоны |

Ответ создания счёта содержит `payment_id`, `payment_uuid`, `payment_url`,
`transaction_id`, `order_id`, `method_key`, decimal строки `rub_amount`,
`display_amount`, `display_currency=RUB`, `markup_percent`,
`recreate_after_seconds` и nullable `expires_at`. Frontend переходит на
`/pay/{payment_uuid}`, открывает `payment_url` и использует общий status-check
маршрут; возврат со страницы Anore не подтверждает оплату.

Минимальные суммы способы оплаты больше не задают и локально не проверяют:
администратор управляет только наценкой и названиями, а устаревшее поле
`min_amount_rub` возвращается backend как `0`. Если провайдер явно отклонил
счёт из-за слишком маленькой суммы, backend отвечает
`400 payment_amount_below_minimum`; интерфейс показывает локализованное
предложение увеличить сумму или выбрать другой способ и не повторяет запрос
автоматически. Неоднозначный ответ провайдера не означает, что счёт не
создан: интерфейс сообщает, что создание счёта не подтверждено, и советует
проверить историю или обратиться в поддержку, не создавая новый счёт сразу.

Ошибки показываются локализованно: `anore_not_configured` и
`anore_configuration_error` — как неполная настройка, `payment_provider_disabled`
и `payment_method_disabled` — как выключенный способ, подтверждённое
отклонение суммы, `payment_provider_error`, `remnawave_unavailable` и
`429 cooldown:<seconds>` — как у остальных hosted-провайдеров. Неизвестные
детали ответа Anore не передаются в браузер; маршруты создания фильтруют
`detail` по allowlist (включая `account_changed_retry`), общий shortfall
сохраняет безопасный backend detail.

Настройка выполняется в «Коммерция → Платёжные провайдеры»: числовой
`shop_id` (`1..2147483647`), write-only `api_key` с префиксом `an_` и
write-only `webhook_secret`. `merchant_id`, публичный/кассовый ключ и время на
оплату для Anore не отправляются; backend отвечает `anore_uses_shop_id` или
`invalid_payment_provider_field`. Бейдж `ready` проверяет только локальные
credentials: ключ `an_`, непустой секрет и положительный Shop ID; доступность
API Anore и регистрацию callback он не подтверждает. По умолчанию webhook path
— `/api/anore`; в кабинете Anore нужно отключить identity enforcement и
`franchiseMode`, иначе backend вернёт `anore_configuration_error`.

Для методов Anore в «Коммерция → Платёжные методы» доступны пары
`anore/sbp`, `anore/card_mir`, `anore/yoomoney` и `anore/crypto`. Публичные
названия приходят из `display_name_ru`/`display_name_en`; YooMoney — новый
канонический ключ `yoomoney`. Backend контракта — commit `2a9a43f` (schema
`108`) или потомок; он обновляется первым. Реальная оплата с подтверждением
средств требует тестовых/боевых ключей Anore и проверяется отдельно.

## Moxin

Moxin — пользовательское имя провайдера с техническим идентификатором
`moxin`: он сохраняется в значениях `provider`, путях API, ключах переводов
и настроек. До backend-миграции `101` идентификатор назывался `datagio`;
миграция переименовала существующие записи и секреты, поэтому frontend
использует только `moxin`. Стандартные названия методов переименовывает
backend (миграция `083`); собственные названия методов не меняются.

| Frontend proxy | Backend contract | Вход |
|---|---|---|
| `POST /api/cabinet/balance/topup/moxin` | `POST /api/me/balance/topup/moxin` | `amount` — положительная decimal строка с максимум двумя знаками, `method_key=sbp/crypto` |
| `POST /api/cabinet/subscription/purchase/moxin` | `POST /api/me/subscription/purchase/moxin` | `plan_id`, `period_id`, `method_key=sbp/crypto`, необязательный `device_addon_quantity` |
| `POST /api/cabinet/subscription/payment/moxin/{id}/check` | `POST /api/me/subscription/payment/moxin/{id}/check` | Без тела |
| `GET/PATCH /api/cabinet/admin/payment-providers/moxin` | `GET/PATCH /api/admin/payment-providers/moxin` | Shop ID, write-only ключи (включая `cash_key`), `payment_timeout_minutes`, webhook path и RU/EN шаблоны; ответ содержит `auth_mode` и `ready` |

Создание возвращает `payment_id`, `payment_url`, `payment_link_id`, nullable
`qr_data`, `provider=moxin`, `method_key`, decimal **строки** `rub_amount`,
`display_amount`, `markup_percent`, `display_currency=RUB`, а с backend `v1.9.0`
также nullable `expires_at` (RFC3339 со смещением). Сумма счёта
показывается в рублях и в английском интерфейсе. QR открывает hosted checkout,
а не банковский QR или адрес кошелька; окончательные способ, монета и сеть
выбираются на странице Moxin, где комиссия магазина может изменить сумму.

Для shortfall используется существующий маршрут с `payment_provider=moxin`
и `payment_method=sbp/crypto`; `payment_currency` не передаётся. Ответ shortfall
сохраняет числовые суммы. Frontend не подменяет выбранный provider другим и
не повторяет создание счёта автоматически после timeout. Возврат с сайта
провайдера не означает оплату: подтверждение приходит только из status check.
JSON `status=cooldown` с `retry_after` задаёт задержку проверки. Прежний
provider-specific proxy передаёт нормализованный HTTP `Retry-After`, но
актуальный UUID check обычного `429` его теряет: браузер использует 5 секунд.
Turnstile challenge сохраняет отдельный контракт. После
`completed` обновляются данные страницы, включая баланс, подписку и историю.
После shortfall интерфейс подтверждает оплату, не обещая оформление тарифа:
если автоматическая покупка не состоялась, средства сохраняются на балансе.

Ошибки Moxin показываются локализованно: подтверждённое отклонение суммы,
выключенный метод, неполная конфигурация (`moxin_not_configured`,
`moxin_configuration_error`), ошибка платёжной системы или недоступность
подписок. Маршруты создания Moxin фильтруют details по известным кодам
(включая `account_changed_retry`); общий shortfall передаёт backend detail без
такого фильтра. Существующие проверки авторизации, maintenance и Turnstile
сохраняются.

### Подготовка callback и включение

Перед включением Moxin нужны настроенный одобренный магазин, Shop ID,
аккаунтные ключи pk/sk или кассовый ключ `dg_live_`, webhook secret `whsec_`
и доступный публичный HTTPS callback. С frontend `v1.9.0` и backend `v1.9.0`
готовность показывает backend (`ready`). Инфраструктурная задача
по callback остаётся в read-only legacy `/opt/ttxvpn-backend/INFRA_SYNC.md`:
текущий
`webhook_base_url` не считается проверенным только по наличию в настройках.
Путь должен доходить до backend с исходными байтами JSON и заголовками подписи,
без авторизации кабинета, Turnstile и перенаправлений. После настройки
проводится контрольная оплата с проверкой одного зачисления и обновления
баланса/подписки/истории. Frontend-проверки используют изолированный backend
и не создают реальные платёжные ссылки. Методы не включаются автоматически.
Бот после `v1.4.0` показывает методы Moxin (`sbp`, `crypto`) и 2328pay
(`crypto`) и создаёт по ним счета, поэтому после его развёртывания методы
могут иметь область `bot` или `both`. Пока работает бот `v1.4.0` или старше,
методы Moxin и 2328pay создаются с областью `site`.

## 2328pay

Название и технический ID провайдера — `2328pay`, одинаковые во frontend и
backend (backend с миграцией `085`). Frontend передаёт ID, provider-поля
ответов и стабильные коды ошибок `2328pay_*` без преобразования. Прежний ID
`pay2328` backend больше не принимает: с backend без миграции `085` создание
счёта и настройки 2328pay завершаются общей ошибкой, остальные провайдеры
работают.

2328pay принимает только криптовалюту: метод `2328pay/crypto`, монету и сеть
плательщик выбирает на странице 2328pay. Frontend не передаёт `method_key`,
монету или сеть.

| Frontend proxy | Backend contract | Вход |
|---|---|---|
| `POST /api/cabinet/balance/topup/2328pay` | `POST /api/me/balance/topup/2328pay` | `amount` — положительная decimal строка, до 10 цифр целой части и 2 знаков |
| `POST /api/cabinet/subscription/purchase/2328pay` | `POST /api/me/subscription/purchase/2328pay` | `plan_id`, `period_id`, необязательный `device_addon_quantity` |
| `GET/PATCH /api/cabinet/admin/payment-providers/2328pay` | `GET/PATCH /api/admin/payment-providers/2328pay` | write-only `merchant_id` (UUID проекта) и `api_key`, `payment_timeout_minutes`, `enabled`, webhook path и RU/EN шаблоны; ответ содержит configured-флаги и `ready` |

Создание возвращает `payment_id`, локальный `payment_uuid` (адрес страницы
`/pay/{payment_uuid}`), `provider_uuid` счёта в 2328pay (для навигации не
используется), `payment_url`, nullable `qr_data`, `provider=2328pay`,
`method_key=crypto`, decimal строки `rub_amount` и `markup_percent`, nullable
`display_amount`/`display_currency`, nullable `expires_at` и
`recreate_after_seconds`. Пока монета не выбрана, сумма плательщика неизвестна:
страница платежа не показывает строку суммы и не оценивает её по рублёвой
сумме. После выбора направления сумма показывается в валюте плательщика
(`12.3456 USDT`) без пересчёта.

Shortfall использует существующий маршрут с `payment_provider=2328pay` и
`payment_method=crypto`; `payment_currency` не передаётся. Статус проверяется
общими `GET /api/me/payments/{payment_uuid}` и
`POST /api/me/payments/{payment_uuid}/check` (и админскими аналогами) с
прежними состояниями `pending`/`processing`/`completed`/`failed`/`wrong_amount`.
Возврат со страницы 2328pay оплату не подтверждает.

Ошибки показываются локализованно: `2328pay_not_configured` и
`2328pay_configuration_error` — как неполная настройка, `payment_provider_disabled`
и `payment_method_disabled` — как выключенный способ, `payment_provider_error`,
подтверждённое отклонение суммы, `remnawave_unavailable` и задержка повторного
счёта — как у остальных провайдеров. Отдельные маршруты создания 2328pay не
передают произвольные details, но сохраняют allowlist-коды, включая
`account_changed_retry`; общий shortfall возвращает backend detail без фильтра.

В настройках `payment_timeout_minutes` — целое `5..1440`, пустое поле отправляет
`null` (60 минут), неизменённое значение не отправляется. UUID проекта и формат
ключа проверяются до запроса; backend дополнительно отклоняет их кодом
`invalid_payment_provider_secret`, а срок больше 1440 — `invalid_payment_timeout`.
Подпись webhook проверяется тем же `api_key`, отдельного webhook secret нет.

### Подготовка webhook и включение

2328pay во frontend `v1.13.0` требует backend с миграцией `085` (backend `v1.15.0`). Со старым backend провайдер 2328pay отсутствует в
меню «Платёжные провайдеры», если его нет в ответе списка, а создание счёта
и сохранение метода `2328pay/crypto` завершаются общей ошибкой. Остальные
провайдеры работают. Перед включением в админке заполняются UUID проекта и API-ключ,
в проекте 2328pay указывается webhook URL (`webhook_base_url` + `webhook_path`),
затем создаётся метод `CRYPTO` с провайдером 2328pay и проводится
контрольная оплата. Реальная оплата с подтверждением в блокчейне остаётся
проверкой оператора после настройки учётных данных.

С `v1.13.0` frontend и backend используют один технический ID `2328pay`
(backend-миграция `085`), включая маршруты `/api/cabinet/**/2328pay` и
upstream-маршруты; преобразования ID во frontend нет. Сохранённый
webhook-путь по умолчанию backend переводит с `/api/pay2328` на
`/api/2328pay`; путь, изменённый администратором, сохраняется. После
обновления проверьте путь в настройках 2328pay и webhook URL в проекте
2328pay.

## cisPay

Технический ID провайдера — `cispay`; минимальная версия backend указана в
[таблице совместимости](backend-compatibility.md#минимальные-версии-frontend).
Настройки и методы оплаты загружаются из backend:
`cispay/sbp`, `cispay/card_mir` и `cispay/crypto`. Для каждого метода отдельно
задаются scope, наценка, порядок, название и включённое состояние; минимальную
сумму определяет сам провайдер. Публичное название метода берётся из настроенных RU/EN имён
(`display_name_ru`/`display_name_en`) по языку интерфейса: например,
«СБП QR-код» в русском и «SBP QR» в английском. Пустое имя локали откатывается
к каноническому `display_name`, затем — к ключу метода. `cispay/crypto` —
оплата USDT, но монету и сеть выбирает сам пользователь на странице cisPay.

| Frontend proxy | Backend contract | Вход |
|---|---|---|
| `POST /api/cabinet/balance/topup/cispay` | `POST /api/me/balance/topup/cispay` | `amount` — положительная decimal строка до двух знаков; `payment_method=sbp/card_mir/crypto` |
| `POST /api/cabinet/subscription/purchase/cispay` | `POST /api/me/subscription/purchase/cispay` | `plan_id`, `period_id`, `payment_method=sbp/card_mir/crypto`, необязательный `device_addon_quantity` |
| `POST /api/cabinet/subscription/purchase/topup-shortfall` | `POST /api/me/subscription/purchase/topup-shortfall` | `payment_provider=cispay`, выбранный `payment_method`; `payment_currency` не передаётся |
| `GET/PATCH /api/cabinet/admin/payment-providers/cispay` | `GET/PATCH /api/admin/payment-providers/cispay` | Write-only `merchant_id` (UUID магазина) и `api_key` (`cis_sec_…`), `enabled`, webhook path и RU/EN шаблоны |

Ответ создания содержит `payment_id`, `payment_uuid`, `payment_url`,
`transaction_id`, `order_id`, `method_key`, decimal строки `rub_amount`,
`display_amount`, `display_currency`, `markup_percent` и
`recreate_after_seconds`. Для `sbp` и `card_mir` `display_currency=RUB`; для
`crypto` backend возвращает рассчитанные cisPay `display_amount` и
`display_currency=USD`. Страница `/pay/{payment_uuid}` показывает сумму в этой
валюте, а не пересчитывает её в рубли. Frontend сохраняет HTTPS-ссылку,
переходит на `/pay/{payment_uuid}` и использует общий status-check поток.
Возврат со страницы cisPay не подтверждает оплату; источником состояния
остаётся backend.

Backend передаёт в cisPay выбранный способ: `sbp` открывает форму СБП,
`card_mir` — форму `CARD`, `crypto` — форму оплаты USDT. Hosted checkout не
показывает второй выбор метода и для crypto сам предлагает доступные сети.
API cisPay не позволяет ограничить бренд карты, поэтому магазин должен быть
настроен на приём только MIR. Локальный минимум суммы не задаётся: если
провайдер явно сообщает о слишком маленькой сумме, backend преобразует ответ в
`400 payment_amount_below_minimum`, а интерфейс предлагает изменить сумму или
выбрать другой способ. Неоднозначный результат создания счёта не разрешает
повторное создание вслепую.

Настройки доступны в карточке провайдера; поля merchant ID и API key никогда
не заполняются из ответа. Бейдж `ready` означает только локально проверенные
credentials: он не подтверждает доступность cisPay API или регистрацию
webhook. По умолчанию webhook path — `/api/cispay`; публичный URL задаётся как
`webhook_base_url` из настроек платежей плюс этот путь. Webhook использует
подпись HMAC-SHA256 исходного тела с тем же API key и заголовок `X-Signature`.

Ошибки `cispay_not_configured` и `cispay_configuration_error` показываются как
неполная настройка; `payment_provider_disabled` и `payment_method_disabled` —
как выключенный способ; подтверждённое отклонение суммы, превышение максимума
и `payment_provider_error` имеют общие локализованные сообщения. Маршруты
создания сохраняют allowlist-коды, включая `account_changed_retry`. Ответ
`429 cooldown:<seconds>` сохраняется как задержка повторной попытки. Реальные
платёжные транзакции в автоматических проверках не создаются.


## RollyPay

RollyPay — hosted checkout для разовых рублёвых платежей: СБП, карты МИР и
криптовалюта. Технический ID провайдера — `rollypay`; отображаемое имя —
`RollyPay`. Backend создаёт счёт, проверяет подписанные webhook-события и
подтверждает оплату отдельным запросом к RollyPay; браузер не вызывает webhook.

| Метод | Значение `payment_method` | Отображение |
|---|---|---|
| СБП | `sbp` | SBP |
| Карты МИР | `card_mir` | CARD MIR |
| Криптовалюта | `crypto` | CRYPTO |

`card` и `mir_card` — временные алиасы для `card_mir`; новый код отправляет
только канонический ключ. RollyPay принимает общий метод `card`, поэтому касса
должна быть настроена на приём только карт МИР. Для `crypto` монету и сеть
выбирает плательщик на странице RollyPay; сумма остаётся в RUB.

| Frontend proxy | Backend contract | Вход |
|---|---|---|
| `POST /api/cabinet/balance/topup/rollypay` | `POST /api/me/balance/topup/rollypay` | `amount` — положительная decimal строка с максимум двумя знаками, `payment_method=sbp/card_mir/crypto` |
| `POST /api/cabinet/subscription/purchase/rollypay` | `POST /api/me/subscription/purchase/rollypay` | `plan_id`, `period_id`, `payment_method`, необязательные `device_addon_quantity` и `is_gift` |
| `POST /api/cabinet/subscription/purchase/topup-shortfall` | `POST /api/me/subscription/purchase/topup-shortfall` | `payment_provider=rollypay`, выбранный `payment_method` |
| `GET/PATCH /api/cabinet/admin/payment-providers/rollypay` | `GET/PATCH /api/admin/payment-providers/rollypay` | Режим, write-only `api_key`/`webhook_secret`, webhook path и RU/EN шаблоны |

Ответ создания счёта содержит `payment_id`, `payment_uuid`, `payment_url`,
`transaction_id`, `order_id`, `method_key`, decimal строки `rub_amount`,
`display_amount`, `display_currency=RUB`, `markup_percent`,
`recreate_after_seconds` и nullable `expires_at`. Frontend переходит на
`/pay/{payment_uuid}`, открывает `payment_url` и использует общий
status-check маршрут; возврат со страницы RollyPay не подтверждает оплату.
Ручная проверка может вернуть `reason`: `rollypay_payment_amount_mismatch`,
`rollypay_payment_identity_mismatch`, `rollypay_unknown_payment_status` или
`provider_check_failed`; известные коды показываются локализованно, остальные
сохраняют общее сообщение.

Минимальные суммы способы оплаты локально не задают и не проверяют: источник
минимума — backend, устаревшее `min_amount_rub` приходит как `0`. Явный отказ
провайдера по минимальной сумме приходит как `400 payment_amount_below_minimum`
и показывается предложением увеличить сумму или выбрать другой способ;
неоднозначный ответ не трактуется как отсутствие счёта и не повторяется
автоматически. `rollypay_not_configured` и `rollypay_configuration_error` —
неполная настройка, `payment_provider_disabled`/`payment_method_disabled` —
выключенный способ, `payment_provider_error` и `429 cooldown:<seconds>` — как у
остальных hosted-провайдеров.

Настройка: `api_key` с префиксом `rpk_` или без него и write-only `webhook_secret`
(`signing_secret` кассы). `merchant_id` отклоняется с
`rollypay_uses_api_key`; неверные значения дают `invalid_rollypay_api_key` или
`invalid_rollypay_webhook_secret`. Бейдж `ready` проверяет только локальные
credentials, а не доступность API. По умолчанию webhook path — `/api/rollypay`;
`callback_url` в кабинете RollyPay должен указывать на
`webhook_base_url + webhook_path`. Методы в админке: `rollypay/sbp`,
`rollypay/card_mir`, `rollypay/crypto`. Реальная оплата требует credentials
RollyPay и проверяется отдельно.

## Состояние hosted-счёта во frontend

Проверки и общий маршрут платежа описаны в [API платежей](api/payments.md#страница-статуса-платежа-и-баланс-пользователя-в-админке).
При ошибке создания `429` timing нормализуется до фильтрации Moxin detail;
Turnstile challenge имеет приоритет. `recreate_after_seconds` заменяет обычную
60-секундную задержку после успешного создания, включая явный ноль.
Состояние cooldown и per-tab ссылка принадлежат `PaymentFlowProvider`,
polling и статус — `/pay/{payment_uuid}`. Фаза processing не вычисляется локально.
Ручная проверка может вернуть локализованную причину из аддитивного `reason`:
`*_payment_amount_mismatch` сообщает о расхождении суммы и удержании
зачисления, `provider_check_failed` — о сбое проверки у провайдера. Причина
сохраняется на время cooldown и неизвестной ошибки, снимается после
определённого ответа провайдера; нераспознанный статус проверки причину не
скрывает. `null`, отсутствующее или неизвестное значение оставляет прежний
текст. Машинный код не показывается.

Moxin `expires_at` принимается только в RFC3339 с timezone offset. Когда
countdown достигает нуля, ссылка/QR скрываются, polling продолжается:
источником итогового статуса остаётся backend. Ошибки не запускают повторное
создание счёта. Поддержка из платёжного потока открывается с категорией `billing`.
