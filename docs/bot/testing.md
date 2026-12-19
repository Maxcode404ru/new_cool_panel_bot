# Тестирование

Запуск автоматических тестов бота и покрываемые области. Тесты выполняются в
отдельной стадии `test` Docker-образа и не обращаются к backend или Telegram.

## Запуск

Из корня монорепозитория (корневой шаблон и документация монтируются read-only в
тестовое окружение, не в runtime-образ):

```bash
docker build --target test -t ttxvpn-bot-test services/bot
docker run --rm --network none \
  -v "$PWD/.env.example:/run/monorepo/.env.example:ro" \
  -v "$PWD/docs:/run/monorepo/docs:ro" \
  -e TTXVPN_ROOT=/run/monorepo ttxvpn-bot-test
```

Отдельный файл или тест:

```bash
docker run --rm --network none \
  -v "$PWD/.env.example:/run/monorepo/.env.example:ro" \
  -v "$PWD/docs:/run/monorepo/docs:ro" \
  -e TTXVPN_ROOT=/run/monorepo ttxvpn-bot-test python -m pytest tests/test_moxin_payments.py
```

Код копируется в образ, поэтому после изменений образ нужно пересобрать.
Тесты задают синтетические токен/username/URL/ключ в `conftest.py`; рабочий
`.env` не монтируется. Сеть отключена даже для subprocess-проверки отказа
`main.py` до polling.

Проверка build context: соберите временный образ с `COPY . /probe` и
перечислите `/probe/**/.env*`. Допустим только безопасный `.env.example`.
Для проверки правил добавьте синтетические `.env`/`.env.local` в отдельный
вложенный каталог и `.env.context-probe` в корень; удалите только свои
пробники после проверки. Не меняйте существующий `.env`.

## Покрываемые области

| Файл | Область |
|---|---|
| `test_api_errors.py` | Карта HTTP-ошибок backend, безопасное log-представление, rate limit и cooldown |
| `test_backend_outage.py` | Общее состояние сбоев backend, INFO/WARNING/cooldown, восстановление, таймауты, пересоздание сессии, стартовый повтор и отличие provider 502 |
| `test_ban_guards.py` | Гейт доступа: заблокированный, неизвестный пользователь и сбой backend |
| `test_branding.py` | Кеш названия, публичного origin и контактов бренда backend, обновление через 60 секунд, stale/cold-cache ошибки, отказ без публичного origin, RU/EN welcome и Stars-счета |
| `test_callback_routing.py` | Наличие обработчика для каждой callback-кнопки |
| `test_campaign_start.py` | Разбор plain-меток кампаний, приоритет встроенных deep link, отказ legacy `c_`, совместная передача campaign и referral, сохранение до принятия правил и сериализация payload |
| `test_community_offer.py` | Локализованный показ скидки и бесплатной подписки по результату проверки сообщества |
| `test_configuration.py` | Секции, поля/defaults/docs, потребление настроек, required/invalid/placeholder во всех полях, токен/URL/HTTPS, положительные числа, безопасные startup errors |
| `test_moxin_payments.py` | Каталог, клавиатуры, запросы и сценарии Moxin (`provider=moxin`), статус `processing` и legacy-кнопки `datagio` |
| `test_cispay_payments.py` | Каталог cisPay (`sbp`/`card_mir`/`crypto`), USD-сумма, legacy-ключи, покупка и пополнение, ошибки и статусы успеха/ошибки/возврата |
| `test_anore_payments.py` | Каталог Anore (`sbp`/`card_mir`/`yoomoney`/`crypto`), подписи, callback-контракты, подписка, пополнение, подарок, ошибки и проверка платежа |
| `test_error_reporting.py` | UTC RFC 3339 timestamp, безопасный текст логов, error/warning-отчёты, лимиты и повторная отправка |
| `test_formatting_helpers.py` | Форматирование дат, трафика, Stars и сообщения о блокировке |
| `test_gift_payments.py` | Подарочный каталог и периоды только для публичных тарифов, подтверждение, gift-квитанции и сумма Stars |
| `test_information_documents.py` | Ссылки на документы из ответа backend |
| `test_language_resolution.py` | Выбор языка интерфейса |
| `test_login_start.py` | Вход с сайта до terms-gate через `/start login<CODE>`, нормализация и ошибки кода, отклонение прежних `login*` payload, `/login` и порядок start-маршрутов |
| `test_locale_integrity.py` | Совпадение ключей RU/EN и использование ключей кодом |
| `test_maintenance_guard.py` | Технические работы перед изменяющими действиями |
| `test_payment_amount_formatting.py` | Строки суммы счетов (RUB/USD) и кнопки периодов на RU/EN |
| `test_payment_catalog.py` | Кэш каталога способов оплаты в сценарии пополнения |
| `test_payment_check_reasons.py` | Причины неудачной ручной проверки платежа: известные коды, generic-сбой и fallback |
| `test_payment_error_mapping.py` | Сообщения об ошибках создания счёта |
| `test_pay2328_payments.py` | Каталог, клавиатуры, маршруты `2328pay`, nullable-поля, ошибки, предупреждение provider 502/E2023, проверка платежей 2328 Pay и кнопки с прежним ID `pay2328` |
| `test_payment_methods.py` | Разбор каталога способов оплаты, RU/EN `display_name`, fallback, MIR-only Platega id и legacy-ключи |
| `test_plan_catalog.py` | Персональный каталог тарифов, кэш по языку и Telegram ID, query-параметры backend |
| `test_plan_catalog_rich_message.py` | Сравнительная таблица Rich Messages, цены периодов, скидки, RU/EN, локации и nullable-поля |
| `test_plan_catalog_pagination.py` | Максимальные локации, лимиты текста/блоков, Unicode/HTML, доступность тарифов на страницах, старые кнопки, гейты и выбор периода |
| `test_plan_labels.py` | Подписи тарифов `display_name` и `current_plan_display_name` на RU/EN, fallback для старого backend, экранирование и неизменные ID покупки |
| `test_release_stats.py` | Endpoint numstat, rename и необычные пути, binary markers, source-подытоги |
| `test_polling_resilience.py` | Устойчивость Telegram long polling, уровни логов, порог и cooldown алерта, остановка на 409 и неисправимых ошибках API |
| `test_telegram_transport.py` | Один безопасный повтор доставки, отказ для одноразовых методов и `getUpdates`, одно ограниченное предупреждение без Telegram ID |
| `test_runtime_config.py` | Валидация настроек backend, отказ при неполном ответе, сохранение последнего значения |
| `test_private_chat.py` | Пропуск пользовательских сценариев только в личных чатах |
| `test_gift_hold.py` | `gift_hold_status`: пояснение приостановленного подарка без данных покупателя, `personal_period`, отсутствие поля на старом backend, профиль, «Мой тариф» и экран успешной оплаты |
| `test_promo_gifts.py` | Подтверждение, успех и причины отказа подарочного кода; `period_id=null` с сохранённым сроком и устройствами; `gift_review_required` и `account_changed_retry` |
| `test_service_boundaries.py` | Отчёты только через backend, нет технических Telegram-направлений |
| `test_subscription_freeze.py` | Приостановленная подписка: профиль, «Мой тариф», сумма пополнения, сообщения об оплате и восстановление |
| `test_subscription_qr.py` | QR по кнопке: замена экрана фото, возврат «Назад» включая неудаляемое фото, ошибка загрузки и отсутствие запроса при открытии тарифа |
| `test_subscription_renewal.py` | Продление текущего тарифа из `menu:subscribe`: периоды, квота, баланс, live-методы, fallback и сохранение контекста |
| `test_subscription_traffic.py` | Лимит трафика, плановая дата сброса, ссылка под спойлером и отсутствие списка клиентов |
| `test_support.py` | Кнопка прямой поддержки из `support_url` branding, её скрытие без ссылки и текст экрана |
| `test_stars_pre_checkout.py` | Резерв Stars (переиспользование request ID, отказ по минимуму, таймаут без повтора), pre-checkout по резерву и отказ legacy-счетам, безопасная обработка оплаты, durable-квитанции при сбое backend, повторная доставка и отсутствие Telegram ID в owner-mismatch логе |
| `test_stars_receipts.py` | Файловый spool квитанций Stars: backoff, захват поддержки без идентификаторов в логах, определённое завершение, пропуск будущих и support-записей, лимит 20 попыток за проход (включая retry и mixed outcomes), гонка обновления spool, `_in_flight`, повреждённый файл, атомарная запись |
| `test_rollypay_payments.py` | Каталог, подписи, callback-контракты, подписка, пополнение, подарок, ошибки, cooldown, legacy-алиасы и проверка платежа RollyPay |
| `test_topup_amounts.py` | Нулевой минимум backend, положительная сумма, сохранённый положительный минимум и локализованная ошибка подтверждённого отказа провайдера |
| `test_terms_documents.py` | Актуальные ссылки на экране согласия, дополнительные документы backend и fallback для `terms`/`privacy` |
| `test_user_error_messages.py` | Пользовательские сообщения об ошибках |
| `test_version_reporting.py` | Передача версии бота в backend |
