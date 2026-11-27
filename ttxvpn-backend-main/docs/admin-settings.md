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

## Разделы

| Раздел | Endpoint |
|---|---|
| Бренд проекта | `GET/PATCH /api/admin/settings/branding`, `POST /api/admin/settings/branding/logo`, `POST /api/admin/settings/branding/font` |
| Уведомления | `GET/PATCH /api/admin/settings/notifications` |
| Технический Telegram-бот | `GET/PATCH /api/admin/settings/telegram` |
| S3-хранилище | `GET/PATCH /api/admin/settings/s3` |
| Обновления и GitHub | `GET/PATCH /api/admin/settings/updates` |
| Cloudflare Turnstile | `GET/PATCH /api/admin/settings/turnstile` |
| Настройка платежей | `GET/PATCH /api/admin/settings/payments` |
| Партнёрская программа | `GET/PATCH /api/admin/settings/referral` |
| OpenID | `GET /api/admin/auth-providers`, `PATCH /api/admin/auth-providers/{provider}` |
| Платежные credentials | `GET/PATCH /api/admin/payment-providers/{provider}` |
| Способы оплаты | `GET/POST/PATCH/DELETE /api/admin/payment-methods`, `PATCH /api/admin/payment-methods/order` |
| Кампании | `GET/POST/PATCH/DELETE /api/admin/campaigns/*` |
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
  "name": "Prisma VPN",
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
  "updated_at": null
}
```

`PATCH` принимает любое сочетание полей `name`, `logo_source_url`, `theme`,
`background`, `accent_color`, `accent_mid_color`, `accent_bright_color` и
`font`:

- `name` обрезается по краям; после обрезки требуется 1–80 символов без
  управляющих символов. По умолчанию — `Prisma VPN`. Миграция `103` обновляет
  прежние стандартные имена `VPN PROJECT` и `TWENTUR VPN`, сохраняя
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
`invalid_brand_font`, `custom_font_missing`, `unsupported_font_format` (`422`),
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

В разделе S3 также можно задать пароль логического database backup. Он хранится
в той же категории шифрования `storage` и возвращается только как флаг
`backup_password_configured`.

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

Привязка проверяет прежнюю привязку и первый платёж по актуальным данным под
блокировкой пользователя. Завершённая положительная внешняя оплата закрывает
привязку даже до обработки реферального вознаграждения; параллельный запрос
получает `success=false`, `reason=topup_locked`, а существующая привязка не
заменяется.

Учитываются только завершённые оплаты через платёжные системы (Heleket,
Platega, Moxin, 2328 Pay, cisPay, Telegram Stars): пополнение баланса и прямая покупка тарифа. Покупки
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
- `heleket`: `crypto`;
- `stars`: `stars`.

Стандартные названия методов задаются по-английски и одинаковы во всех
локалях: `SBP`, `CARD MIR`, `CRYPTO`, `STARS`. Внутренний `method_key`
совпадает с названием в snake_case: `sbp`, `card_mir`, `crypto`, `stars`.
Все карточные методы принимают только карты МИР и отображаются как
`CARD MIR`. Публичный каталог возвращает готовое поле `display_name`;
`display_name_ru` и `display_name_en` по умолчанию содержат одно и то же
английское значение. Администратор может изменить название, но интерфейс не
должен зависеть от языка. Старые ключи `mir_card`, `ru_card` и cisPay-ключ
`card` принимаются только для совместимости и сразу нормализуются в
`card_mir`. Ключи `world_card`, Platega `card` и `erip` отклоняются с `422
invalid_payment_method_key`; миграция `097` удаляет их прежние строки.

`POST /api/admin/payment-methods` принимает провайдера, ключ метода,
минимальную сумму и наценку, а также необязательные `enabled`, `scope`,
названия `display_name_ru`/`display_name_en` и `rate_to_rub`. Для Heleket
crypto при отсутствии валют или сетей создаётся рабочая опция `USDT`;
существующие options сохраняются.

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
создаются отдельно; задайте каждому scope, минимальную сумму и наценку. Путь
webhook можно менять без перезапуска.

`min_amount_rub` ограничивает пополнение баланса и доплату недостающей суммы.
Для карты учитывайте минимум cisPay 50 ₽ после наценки, для криптовалюты —
минимум магазина cisPay (по умолчанию 5 USD) в рублёвом эквиваленте. cisPay API
принимает карты как общий `CARD`; разрешённые бренды настраиваются в магазине
cisPay. Подробности: [cisPay](cispay-integration.md).
