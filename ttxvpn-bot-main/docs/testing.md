# Тестирование

Запуск автоматических тестов бота и покрываемые области. Тесты выполняются в
отдельной стадии `test` Docker-образа и не обращаются к backend или Telegram.

## Запуск

```bash
docker build --target test -t ttxvpn-bot-test .
docker run --rm --network none ttxvpn-bot-test
```

Отдельный файл или тест:

```bash
docker run --rm --network none ttxvpn-bot-test python -m pytest tests/test_moxin_payments.py
docker run --rm --network none ttxvpn-bot-test python -m pytest tests/test_error_reporting.py -k dropped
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
| `test_ban_guards.py` | Гейт доступа: заблокированный, неизвестный пользователь и сбой backend |
| `test_branding.py` | Кеш названия и публичного origin backend, обновление через 60 секунд, stale/cold-cache ошибки, URL fallback, RU/EN welcome и Stars-счета |
| `test_callback_routing.py` | Наличие обработчика для каждой callback-кнопки |
| `test_campaign_start.py` | Разбор ссылок кампаний, сохранение referral/top-up/payment deep links и сериализация `campaign_label` |
| `test_captcha_state.py` | Состояние анти-спам капчи |
| `test_community_offer.py` | Локализованный показ скидки и бесплатной подписки по результату проверки сообщества |
| `test_configuration.py` | Секции, поля/defaults/docs, потребление настроек, required/invalid/placeholder во всех полях, токен/URL/HTTPS, положительные числа, безопасные startup errors |
| `test_moxin_payments.py` | Каталог, клавиатуры, запросы и сценарии Moxin (`provider=moxin`), статус `processing` и legacy-кнопки `datagio` |
| `test_cispay_payments.py` | Каталог cisPay (`sbp`/`card_mir`/`crypto`), USD-сумма, legacy-ключи, покупка и пополнение, ошибки и статусы успеха/ошибки/возврата |
| `test_error_reporting.py` | UTC RFC 3339 timestamp, безопасный текст логов, error/warning-отчёты, лимиты и повторная отправка |
| `test_formatting_helpers.py` | Форматирование дат, трафика, Stars и сообщения о блокировке |
| `test_information_documents.py` | Ссылки на документы из ответа backend |
| `test_language_resolution.py` | Выбор языка интерфейса |
| `test_locale_integrity.py` | Совпадение ключей RU/EN и использование ключей кодом |
| `test_maintenance_guard.py` | Технические работы перед изменяющими действиями |
| `test_payment_amount_formatting.py` | Строки суммы счетов (RUB/USD) и кнопки периодов на RU/EN |
| `test_payment_catalog.py` | Кэш каталога способов оплаты в сценарии пополнения |
| `test_payment_error_mapping.py` | Сообщения об ошибках создания счёта |
| `test_pay2328_payments.py` | Каталог, клавиатуры, маршруты `2328pay`, nullable-поля, ошибки, проверка платежей 2328 Pay и кнопки с прежним ID `pay2328` |
| `test_payment_methods.py` | Разбор каталога способов оплаты, RU/EN `display_name`, fallback, MIR-only Platega id и legacy-ключи |
| `test_plan_catalog.py` | Персональный каталог тарифов, кэш по языку и Telegram ID, query-параметры backend |
| `test_plan_catalog_rich_message.py` | Сравнительная таблица Rich Messages, цены периодов, скидки, RU/EN, локации и nullable-поля |
| `test_plan_catalog_pagination.py` | Максимальные локации, лимиты текста/блоков, Unicode/HTML, доступность тарифов на страницах, старые кнопки, гейты и выбор периода |
| `test_plan_labels.py` | Подписи тарифов `display_name` и `current_plan_display_name` на RU/EN, fallback для старого backend, экранирование и неизменные ID покупки |
| `test_release_stats.py` | Endpoint numstat, rename и необычные пути, binary markers, source-подытоги |
| `test_polling_resilience.py` | Устойчивость Telegram long polling |
| `test_private_chat.py` | Пропуск пользовательских сценариев только в личных чатах |
| `test_service_boundaries.py` | Отчёты только через backend, нет технических Telegram-направлений |
| `test_subscription_freeze.py` | Приостановленная подписка: профиль, «Мой тариф», сумма пополнения, сообщения об оплате и восстановление |
| `test_subscription_qr.py` | QR по кнопке: замена экрана фото, возврат «Назад», ошибка загрузки и отсутствие запроса при открытии тарифа |
| `test_subscription_traffic.py` | Лимит трафика, плановая дата сброса, ссылка под спойлером и отсутствие списка клиентов |
| `test_stars_pre_checkout.py` | Приватные счета Stars (подписка и пополнение из меню), отклонение старых счетов, безопасная обработка оплаты и отсутствие Telegram ID в owner-mismatch логе |
| `test_user_error_messages.py` | Пользовательские сообщения об ошибках |
| `test_version_reporting.py` | Передача версии бота в backend |
