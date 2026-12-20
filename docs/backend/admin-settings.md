# Административные настройки

Настройки, которые хранятся в PostgreSQL и меняются через админ-панель:
endpoints, правила секретных полей и поведение отдельных разделов. Все
endpoints требуют административную JWT-сессию.

## Оглавление

- [Бренд проекта](#бренд-проекта)
- [Remnawave](#remnawave)
- [Cloudflare Turnstile](#cloudflare-turnstile)
- [Настройка платежей](#настройка-платежей)
- [Партнёрская программа](#партнёрская-программа)
- [Способы оплаты](#способы-оплаты)
- [Moxin](#moxin)
- [OpenID](#openid)
- [Бот](#бот)
- [Резервное копирование](#резервное-копирование)

## Разделы

| Раздел | Endpoint |
|---|---|
| Бренд проекта | `GET/PATCH /api/admin/settings/branding`, `POST /api/admin/settings/branding/logo`, `POST /api/admin/settings/branding/font` |
| Уведомления | `GET/PATCH /api/admin/settings/notifications` |
| Технический Telegram-бот | `GET/PATCH /api/admin/settings/telegram` |
| S3-хранилище, совместимость со старой панелью | `GET/PATCH /api/admin/settings/s3` |
| Резервное копирование | `/api/admin/backups/*`: политика, хранилища, задания и файлы |
| Обновления и GitHub | `GET/PATCH /api/admin/settings/updates` (единый проект и статусы версий — [релизы](../releases.md)) |
| Cloudflare Turnstile | `GET/PATCH /api/admin/settings/turnstile` |
| Настройка платежей | `GET/PATCH /api/admin/settings/payments` |
| Партнёрская программа | `GET/PATCH /api/admin/settings/referral` |
| Бот | `GET/PATCH /api/admin/settings/bot` |
| OpenID | `GET /api/admin/auth-providers`, `PATCH /api/admin/auth-providers/{provider}` |
| Платежные credentials | `GET/PATCH /api/admin/payment-providers/{provider}` |
| Способы оплаты | `GET/POST/PATCH/DELETE /api/admin/payment-methods`, `PATCH /api/admin/payment-methods/order` |
| Кампании | `GET/POST/PATCH/DELETE /api/admin/campaigns/*` |
| Сотрудники и роли | `GET/POST/PATCH/DELETE /api/admin/employees/*` ([сотрудники и роли](staff-roles.md)) |
| Remnawave | `GET/PATCH /api/admin/remnawave/settings` |

Для секретных полей используются правила:

- отсутствие поля в PATCH — значение не менять;
- пустое значение — удалить секрет;
- секрет никогда не возвращается обратно;
- ответ содержит только `configured`/`status`;
- изменение фиксируется вместе с ID администратора.

## Бренд проекта

`GET/PATCH /api/admin/settings/branding`, `POST /api/admin/settings/branding/logo`
и `POST /api/admin/settings/branding/font` требуют административную JWT-сессию.
Настройки сохраняются в PostgreSQL и доступны всем backend workers.

Ответ GET/PATCH и обеих загрузок имеет вид:

```json
{
  "name": "VPN PROJECT",
  "logo_source_url": null,
  "logo_revision": null,
  "theme": "auto",
  "background": "off",
  "accent_color": "#7f1d1d",
  "accent_mid_color": "#670000",
  "accent_bright_color": "#dc2626",
  "font": "geist-sans",
  "custom_font_revision": null,
  "custom_font_name": null,
  "support_url": null,
  "news_channel_url": null,
  "updated_at": null
}
```

`PATCH` принимает любое сочетание полей `name`, `logo_source_url`, `theme`,
`background`, `accent_color`, `accent_mid_color`, `accent_bright_color`,
`font`, `support_url` и `news_channel_url`:

- `name` обрезается по краям; после обрезки требуется 1–80 символов без
  управляющих символов. По умолчанию — `VPN PROJECT`; миграция `102` заменяет
  этим значением только прежнее стандартное `TWENTUR VPN`, не трогая
  пользовательское имя.
- `theme` принимает `auto`, `light` или `dark`; `background` — `off`,
  `starfield` или `constellation`; `font` — `geist-sans`, `geist-mono`,
  `geist-serif`, `geist-pixel` или `custom`. Неизвестные значения отклоняются
  кодами `invalid_brand_theme`, `invalid_brand_background` и
  `invalid_brand_font` (`422`).
- `accent_color`, `accent_mid_color`, `accent_bright_color` принимаются только
  как `#rrggbb` и сохраняются в нижнем регистре. Неверный формат возвращает
  `422 invalid_brand_accent`.
- `font=custom` требует уже загруженный шрифт, иначе возвращается
  `422 custom_font_missing`. Байты шрифта в PATCH не принимаются.
- `logo_source_url` должен быть HTTPS URL без credentials длиной до 2048
  символов. Backend загружает и проверяет изображение при сохранении: DNS
  привязывается к публичному IP, каждый redirect проверяется заново, а ответ
  ограничен 5 MiB и таймаутом. URL никогда не загружается повторно при чтении.
- `support_url` и `news_channel_url` принимают только абсолютный `https://`
  URL с хостом `t.me` или `telegram.me`, без credentials, порта и fragment, с
  непустым путём и длиной до 256 символов; пробелы по краям обрезаются.
  Неверное значение возвращает `422 invalid_brand_support_url` или
  `invalid_brand_news_url`, явный `null` очищает ссылку. Эти поля попадают в
  публичный `GET /api/branding`, чтобы frontend и бот не дублировали адреса в
  своей конфигурации.
- Передача `logo_source_url: null` очищает логотип. `POST .../logo` принимает
  multipart-поле `file`, заменяет URL-источник и сохраняет `logo_source_url: null`.

Загрузки логотипа и URL-источники принимают только PNG, JPEG и WebP размером до
5 MiB и разрешением не более 4096×4096. Backend декодирует изображение, удаляет
метаданные и сохраняет нормализованные PNG-байты в БД. `logo_revision` монотонно
меняется при каждой операции замены или очистки логотипа; имя меняется
независимо. Публичное чтение отдаёт только текущую ревизию, а устаревшая ссылка
получает `404`.

`POST .../font` принимает multipart-поле `file` только с WOFF2 до 2 MiB,
проверяет сигнатуру `wOF2`, сохраняет точные байты, увеличивает
`custom_font_revision_counter`, записывает безопасное имя файла в
`custom_font_name` (до 120 символов) и атомарно включает `font=custom`.
Слишком большой файл возвращает `413 font_file_too_large`, другой формат —
`422 unsupported_font_format`. Публичный
`GET /api/branding/font?revision=<номер>` отдаёт `font/woff2` с
`Cache-Control: no-store` и `X-Content-Type-Options: nosniff`; устаревшая
ревизия получает `404 brand_font_not_found`.

Коды ошибок бренда: `invalid_brand_name`, `invalid_logo_url`,
`unsupported_logo_image`, `logo_source_unavailable`,
`invalid_brand_theme`, `invalid_brand_background`, `invalid_brand_accent`,
`invalid_brand_font`, `invalid_brand_support_url`, `invalid_brand_news_url`,
`custom_font_missing`, `unsupported_font_format` (`422`),
`logo_file_too_large`, `font_file_too_large` (`413`). При ошибке загрузки URL
не сохраняется ни имя, ни логотип из того же PATCH. ID администратора,
изменившего настройку, записывается в `updated_by_user_id`.

## Remnawave

`PATCH /api/admin/remnawave/settings` является частичным: URL и API-ключ можно
сохранить или очистить по отдельности. Неполная конфигурация сохраняется без
запроса к Remnawave, поэтому временная недоступность панели не блокирует
исправление настроек. Когда URL и ключ заполнены и изменяются, backend
проверяет выбранную Subscription Page; ошибки панели возвращаются как `502`.
При смене URL на другой адрес, когда ключ уже сохранён, API-ключ нужно передать
в том же запросе: иначе backend отвечает `422 remnawave_api_key_required` и не
отправляет сохранённый ключ на новый адрес.

API-ключ должен разрешать чтение профилей и их обновление: минимальная пара —
`users:read` + `users:update`; также подходят `users:read` + `users:write`,
`users:*` или `*`. Одного `users:update` или `users:write` без чтения
недостаточно. Для `EXPIRED`/`LIMITED` backend сначала использует
`POST /users/{id}/actions/disable`; право `users:disable` ускоряет этот путь, но
не заменяет update-право для очистки сквадов. Без него применяется
документированный переход `ACTIVE -> DISABLED` двумя PATCH. Уже `DISABLED`
профиль с пустыми сквадами повторно не изменяется.

## Cloudflare Turnstile

`GET/PATCH /api/admin/settings/turnstile` управляет режимом проверки:

- `mode`: `disabled`, `on_rate_limit` или `always`;
- `scope`: `user_interface` или `global`;
- `cooldown_minutes`: от 1 до 1440, по умолчанию 10;
- `telegram_mini_app_enabled`: включать ли обязательную проверку Turnstile для
  Telegram Mini App в режиме `always`; по умолчанию `false`;
- `site_key`: публичный ключ виджета;
- `secret_key`: секретный ключ только в PATCH, значение никогда не возвращается.

Ответ содержит `secret_key_configured` и статус `disabled`, `incomplete` или
`ready`. Неполная конфигурация сохраняется, но не включается в обработке
запросов до появления обоих ключей.

Frontend получает публичную конфигурацию через
`GET /api/security/turnstile/config`. Secret Key вводится только в этой панели
и хранится в `application_secrets` с шифрованием категории `integrations`.

Пароль архивов хранится в категории `storage` и возвращается только как флаг;
его настройка описана в [резервном копировании](#резервное-копирование).

## Настройка платежей

`GET/PATCH /api/admin/settings/payments` возвращает и изменяет:

- `webhook_base_url` — HTTP(S) base URL для callback платёжных провайдеров;
- `check_interval_minutes` — интервал автоматической проверки pending-платежей,
  от 1 до 1440 минут;
- `check_max_hours` — максимальный возраст pending-платежа до автоматического
  завершения с ошибкой, от 1 до 720 часов;
- `check_cooldown_seconds` — минимальный интервал ручной проверки, от 0 до
  86400 секунд;
- `recreate_cooldown_seconds` — минимальный интервал создания нового платежа,
  от 0 до 86400 секунд; `0` отключает это ограничение;
- `balance_topup_max_amount` — максимальная сумма пополнения баланса, от 1 до
  `2147483647`.

Значения по умолчанию: `https://payment.example.com`, `10`, `24`, `60`, `60` и
`1000000` соответственно. PATCH является частичным: отсутствующее поле не
изменяется. `webhook_base_url` не принимает query, fragment или credentials.

## Партнёрская программа

`GET/PATCH /api/admin/settings/referral` управляет глобальными значениями:

- `cashback_percent` — процент кэшбэка рефереру, от 0 до 100 с двумя знаками
  после запятой;
- `bonus_min_topup` — минимальная сумма первого пополнения для бонуса;
- `referrer_bonus` — бонус пользователю, который пригласил реферала;
- `referred_bonus` — бонус приглашённому пользователю.

Значения по умолчанию: `10.0`, `100`, `30`, `30`. Настройки читаются из БД при
расчёте каждого вознаграждения и поэтому применяются сразу во всех worker’ах.

Исключения для конкретного пользователя задаются через
`GET/PATCH /api/admin/users/{user_id}/referral-settings`:

```json
{
  "user_id": 42,
  "overrides": {
    "cashback_percent": null,
    "bonus_min_topup": 500,
    "referrer_bonus": null,
    "referred_bonus": 50
  },
  "effective": {
    "cashback_percent": 10.0,
    "bonus_min_topup": 500,
    "referrer_bonus": 30,
    "referred_bonus": 50
  }
}
```

В PATCH отсутствие поля сохраняет override, а явное `null` сбрасывает его и
возвращает наследование глобального значения. При расчёте вознаграждения
cashback и `referrer_bonus` берутся из настроек реферера; порог первого
платежа и `referred_bonus` — из настроек приглашённого пользователя.

Кабинет получает приглашённых и операции через
`GET /api/me/referral/invited` и `GET /api/me/referral/operations`. Для аккаунтов
Google, Yandex, Discord и GitHub вместо отсутствующего `telegram_id` используется
имя OpenID-профиля или email с маскировкой локальной части.

Пользовательский реферальный код задаётся `PATCH /api/me/referral/code`:
3–20 символов `A-Z0-9`, которые приводятся к верхнему регистру. Префикс `login`
зарезервирован за подтверждением входа на сайт из Telegram: новое значение,
начинающееся с `login` без учёта регистра, отклоняется с HTTP 200,
`success=false`, `reason=invalid_format`, а текущий код не меняется. Повторная
отправка уже сохранённого кода и возврат к исходному коду остаются
идемпотентными; выданные ранее коды правило не переименовывает.

Привязка проверяет прежнюю привязку и первый платёж по актуальным данным под
блокировкой пользователя. Завершённая положительная внешняя оплата закрывает
привязку даже до обработки реферального вознаграждения; параллельный запрос
получает `success=false`, `reason=topup_locked`, а существующая привязка не
заменяется.

Учитываются только завершённые оплаты через платёжные системы (Heleket,
Platega, Moxin, 2328 Pay, cisPay, Anore, Telegram Stars): пополнение баланса и
прямая покупка тарифа. Покупки
с баланса, выданные администратором подписки и промокоды в программу не
попадают, поэтому одно поступление денег не даёт cashback дважды. Бонус за
первое пополнение выплачивается один раз на приглашённого пользователя — за
первую учтённую оплату при достижении порога; последующие оплаты дают только
cashback. При старте backend один раз обрабатывает оплаты без отметки
реферальной сверки, чтобы восстановить пропущенные начисления, и повторно их
не начисляет.

## Способы оплаты

Методы оплаты создаются администратором. На чистой установке список пуст; уже
существующие строки при обновлении не удаляются, кроме методов, которые
перестали поддерживаться. Поддерживаются пары:

- `platega`: `sbp`, `card_mir`, `crypto`;
- `moxin`: `sbp`, `crypto`;
- `2328pay`: `crypto`;
- `cispay`: `sbp`, `card_mir` (карты МИР), `crypto` (USDT);
- `anore`: `sbp`, `card_mir` (карты МИР), `yoomoney`, `crypto`;
- `rollypay`: `sbp`, `card_mir` (карты МИР), `crypto`;
- `heleket`: `crypto`;
- `stars`: `stars`.

Стандартные названия методов задаются по-английски и одинаковы во всех
локалях: `SBP`, `CARD MIR`, `YOOMONEY`, `CRYPTO`, `STARS`. Внутренний
`method_key` совпадает с названием в snake_case: `sbp`, `card_mir`,
`yoomoney`, `crypto`, `stars`.
Все карточные методы принимают только карты МИР и отображаются как
`CARD MIR`. Публичный каталог возвращает готовое поле `display_name`;
`display_name_ru` и `display_name_en` по умолчанию содержат одно и то же
английское значение. Администратор может изменить название, но интерфейс не
должен зависеть от языка. Старые ключи `mir_card`, `ru_card` и ключ `card` cisPay/Anore/RollyPay
принимаются только для совместимости и сразу нормализуются в `card_mir`.
Ключи `world_card`, Platega `card` и `erip` отклоняются с `422
invalid_payment_method_key`; миграция `097` удаляет их прежние строки.

`POST /api/admin/payment-methods` принимает провайдера, ключ метода и наценку,
а также необязательные `enabled`, `scope`, названия
`display_name_ru`/`display_name_en` и `rate_to_rub`. Устаревшее поле
`min_amount_rub` игнорируется при создании/изменении и всегда возвращается как
`0` в публичном и административном ответах; локального минимума суммы нет.
Для Heleket crypto при отсутствии валют или сетей создаётся рабочая опция
`USDT`; существующие options сохраняются.

Поле `card_brand_scope` и подсказки `display_hint_ru`/`display_hint_en`
удалены: единственный поддерживаемый бренд карт — МИР, и это уже выражено
названием `CARD MIR`. Старые клиенты, которые всё ещё передают
`card_brand_scope`, не получают ошибку: неизвестное поле игнорируется.

Для будущих интеграций зарезервированы названия `GOOGLE PAY`, `APPLE PAY`,
`PAYPAL`, `ALIPAY`. Провайдеров для них пока нет, эти ключи не входят в
админ-API и не могут быть созданы; заготовки нужны только для дизайна
клиентов.

`PATCH /api/admin/payment-methods/{method_id}` поддерживает частичные изменения
и смену провайдера в рамках допустимой пары, но не меняет `method_key`.

`PATCH /api/admin/payment-methods/order` принимает полный список `method_ids`,
проверяет его на актуальность и атомарно сохраняет порядок. Ошибки валидации
возвращаются с `422`, неизвестный метод — с `404`, дубликат пары или устаревший
порядок — с `409`.

Каждый метод возвращает `delete_supported: true`; админ API физически удаляет
его и дочерние опции через `DELETE /api/admin/payment-methods/{method_id}`,
затем перенумеровывает оставшиеся методы. Платёжная история сохраняется.

Настройка каждого провайдера также содержит `enabled`. Для ещё не сохранённого
провайдера значение по умолчанию — `true`. Отключение в одной транзакции
выключает все его методы; включение аналогично включает их. Пока провайдер
выключен, новые методы и переведённые к нему методы создаются выключенными.
Уже выставленные счета, webhook-и и проверки завершаются обычным образом.

Кампании с типами бонусов, регистрационной атрибуцией, cashback и статистикой
описаны отдельно: [кампании](campaigns.md).

## Moxin

Технический ID провайдера — `moxin`; до миграции `101` он был `datagio`.
Провайдер `moxin` использует `shop_id` вместо `merchant_id`, отдельные
write-only `public_key`, `api_key` и `webhook_secret`. Форматы, флаги
готовности и контракт фронтенда: [Moxin](moxin-integration.md).

## 2328 Pay

`GET/PATCH /api/admin/payment-providers/2328pay`: `merchant_id` — UUID проекта,
`api_key` — ключ платежей, оба только на запись. Срок оплаты
`payment_timeout_minutes` — 5–1440 минут, `null` возвращает 60. `ready`
проверяет конфигурацию, `enabled` управляет созданием счетов. На чистой
установке способ `2328pay/crypto` нужно создать отдельно; frontend-панель
подключается отдельной сессией. Подробности: [2328 Pay](2328pay-integration.md).

## cisPay

`GET/PATCH /api/admin/payment-providers/cispay`: `merchant_id` — UUID магазина,
`api_key` — `cis_sec_...`; оба поля доступны только на запись. Ответ показывает
`merchant_id_configured`, `api_key_configured`, `ready`, `enabled` и
`webhook_path` (по умолчанию `/api/cispay`). На чистой установке методы
`cispay/sbp`, `cispay/card_mir` (карта МИР) и `cispay/crypto` (USDT)
создаются отдельно; задайте каждому scope и наценку. Путь webhook можно менять
без перезапуска.

Backend не задаёт минимальную сумму: ограничения метода на стороне cisPay
(например, 50 ₽ для карты или минимум магазина для USDT) действуют только у
провайдера. При явном отказе провайдера из-за минимума возвращается
`400 payment_amount_below_minimum`; неопределённый результат отправки остаётся
на сверке. cisPay API принимает карты как общий `CARD`; разрешённые бренды
настраиваются в магазине cisPay. Подробности:
[cisPay](cispay-integration.md).

## Anore

`GET/PATCH /api/admin/payment-providers/anore`: `shop_id` — числовой ID магазина
(не секрет), `api_key` — ключ `an_live_...`/`an_test_...`, `webhook_secret` —
секрет из кабинета Anore для проверки `Anore-Signature`; оба секрета только на
запись. Ответ показывает `shop_id`, `api_key_configured`,
`webhook_secret_configured`, `ready`, `enabled` и `webhook_path` (по умолчанию
`/api/anore`). Поле `merchant_id` для Anore отклоняется: провайдер использует
`shop_id`.

На чистой установке методы `anore/sbp`, `anore/card_mir` (карта МИР),
`anore/yoomoney` и `anore/crypto` создаются отдельно; задайте каждому scope и
наценку. Backend не задаёт минимальную сумму; при явном отказе провайдера по
минимуму возвращается `400 payment_amount_below_minimum`. Anore получает общий метод `card`; приём только
карт МИР должен быть настроен в магазине провайдера. Идентификация плательщика
отправляется автоматически из данных пользователя, отдельная настройка не
нужна; `franchiseMode` в кабинете Anore должен быть выключен. Путь webhook
можно менять без перезапуска. Подробности: [Anore](anore-integration.md).

## RollyPay

`GET/PATCH /api/admin/payment-providers/rollypay`: `api_key` — ключ кассы с префиксом `rpk_` или без него или без него, `webhook_secret` — signing secret для проверки подписи
webhook; оба секрета только на запись. Ответ показывает
`api_key_configured`, `webhook_secret_configured`, `ready`, `enabled` и
`webhook_path` (по умолчанию `/api/rollypay`). Поле `merchant_id` для RollyPay
отклоняется кодом `rollypay_uses_api_key`: API-ключ привязан к кассе, а
`terminal_id` не используется.

На чистой установке методы `rollypay/sbp`, `rollypay/card_mir` (карта МИР) и
`rollypay/crypto` создаются отдельно; задайте каждому scope и наценку. Backend
не задаёт минимальную сумму; при явном отказе провайдера по минимуму
возвращается `400 payment_amount_below_minimum`. RollyPay получает общий метод
`card`; приём только карт МИР должен быть настроен в кассе RollyPay.
Международный `intl_card` не используется. Путь webhook можно менять без
перезапуска. Подробности: [RollyPay](rollypay-integration.md).

## OpenID

`GET /api/admin/auth-providers` возвращает `telegram`, `google`, `yandex`,
`discord` и `github` именно в этом порядке. Для каждого провайдера отдаются
`provider`, `source` (`database` или `unconfigured`), `enabled`, `client_id`,
`client_secret_configured`, `sole_login_users_count`, `status` и
`status_error`. `PATCH /api/admin/auth-providers/{provider}` принимает
`enabled`, `client_id`, `client_secret` и `confirm`; secret только на запись и
никогда не возвращается. Отсутствующая строка означает выключенного и
ненастроенного провайдера, первый PATCH её создаёт. Для Telegram тот же PATCH
включает OAuth-вход; вход по коду через бота от этой настройки не зависит.

Credentials всех пяти провайдеров хранятся только в `auth_provider_settings`;
ENV-переменных и ENV-fallback нет. Telegram после первого входа по коду
администратор настраивает вручную. Ошибки отсутствующего или неверного ключа
шифрования возвращаются безопасными кодами `encryption_key_missing` /
`encryption_key_invalid`, не раскрывая ciphertext. Публичная доступность
описана в [OpenID](openid.md).

## Бот

`GET/PATCH /api/admin/settings/bot` управляет настройками времени выполнения,
которые backend отдаёт боту через
`GET /api/internal/bot/settings` ([API](api.md#онбординг-и-настройки-бота)):

- `stars_min_amount` — минимальная сумма счета Telegram Stars, от 1 до 10000;
  по умолчанию `1`;
- `heartbeat_interval_seconds` — интервал heartbeat бота, от 5 до 300 секунд;
  по умолчанию `30`, при первом старте наследует переменную окружения
  `BOT_HEARTBEAT_INTERVAL_SECONDS` (которая ограничена тем же диапазоном).

Значения вне диапазона и явные `null` отклоняются кодом `422`. PATCH является
частичным: отсутствующее поле не изменяется. Окно «бот недоступен» в
админ-панели считается от того же сохранённого интервала (три пропущенных
интервала), поэтому изменение настройки сразу согласовывает бот и окно
контроля. Изменение фиксируется вместе с ID администратора.

## Резервное копирование

Все маршруты `/api/admin/backups` требуют JWT администратора. Общая схема
архивирования и восстановление описаны в [резервном копировании](backup-and-pitr.md).

- `GET/PATCH /settings` — `database_time` (`HH:MM` UTC),
  `local_retention_days`, `compression_level` (0–9), `telegram_notify`,
  `telegram_send_file`, `telegram_target` (`chat_id` или `chat_id:topic_id`),
  `pitr_storage_id` и только на запись `password`; ответ содержит
  `password_configured`. Пустой пароль или `null` удаляет секрет и блокирует
  создание архива БД. Значение `0` для хранения означает бессрочно. При
  включённой доставке цель — указанный чат/топик; без него используется `OWNER_ID`.
  Пока пароль не задан, файл логов не отправляется за пределы сервера;
  `delivery_results.external_blocked` содержит `backup_password_required`.
- `GET/POST /storages`, `PATCH/DELETE /storages/{id}` управляют именованными
  S3-хранилищами: `name`, `endpoint`, `bucket`, `prefix`, `region`, `enabled`,
  `retention_days`, только на запись `access_key` и `secret_key`. Ответ
  содержит `access_configured` и `secret_configured`. `POST /storages/{id}/test`
  проверяет чтение и возвращает `{"readable": true}`; права загрузки отдельно
  проявляются при отправке. Хранилище PITR нельзя удалить, а его реквизиты и
  выбор при активном PITR требуют операторского переключения.
- `POST /jobs` создаёт ручное задание (`202`); `GET /jobs` возвращает до 100
  последних, `GET /jobs/{id}` — одно. Поля включают `status` (`queued`,
  `running`, `completed`, `failed`), `filename`, `error_code`, временные
  метки и `delivery_results`: успех локальной копии и результаты S3/Telegram.
  Создание архива БД без пароля возвращает `409 backup_password_required`.
- `GET /files` возвращает `items` и `next_cursor`, необязательные параметры
  `storage_id` и `cursor`; без ID выбирается локальное хранилище. Элемент:
  `filename`, `kind`, `size`, `created_at`. `GET /files/{filename}` скачивает,
  `DELETE /files/{filename}` удаляет только выбранную копию. Список S3
  включает распознанные старые архивы и управляемые архивы этой установки.

Для генерации пароля интерфейс использует криптографический генератор браузера,
показывает значение один раз для копирования и отправляет его через PATCH;
backend не возвращает сохранённые секреты.
